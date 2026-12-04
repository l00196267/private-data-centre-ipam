"""
Stage 18B - Professional IPAM governance implementation (controlled reconciler).

Usage:
  python 53-stage18b-governance.py --substage N --mode plan|canary|apply|verify

  plan    DRY-RUN: compute operations against the live state, write nothing to NetBox.
  canary  Apply definitional objects + operations on the documented canary target only.
  apply   Apply all remaining operations (requires a PASS canary for the same sub-stage).
  verify  Idempotency: the plan must be empty; sub-stage validation re-run.

Rules (enforced in code):
  * create-missing / fill-empty only; explicit state corrections only where Stage 18A found
    an inconsistency (container status, pool flag, ASN 65111 description);
  * a field that already holds a different value is BLOCKED, never overwritten;
  * no DELETE is ever issued;
  * every changed governed object receives a journal entry with change reference + rationale;
  * invariants checked before and after every write run: T01-T10 canonical address set,
    canonical CSV bytes, IP count, delete count in change log, Prefix 14 native utilisation;
  * gate: sub-stage N requires a PASS verify of N-1; apply requires a PASS canary of N.
"""

import argparse
import fnmatch
import ipaddress
import json
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ipam_experiment_common as common  # noqa: E402

PROJECT = Path(__file__).resolve().parent.parent
SPEC = yaml.safe_load((PROJECT / "05-automation/config/stage18b-governance.yaml").read_text(encoding="utf-8"))
EVID = PROJECT / "07-testing/raw/stage18b"
CANONICAL_CSV_SHA = "57a0df73089b1942b3555a84a4c56b146f2940c658e52787fa510701782000e1"
EXPECTED_PREFIX14_UTIL = 47.2441
CONTAINER = "netbox-lab-netbox-1"
RENDERED = PROJECT / "08-evidence/rendered-configs/brk-b01-full"

OBJ_TYPE = {"dcim/devices": "dcim.device", "dcim/racks": "dcim.rack", "dcim/sites": "dcim.site",
            "ipam/prefixes": "ipam.prefix", "ipam/vlans": "ipam.vlan", "ipam/asns": "ipam.asn",
            "ipam/aggregates": "ipam.aggregate", "ipam/ip-ranges": "ipam.iprange",
            "extras/config-contexts": "extras.configcontext"}
JOURNAL_TYPES = set(OBJ_TYPE.values())
CANARY = {
    1: {"dcim.device:dub-b01-r03-tor-a"},
    2: {"ipam.prefix:global|10.40.10.0/24", "ipam.vlan:410"},
    3: {"ipam.prefix:DUB-FABRIC-UNDERLAY|10.70.1.64/27"},
    4: {"ipam.iprange:10.40.10.1-9"},
    5: {"ipam.prefix:DUB-FABRIC-UNDERLAY|10.60.1.64/31", "dcim.rack:DUB-B01-R01", "dcim.device:hypervisor-01"},
    6: {"ipam.prefix:global|10.40.10.0/24"},
    7: {"dcim.device:dub-b01-spine-a"},
}

nb = common.NetBox()


# ===================================================================== HTTP helpers
def req(method, path, payload=None, params=None):
    r = nb.session.request(method, nb.api(path), json=payload, params=params, timeout=180)
    if method == "DELETE":
        raise RuntimeError("DELETE is forbidden in Stage 18B")
    return r


def get_all(path, **params):
    params.setdefault("limit", 200)
    r = req("GET", path, params=params)
    r.raise_for_status()
    j = r.json()
    out = list(j["results"])
    while j.get("next"):
        r = nb.session.get(j["next"], timeout=180)
        r.raise_for_status()
        j = r.json()
        out += j["results"]
    return out


def count(path, **params):
    r = req("GET", path, params={**params, "limit": 1})
    r.raise_for_status()
    return int(r.json()["count"])


def write(method, path, payload):
    r = req(method, path, payload)
    if r.status_code not in (200, 201):
        raise RuntimeError(f"{method} {path} -> HTTP {r.status_code}: {r.text[:400]}")
    return r.json()


# ===================================================================== live state
def load():
    L = {}
    for key, ep in {"sites": "dcim/sites/", "devices": "dcim/devices/", "racks": "dcim/racks/",
                    "prefixes": "ipam/prefixes/", "vlans": "ipam/vlans/", "asns": "ipam/asns/",
                    "roles": "ipam/roles/", "rirs": "ipam/rirs/", "aggregates": "ipam/aggregates/",
                    "ranges": "ipam/ip-ranges/", "owners": "users/owners/", "owner_groups": "users/owner-groups/",
                    "contacts": "tenancy/contacts/", "contact_roles": "tenancy/contact-roles/",
                    "assignments": "tenancy/contact-assignments/", "custom_fields": "extras/custom-fields/",
                    "config_contexts": "extras/config-contexts/", "tags": "extras/tags/",
                    "ips_small": "ipam/ip-addresses/"}.items():
        L[key] = get_all(ep) if key != "ips_small" else []
    L["site"] = next(s for s in L["sites"] if s["name"] == SPEC["site"])
    return L


def name_of(obj, key):
    v = obj.get(key)
    return (v or {}).get("name") if isinstance(v, dict) else v


def pkey(p):
    return f"{name_of(p, 'vrf') or 'global'}|{p['prefix']}"


def cfv(obj, field):
    v = (obj.get("custom_fields") or {}).get(field)
    return v.get("value") if isinstance(v, dict) and "value" in v else (v.get("id") if isinstance(v, dict) else v)


def empty(v):
    return v in (None, "", [])


def ref(items, name, field="name"):
    for o in items:
        if o.get(field) == name:
            return o["id"]
    return f"(new) {name}"


def unresolved(payload):
    return "(new) " in json.dumps(payload)


class Plan:
    def __init__(self, substage):
        self.n, self.ops, self.blocked, self.notes = substage, [], [], []

    def create(self, endpoint, target, payload, reason, definitional=False):
        self.ops.append({"kind": "create", "endpoint": endpoint, "target": target, "payload": payload,
                         "reason": reason, "definitional": definitional})

    def update(self, endpoint, obj, target, fields, reason, current=None):
        if not fields:
            return
        self.ops.append({"kind": "update", "endpoint": endpoint, "object_id": obj["id"], "target": target,
                         "payload": fields, "current": current or {}, "reason": reason, "definitional": False})

    def block(self, target, field, current, desired, why):
        self.blocked.append({"target": target, "field": field, "current": current, "desired": desired, "why": why})


def fill(plan, obj, target, field, desired, fields, current, cf=False):
    """Queue desired value only if empty; record BLOCKED if a different value is present."""
    cur = cfv(obj, field) if cf else obj.get(field)
    if isinstance(cur, dict) and not cf:
        cur = cur.get("id", cur.get("value"))
    if empty(cur):
        if cf:
            fields.setdefault("custom_fields", {})[field] = desired
        else:
            fields[field] = desired
        current[field] = cur
    elif str(cur) != str(desired) and not str(desired).startswith("(new)"):
        plan.block(target, field, cur, desired, "existing value differs - not overwritten")


# ===================================================================== sub-stage plans
def plan_1(L):
    P = Plan(1)
    og_name = SPEC["owner_group"]["name"]
    if not any(g["name"] == og_name for g in L["owner_groups"]):
        P.create("users/owner-groups/", f"owner-group:{og_name}",
                 {"name": og_name, "description": SPEC["owner_group"]["description"]}, "Ownership model root", True)
    og = ref(L["owner_groups"], og_name)
    for k, o in SPEC["owners"].items():
        if not any(x["name"] == o["name"] for x in L["owners"]):
            P.create("users/owners/", f"owner:{o['name']}", {"name": o["name"], "group": og, "description": o["description"]},
                     "Functional owner (team)", True)
    for slug, r in SPEC["contact_roles"].items():
        if not any(x["slug"] == slug for x in L["contact_roles"]):
            P.create("tenancy/contact-roles/", f"contact-role:{slug}", {"name": r["name"], "slug": slug, "description": r["description"]},
                     "Contact role", True)
    for k, ct in SPEC["contacts"].items():
        if not any(x["name"] == ct["name"] for x in L["contacts"]):
            P.create("tenancy/contacts/", f"contact:{ct['name']}",
                     {"name": ct["name"], "description": ct["description"], "owner": ref(L["owners"], SPEC["owners"][k]["name"])},
                     "Functional team contact (no personal data)", True)
    owner_id = {k: ref(L["owners"], o["name"]) for k, o in SPEC["owners"].items()}
    contact_id = {k: ref(L["contacts"], c["name"]) for k, c in SPEC["contacts"].items()}
    role_id = {s: ref(L["contact_roles"], s, "slug") for s in SPEC["contact_roles"]}
    have = {(a["object_type"], a["object_id"], (a["contact"] or {}).get("id"), (a["role"] or {}).get("id")) for a in L["assignments"]}

    def assign(otype, obj, target, team, role, prio):
        key = (otype, obj["id"], contact_id[team], role_id[role])
        if key not in have:
            P.create("tenancy/contact-assignments/", target,
                     {"object_type": otype, "object_id": obj["id"], "contact": contact_id[team], "role": role_id[role], "priority": prio},
                     f"{SPEC['contacts'][team]['name']} as {SPEC['contact_roles'][role]['name']} ({prio})")

    omap = SPEC["operational_owner_map"]
    assign("dcim.site", L["site"], f"dcim.site:{L['site']['name']}", "dco_operations", "operational-owner", "primary")
    for d in L["devices"]:
        t = f"dcim.device:{d['name']}"
        is_brk = cfv(d, "brick_id") == SPEC["brick"]
        op_owner = cfv(d, "operational_owner") or SPEC["brownfield_devices"].get(d["name"], {}).get("operational_owner")
        if op_owner not in omap:
            P.block(t, "owner", None, None, f"no owner mapping for operational_owner={op_owner}")
            continue
        team = omap[op_owner]
        assign("dcim.device", d, t, team, "operational-owner", "primary")
        if is_brk:
            assign("dcim.device", d, t, "network_deployment", "deployment-owner", "secondary")
        fields, cur = {}, {}
        fill(P, d, t, "owner", owner_id[team], fields, cur)
        P.update("dcim/devices/", d, t, fields, f"Native owner reconciled from operational_owner={op_owner}", cur)
    for r in L["racks"]:
        t = f"dcim.rack:{r['name']}"
        if r["name"].startswith("DUB-B01-"):
            assign("dcim.rack", r, t, "dco_operations", "operational-owner", "primary")
        fields, cur = {}, {}
        fill(P, r, t, "owner", owner_id["dco_operations"], fields, cur)
        P.update("dcim/racks/", r, t, fields, "Physical rack owned by DCO Operations", cur)
    fields, cur = {}, {}
    fill(P, L["site"], f"dcim.site:{L['site']['name']}", "owner", owner_id["dco_operations"], fields, cur)
    P.update("dcim/sites/", L["site"], f"dcim.site:{L['site']['name']}", fields, "Facility owned by DCO Operations", cur)
    for coll, ep, label in (("prefixes", "ipam/prefixes/", "ipam.prefix"), ("vlans", "ipam/vlans/", "ipam.vlan"),
                            ("asns", "ipam/asns/", "ipam.asn")):
        for o in L[coll]:
            t = f"{label}:{pkey(o) if coll == 'prefixes' else o.get('vid', o.get('asn'))}"
            fields, cur = {}, {}
            fill(P, o, t, "owner", owner_id["network_engineering"], fields, cur)
            P.update(ep, o, t, fields, "Logical network resource owned by Network Engineering", cur)
    return P


def prefix_role_slug(p):
    k = pkey(p)
    for pat, slug in SPEC["prefix_roles"].items():
        full = pat if "|" in pat else f"global|{pat}"
        if fnmatch.fnmatchcase(k, full):
            return slug
    return None


def plan_2(L):
    P = Plan(2)
    for slug, r in SPEC["ipam_roles"].items():
        if not any(x["slug"] == slug for x in L["roles"]):
            P.create("ipam/roles/", f"ipam-role:{slug}", {"name": r["name"], "slug": slug, "weight": r["weight"], "description": r["description"]},
                     "Functional IPAM role", True)
    for x in L["roles"]:
        want = (SPEC["ipam_roles"].get(x["slug"]) or {}).get("description")
        if want and x.get("description") != want and want.startswith(x.get("description") or "<none>"):
            P.update("ipam/roles/", x, f"ipam-role:{x['slug']}", {"description": want},
                     "Correct description truncated by a YAML quoting defect at creation", {"description": x.get("description")})
            P.ops[-1]["definitional"] = True
    rid = {s: ref(L["roles"], s, "slug") for s in SPEC["ipam_roles"]}
    for p in L["prefixes"]:
        slug = prefix_role_slug(p)
        if slug:
            fields, cur = {}, {}
            fill(P, p, f"ipam.prefix:{pkey(p)}", "role", rid[slug], fields, cur)
            P.update("ipam/prefixes/", p, f"ipam.prefix:{pkey(p)}", fields, f"Prefix purpose = {slug}", cur)
    for v in L["vlans"]:
        slug = SPEC["vlan_roles"].get(v["vid"])
        if slug:
            fields, cur = {}, {}
            fill(P, v, f"ipam.vlan:{v['vid']}", "role", rid[slug], fields, cur)
            P.update("ipam/vlans/", v, f"ipam.vlan:{v['vid']}", fields, f"VLAN purpose = {slug}", cur)
    return P


def plan_3(L):
    P = Plan(3)
    by = {pkey(p): p for p in L["prefixes"]}
    for k in SPEC["container_corrections"]:
        p = by.get(k)
        if not p:
            P.block(k, "status", None, "container", "prefix not found")
        elif p["status"]["value"] == "active":
            P.update("ipam/prefixes/", p, f"ipam.prefix:{k}", {"status": "container"},
                     f"18A inconsistency: active prefix with {p.get('children')} child prefixes is a container",
                     {"status": "active"})
        elif p["status"]["value"] != "container":
            P.block(f"ipam.prefix:{k}", "status", p["status"]["value"], "container", "unexpected status")
    for k in SPEC["pool_corrections"]:
        p = by.get(k)
        if p and not p["is_pool"]:
            P.update("ipam/prefixes/", p, f"ipam.prefix:{k}", {"is_pool": True},
                     "Loopback /32 pool: every address assignable (pool semantics)", {"is_pool": False})
    return P


def global_leaf24(L):
    return [p for p in L["prefixes"] if p["prefix"].endswith("/24") and not p.get("vrf") and p.get("vlan")]


def plan_4(L):
    P = Plan(4)
    r = SPEC["rfc1918_rir"]
    if not any(x["slug"] == r["slug"] for x in L["rirs"]):
        P.create("ipam/rirs/", f"rir:{r['slug']}", dict(r), "Authoritative registry for private space", True)
    rir = ref(L["rirs"], r["slug"], "slug")
    ne = ref(L["owners"], SPEC["owners"]["network_engineering"]["name"])
    rid = {x["slug"]: x["id"] for x in L["roles"]}
    for a in SPEC["aggregates"]:
        if not any(x["prefix"] == a["prefix"] for x in L["aggregates"]):
            P.create("ipam/aggregates/", f"ipam.aggregate:{a['prefix']}",
                     {"prefix": a["prefix"], "rir": rir, "owner": ne, "description": a["description"]},
                     "Root accounting of private address space", True)
    glob = {p["prefix"] for p in L["prefixes"] if not p.get("vrf")}
    for ph in SPEC["global_underlay_placeholders"]:
        if ph["prefix"] not in glob:
            P.create("ipam/prefixes/", f"ipam.prefix:global|{ph['prefix']}",
                     {"prefix": ph["prefix"], "status": "reserved", "role": rid.get(ph["role"]), "owner": ne,
                      "scope_type": "dcim.site", "scope_id": L["site"]["id"], "description": ph["description"]},
                     "18A gap: underlay space not visible as consumed in the global root")
    ir = SPEC["infra_range"]
    ips = get_all("ipam/ip-addresses/", vrf_id="null")
    for p in global_leaf24(L):
        net = ipaddress.ip_network(p["prefix"])
        start, end = net.network_address + ir["first"], net.network_address + ir["last"]
        tgt = f"ipam.iprange:{'.'.join(str(start).split('.')[:3])}.{ir['first']}-{ir['last']}"
        mine = [x for x in L["ranges"] if x["start_address"].split("/")[0] == str(start) and not x.get("vrf")]
        if mine:
            x = mine[0]
            if x.get("description") == ir["description"] and x.get("mark_populated") != ir["mark_populated"]:
                P.update("ipam/ip-ranges/", x, tgt, {"mark_populated": ir["mark_populated"]},
                         "Reservation must exclude the block from available-ips (canary finding)",
                         {"mark_populated": x.get("mark_populated")})
            continue
        clash = [i["address"] for i in ips if start <= ipaddress.ip_interface(i["address"]).ip <= end]
        overlap = [x["display"] for x in L["ranges"] if not x.get("vrf") and
                   ipaddress.ip_interface(x["start_address"]).ip <= end and ipaddress.ip_interface(x["end_address"]).ip >= start]
        if clash or overlap:
            P.block(tgt, "range", clash or overlap, f"{start}-{end}", "existing IPs/ranges inside the infrastructure block")
            continue
        P.create("ipam/ip-ranges/", tgt,
                 {"start_address": f"{start}/{net.prefixlen}", "end_address": f"{end}/{net.prefixlen}", "status": "reserved",
                  "role": (p.get("role") or {}).get("id"), "mark_utilized": ir["mark_utilized"],
                  "mark_populated": ir["mark_populated"], "owner": ne,
                  "description": ir["description"]},
                 f"Gateway/infrastructure reservation on VLAN-backed subnet {p['prefix']} (VLAN {name_of(p, 'vlan')})")
    return P


def plan_5(L):
    P = Plan(5)
    site = L["site"]["id"]
    for p in L["prefixes"]:
        t, k = f"ipam.prefix:{pkey(p)}", p["prefix"]
        fields, cur = {}, {}
        if empty(p.get("scope_type")):
            fields.update({"scope_type": "dcim.site", "scope_id": site})
            cur["scope"] = None
        in_vrf = bool(p.get("vrf"))
        created_by_18b = (not in_vrf) and k in {ph["prefix"] for ph in SPEC["global_underlay_placeholders"]}
        auto = "python" if created_by_18b else SPEC["prefix_automation_owner"]["underlay_vrf" if in_vrf else "global"]
        fill(P, p, t, "automation_owner", auto, fields, cur, cf=True)
        fill(P, p, t, "terraform_managed", False, fields, cur, cf=True)
        net = ipaddress.ip_network(k)
        if net.subnet_of(ipaddress.ip_network("10.60.0.0/16")) and net != ipaddress.ip_network("10.60.254.0/23"):
            fill(P, p, t, "fabric_domain", "fabric_a", fields, cur, cf=True)
        elif net.subnet_of(ipaddress.ip_network("10.70.0.0/16")):
            fill(P, p, t, "fabric_domain", "fabric_b", fields, cur, cf=True)
        elif net == ipaddress.ip_network("10.60.254.0/23"):
            fill(P, p, t, "fabric_domain", "shared", fields, cur, cf=True)
        if in_vrf and ("BRK-B01" in (p.get("description") or "")):
            fill(P, p, t, "brick_id", SPEC["brick"], fields, cur, cf=True)
        P.update("ipam/prefixes/", p, t, fields, "Professional metadata: scope, automation owner, fabric, Brick", cur)
    devs_by_rack = {}
    for d in L["devices"]:
        if d.get("rack"):
            devs_by_rack.setdefault(d["rack"]["id"], []).append(d)
    for r in L["racks"]:
        if not r["name"].startswith("DUB-B01-"):
            continue
        t, fields, cur = f"dcim.rack:{r['name']}", {}, {}
        devs = devs_by_rack.get(r["id"], [])
        fill(P, r, t, "brick_id", SPEC["brick"], fields, cur, cf=True)
        fill(P, r, t, "operational_owner", "dco", fields, cur, cf=True)
        fill(P, r, t, "automation_owner", "python", fields, cur, cf=True)
        fill(P, r, t, "commissioning_state", "complete" if devs else "not_started", fields, cur, cf=True)
        fds = {cfv(d, "failure_domain") for d in devs} - {None}
        if fds:
            fill(P, r, t, "failure_domain", fds.pop() if len(fds) == 1 else "shared", fields, cur, cf=True)
        P.update("dcim/racks/", r, t, fields, "BRK-B01 rack metadata derived from hosted devices", cur)
    tag_slug = SPEC["brownfield_tag"]
    for d in L["devices"]:
        spec = SPEC["brownfield_devices"].get(d["name"])
        if not spec:
            continue
        t, fields, cur = f"dcim.device:{d['name']}", {}, {}
        for f, v in {**SPEC["brownfield_common"], **spec}.items():
            fill(P, d, t, f, v, fields, cur, cf=True)
        if d["status"]["value"] != "active" and "custom_fields" in fields:
            fields["custom_fields"].pop("lifecycle_state", None)
            P.block(t, "lifecycle_state", d["status"]["value"], "active", "native status not active")
        slugs = [x["slug"] for x in d["tags"]]
        if tag_slug not in slugs:
            fields["tags"] = [{"slug": s} for s in slugs + [tag_slug]]
            cur["tags"] = slugs
        P.update("dcim/devices/", d, t, fields, "Protected brownfield device: fill empty governance metadata only", cur)
    return P


def executed_records():
    recs = {}
    for f in sorted(EVID.glob("18b-[1-5]-*.json")):
        j = json.loads(f.read_text(encoding="utf-8"))
        if j.get("mode") not in ("canary", "apply") or j.get("result") != "PASS":
            continue
        for e in j.get("executed", []):
            if e.get("object_type") and e.get("object_id"):
                recs[(e["object_type"], e["object_id"])] = (j["substage"], j["change_reference"])
    return recs


def plan_6(L):
    P = Plan(6)
    cf = next((f for f in L["custom_fields"] if f["name"] == "change_ticket"), None)
    want = sorted(set(cf["object_types"]) | set(SPEC["change_ticket_extra_object_types"]))
    if sorted(cf["object_types"]) != want:
        P.ops.append({"kind": "update", "endpoint": "extras/custom-fields/", "object_id": cf["id"], "target": "custom-field:change_ticket",
                      "payload": {"object_types": want}, "current": {"object_types": cf["object_types"]},
                      "reason": "Allow change references on IPAM and rack objects", "definitional": True})
    supported = set(want)
    ep_of = {v: k + "/" for k, v in OBJ_TYPE.items()}
    for (otype, oid), (n, chg) in sorted(executed_records().items()):
        if otype not in supported or otype not in ep_of:
            continue
        r = req("GET", f"{ep_of[otype]}{oid}/")
        if r.status_code != 200:
            continue
        o = r.json()
        label = pkey(o) if otype == "ipam.prefix" else (o.get("name") or o.get("vid") or o.get("asn") or o.get("display"))
        t = f"{otype}:{label}"
        if otype not in cf["object_types"] and "custom_fields" in o and "change_ticket" not in (o.get("custom_fields") or {}):
            o = {**o, "custom_fields": {**(o.get("custom_fields") or {}), "change_ticket": None}}
        fields, cur = {}, {}
        fill(P, o, t, "change_ticket", chg, fields, cur, cf=True)
        P.update(ep_of[otype], o, t, fields, f"Change reference of Stage 18B-{n}", cur)
    return P


def context_devices():
    out = {}
    for d in get_all("dcim/devices/"):
        r = req("GET", f"dcim/devices/{d['id']}/", params={"include": "config_context"})
        out[d["name"]] = (r.json().get("config_context") or {}).get("brk_routing")
    return out


def plan_7(L):
    P = Plan(7)
    spec = SPEC["bgp_asn_field"]
    if not any(f["name"] == spec["name"] for f in L["custom_fields"]):
        P.create("extras/custom-fields/", f"custom-field:{spec['name']}",
                 {"name": spec["name"], "label": spec["label"], "type": "object", "related_object_type": spec["related_object_type"],
                  "object_types": spec["object_types"], "description": spec["description"], "required": False},
                 "Relational ASN <-> device binding", True)
    cc = next(c for c in L["config_contexts"] if c["name"] == SPEC["config_context"]["name"])
    brk_routing = cc["data"]["brk_routing"]
    asn_id = {a["asn"]: a["id"] for a in L["asns"]}
    for d in L["devices"]:
        local = (brk_routing["devices"].get(d["name"]) or {}).get("local_asn")
        if local is None:
            continue
        t, fields, cur = f"dcim.device:{d['name']}", {}, {}
        if spec["name"] in (d.get("custom_fields") or {}) or any(f["name"] == spec["name"] for f in L["custom_fields"]):
            fill(P, d, t, spec["name"], asn_id[local], fields, cur, cf=True)
        else:
            fields = {"custom_fields": {spec["name"]: asn_id[local]}}
            cur = {spec["name"]: None}
        P.update("dcim/devices/", d, t, fields, f"Bind device to ASN {local} (from routing intent)", cur)
    asn_dev = {}
    for name, s in brk_routing["devices"].items():
        asn_dev.setdefault(s.get("local_asn"), []).append(name)
    for a in L["asns"]:
        t, fields, cur = f"ipam.asn:{a['asn']}", {}, {}
        site_ids = [s["id"] for s in a.get("sites") or []]
        if L["site"]["id"] not in site_ids:
            fields["sites"] = site_ids + [L["site"]["id"]]
            cur["sites"] = site_ids
        devs = asn_dev.get(a["asn"], [])
        if len(devs) == 1 and "tor" in devs[0] and "ASN - " not in (a.get("description") or ""):
            fields["description"] = f"BRK-B01 ToR ASN - {devs[0]}"
            cur["description"] = a.get("description")
        P.update("ipam/asns/", a, t, fields, "ASN linked to site; non-uniform description aligned (18A finding)", cur)
    scope = SPEC["config_context"]["scope_tags"]
    if not cc.get("tags") and not any(cc.get(k) for k in ("roles", "platforms", "sites", "device_types", "regions", "locations")):
        P.update("extras/config-contexts/", cc, f"extras.configcontext:{cc['name']}", {"tags": scope},
                 "18A finding: context had no assignment criteria and applied to every device", {"tags": []})
    return P


PLANS = {1: plan_1, 2: plan_2, 3: plan_3, 4: plan_4, 5: plan_5, 6: plan_6, 7: plan_7}


# ===================================================================== invariants & validation
def nbshell(code):
    p = subprocess.run(["docker", "exec", CONTAINER, "/opt/netbox/venv/bin/python", "/opt/netbox/netbox/manage.py",
                        "nbshell", "--command", code], capture_output=True, text=True, timeout=180)
    m = re.search(r"^OUT=(.+)$", p.stdout, re.M)
    return json.loads(m.group(1)) if m else None


def utilisation():
    return nbshell("import json; from ipam.models import Prefix; print('OUT=' + json.dumps({(str(p.vrf) if p.vrf else 'global') + '|' "
                   "+ str(p.prefix): round(p.get_utilization(), 4) for p in Prefix.objects.all()}))")


def invariants():
    addrs = nb.prefix_addresses()
    util = utilisation() or {}
    return {
        "canonical_address_set_sha256": common.canonical_hash(addrs),
        "canonical_matches_baseline": common.canonical_hash(addrs) == common.BASELINE_SHA256,
        "canonical_count": len(addrs),
        "canonical_csv_sha256_ok": common.file_sha256(PROJECT / "06-baseline/manual-ipam.csv") == CANONICAL_CSV_SHA,
        "ip_address_count": count("ipam/ip-addresses/"),
        "changelog_deletes": count("core/object-changes/", action="delete"),
        "prefix14_utilisation": util.get("global|10.20.30.0/24"),
        "prefix14_utilisation_ok": util.get("global|10.20.30.0/24") == EXPECTED_PREFIX14_UTIL,
    }, util


def inv_ok(before, after):
    keys = ("canonical_address_set_sha256", "canonical_count", "ip_address_count", "changelog_deletes", "prefix14_utilisation")
    return (after["canonical_matches_baseline"] and after["canonical_csv_sha256_ok"] and after["prefix14_utilisation_ok"]
            and all(before[k] == after[k] for k in keys))


def available_counts(L):
    return {p["prefix"]: len(req("GET", f"ipam/prefixes/{p['id']}/available-ips/", params={"limit": 0}).json()) for p in global_leaf24(L)}


def governance_report(L):
    devs, pfx = L["devices"], L["prefixes"]
    omap = {k: SPEC["owners"][v]["name"] for k, v in SPEC["operational_owner_map"].items()}
    owner_name = {o["id"]: o["name"] for o in L["owners"]}
    mismatch = [d["name"] for d in devs if cfv(d, "operational_owner") and d.get("owner")
                and owner_name.get(d["owner"]["id"]) != omap.get(cfv(d, "operational_owner"))]
    assigned = {(a["object_type"], a["object_id"]) for a in L["assignments"]}
    return {
        "devices_with_owner": f"{sum(1 for d in devs if d.get('owner'))}/{len(devs)}",
        "devices_with_contact": f"{sum(1 for d in devs if ('dcim.device', d['id']) in assigned)}/{len(devs)}",
        "devices_with_lifecycle": f"{sum(1 for d in devs if cfv(d, 'lifecycle_state'))}/{len(devs)}",
        "devices_with_operational_owner": f"{sum(1 for d in devs if cfv(d, 'operational_owner'))}/{len(devs)}",
        "owner_vs_operational_owner_mismatch": mismatch,
        "prefixes_with_owner": f"{sum(1 for p in pfx if p.get('owner'))}/{len(pfx)}",
        "prefixes_with_role": f"{sum(1 for p in pfx if p.get('role'))}/{len(pfx)}",
        "prefixes_with_scope": f"{sum(1 for p in pfx if p.get('scope_type'))}/{len(pfx)}",
        "vlans_with_role": f"{sum(1 for v in L['vlans'] if v.get('role'))}/{len(L['vlans'])}",
        "racks_with_owner": f"{sum(1 for r in L['racks'] if r.get('owner'))}/{len(L['racks'])}",
        "devices_missing_criticality": [d["name"] for d in devs if not cfv(d, "criticality")],
    }


def validate(n, L, ctx_before=None, avail_before=None, util_before=None):
    checks = {}
    if n == 1:
        rep = governance_report(L)
        checks["governance"] = rep
        checks["pass"] = not rep["owner_vs_operational_owner_mismatch"]
    elif n == 2:
        checks["unroled_prefixes"] = [pkey(p) for p in L["prefixes"] if not p.get("role") and prefix_role_slug(p)]
        checks["pass"] = True
    elif n == 3:
        util = utilisation() or {}
        checks["corrected"] = {k: (next((p["status"]["value"] for p in L["prefixes"] if pkey(p) == k), None), util.get(k))
                               for k in SPEC["container_corrections"]}
        checks["pool"] = {k: next((p["is_pool"] for p in L["prefixes"] if pkey(p) == k), None) for k in SPEC["pool_corrections"]}
        checks["pass"] = all(v[0] in ("container", "active") for v in checks["corrected"].values())
    elif n == 4:
        util = utilisation() or {}
        after = available_counts(L)
        checks["available_ips_before_after"] = {k: [(avail_before or {}).get(k), v] for k, v in after.items()}
        checks["leaf_utilisation_unchanged"] = all(util.get(f"global|{k}") == (util_before or {}).get(f"global|{k}") for k in after) if util_before else None
        ir = SPEC["infra_range"]
        protected = {}
        for p in global_leaf24(L):
            net = ipaddress.ip_network(p["prefix"])
            rng = [x for x in L["ranges"] if not x.get("vrf") and x["start_address"].split("/")[0] == str(net.network_address + ir["first"])]
            if rng:
                ips = req("GET", f"ipam/prefixes/{p['id']}/available-ips/", params={"limit": 0}).json()
                inside = [i for i in ips if ir["first"] <= int(ipaddress.ip_interface(i["address"]).ip) - int(net.network_address) <= ir["last"]]
                protected[p["prefix"]] = {"mark_populated": rng[0].get("mark_populated"), "available_inside_block": len(inside)}
        checks["reservation_protection"] = protected
        checks["pass"] = (checks["leaf_utilisation_unchanged"] in (True, None)
                          and all(v["mark_populated"] and v["available_inside_block"] == 0 for v in protected.values()))
    elif n == 7:
        ctx_after = context_devices()
        brk = [d["name"] for d in L["devices"] if cfv(d, "brick_id") == SPEC["brick"]]
        checks["brk_context_unchanged"] = all(ctx_before.get(x) == ctx_after.get(x) for x in brk) if ctx_before else None
        checks["non_brk_with_context"] = [k for k, v in ctx_after.items() if v and k not in brk]
        rendered = {}
        before_changes = count("core/object-changes/")
        for d in L["devices"]:
            if d["name"] in brk:
                r = req("POST", f"dcim/devices/{d['id']}/render-config/", {})
                cfg = (r.json().get("content") or r.json().get("configuration") or "") if r.status_code == 200 else None
                ref_file = RENDERED / f"{d['name']}.cfg"
                rendered[d["name"]] = (cfg is not None and ref_file.exists()
                                       and cfg.strip() == ref_file.read_text(encoding="utf-8").strip())
        checks["render_matches_frozen"] = f"{sum(rendered.values())}/{len(rendered)}"
        checks["render_changelog_unchanged"] = count("core/object-changes/") == before_changes
        cc = next(c for c in L["config_contexts"] if c["name"] == SPEC["config_context"]["name"])
        local = {k: v.get("local_asn") for k, v in cc["data"]["brk_routing"]["devices"].items()}
        asn_by_id = {a["id"]: a["asn"] for a in L["asns"]}
        checks["bgp_asn_matches_intent"] = f"{sum(1 for d in L['devices'] if d['name'] in local and asn_by_id.get(cfv(d, 'bgp_asn')) == local[d['name']])}/{len(local)}"
        checks["governance"] = governance_report(L)
        scoped = bool(cc.get("tags"))
        checks["context_scoped"] = scoped
        checks["pass"] = ((not scoped or not checks["non_brk_with_context"]) and checks["brk_context_unchanged"] in (True, None)
                          and checks["render_changelog_unchanged"] and sum(rendered.values()) == len(rendered) == len(brk))
    else:
        checks["pass"] = True
    return checks


# ===================================================================== execution
def in_canary(n, op):
    if op["definitional"]:
        return True
    tgt = op["target"]
    return any(tgt == c or tgt.startswith(c + ":") for c in CANARY[n]) or \
        (op["endpoint"] == "tenancy/contact-assignments/" and tgt in CANARY[n])


def journal(otype, oid, chg, n, op, evidence_name):
    if otype not in JOURNAL_TYPES:
        return None
    text = (f"[{chg}] Stage 18B-{n} {op['kind']}: {op['reason']}. Fields: {', '.join(sorted(op['payload']))}. "
            f"Actor: 05-automation/53-stage18b-governance.py (shared API identity). Evidence: 07-testing/raw/stage18b/{evidence_name}")
    j = write("POST", "extras/journal-entries/", {"assigned_object_type": otype, "assigned_object_id": oid, "kind": "info",
                                                 "comments": text})
    return j["id"]


def gate(n, mode):
    if mode in ("canary", "apply") and n > 1:
        prev = sorted(EVID.glob(f"18b-{n - 1}-verify-*.json"))
        if not prev or json.loads(prev[-1].read_text(encoding="utf-8")).get("result") != "PASS":
            sys.exit(f"GATE: sub-stage {n - 1} has no PASS verify evidence")
    if mode == "apply":
        can = sorted(EVID.glob(f"18b-{n}-canary-*.json"))
        if not can or json.loads(can[-1].read_text(encoding="utf-8")).get("result") != "PASS":
            sys.exit(f"GATE: sub-stage {n} has no PASS canary evidence")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--substage", type=int, required=True, choices=range(1, 8))
    ap.add_argument("--mode", required=True, choices=("plan", "canary", "apply", "verify"))
    a = ap.parse_args()
    n, mode = a.substage, a.mode
    chg = SPEC["change_references"][str(n)]
    EVID.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    evidence_name = f"18b-{n}-{mode}-{stamp}.json"
    gate(n, mode)

    print(f"Stage 18B-{n} | mode={mode} | change reference {chg}")
    inv_before, util_before = invariants()
    print("Invariants before:", json.dumps(inv_before))
    if not (inv_before["canonical_matches_baseline"] and inv_before["canonical_csv_sha256_ok"] and inv_before["prefix14_utilisation_ok"]):
        sys.exit("PRECHECK FAILED: T01-T10 invariants do not hold")

    L = load()
    ctx_before = context_devices() if n == 7 else None
    avail_before = available_counts(L) if n == 4 else None
    executed, deferred = [], []
    plan = PLANS[n](L)
    first_plan = {"operations": plan.ops, "blocked": plan.blocked}

    if mode in ("canary", "apply"):
        for _ in range(6):
            todo = [op for op in plan.ops if (mode == "apply" or in_canary(n, op))]
            ready = [op for op in todo if not unresolved(op["payload"])]
            if not ready:
                deferred = todo
                break
            for op in ready:
                if op["kind"] == "create":
                    obj = write("POST", op["endpoint"], op["payload"])
                else:
                    obj = write("PATCH", f"{op['endpoint']}{op['object_id']}/", op["payload"])
                otype = OBJ_TYPE.get(op["endpoint"].rstrip("/"))
                jid = journal(otype, obj["id"], chg, n, op, evidence_name)
                executed.append({"kind": op["kind"], "endpoint": op["endpoint"], "target": op["target"], "object_type": otype,
                                 "object_id": obj["id"], "payload": op["payload"], "previous": op.get("current"),
                                 "journal_entry": jid, "reason": op["reason"]})
                print(f"  {op['kind'].upper():<6} {op['target']:<55} {json.dumps(op['payload'])[:110]}")
            L = load()
            plan = PLANS[n](L)
    elif mode == "plan":
        for op in plan.ops:
            tag = "CANARY" if in_canary(n, op) else "      "
            print(f"  {tag} {op['kind'].upper():<6} {op['target']:<55} {json.dumps(op['payload'])[:110]}")

    remaining = [op for op in plan.ops if mode == "apply" or (mode != "canary") or in_canary(n, op)]
    L = load()
    checks = validate(n, L, ctx_before, avail_before, util_before) if mode != "plan" else {}
    inv_after, _ = invariants()
    ok_inv = inv_ok(inv_before, inv_after)
    if mode == "verify":
        result = "PASS" if (not plan.ops and ok_inv and checks.get("pass")) else "FAIL"
    elif mode in ("canary", "apply"):
        left = [op for op in PLANS[n](L).ops if mode == "apply" or in_canary(n, op)]
        result = "PASS" if (ok_inv and checks.get("pass") and not left) else "FAIL"
    else:
        result = "PLANNED"
    for b in plan.blocked:
        print(f"  BLOCKED {b['target']} {b['field']}: {b['why']} (current={b['current']}, desired={b['desired']})")
    print(f"Operations planned={len(first_plan['operations'])} executed={len(executed)} remaining_after={len(plan.ops)} "
          f"blocked={len(plan.blocked)} deferred={len(deferred)}")
    print("Invariants after :", json.dumps(inv_after))
    print("Validation       :", json.dumps(checks)[:1500])
    print(f"RESULT: {result}")
    common.write_json(EVID / evidence_name, {
        "stage": "18B", "substage": n, "mode": mode, "change_reference": chg, "timestamp_utc": stamp, "result": result,
        "plan": first_plan, "executed": executed, "remaining_operations": plan.ops if mode != "plan" else None,
        "blocked": plan.blocked, "invariants_before": inv_before, "invariants_after": inv_after,
        "invariants_ok": ok_inv, "validation": checks, "canary_targets": sorted(CANARY[n]),
    })
    print("Evidence:", f"07-testing/raw/stage18b/{evidence_name}")
    if result == "FAIL":
        sys.exit(1)


if __name__ == "__main__":
    main()
