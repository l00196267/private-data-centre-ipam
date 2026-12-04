"""
Stage 18C-2 - OOB management plane (2A) and console infrastructure (2B) for BRK-B01.

Usage:
  python 56-stage18c2-oob-console.py --substage P  --mode precheck
  python 56-stage18c2-oob-console.py --substage A1 --mode plan|canary|apply|verify
  ... sub-stages A1 A2 A3 A4 A5 B1 B2 B3 B4 (order in config/stage18c2-oob-console.yaml)

  precheck  read-only: placement, A/B mapping from metadata, ports, IPAM availability, invariants.
  plan      DRY-RUN: compute operations against the live state, write nothing to NetBox.
  canary    apply definitional objects + operations on the documented canary target only.
  apply     apply all remaining operations (requires a PASS canary of the same sub-stage).
  verify    idempotency: the plan must be empty and the sub-stage validation must pass.

Rules (enforced in code):
  * create-missing / fill-empty only; a field holding a different value is BLOCKED, never overwritten;
  * no DELETE is ever issued; brownfield devices and Cisco/Dell device types are never written;
  * every write run checks before/after: T01-T10 canonical set, CSV bytes, Prefix 14 utilisation,
    change-log delete count, IP count delta == IPs created, brownfield snapshot, fabric/routing snapshot;
  * gate: sub-stage N requires a PASS verify of N-1 (A1 requires a PASS precheck); apply requires PASS canary;
  * A/B side of every BRK-B01 device is taken from custom fields fabric_domain AND failure_domain (must agree);
  * primary_ip4 is only set when the address sits on mgmt0 inside the OOB prefix and, for network devices,
    mgmt0 is cabled to the expected OOB switch port.
"""

import argparse
import hashlib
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
SPEC = yaml.safe_load((PROJECT / "05-automation/config/stage18c2-oob-console.yaml").read_text(encoding="utf-8"))
EVID = PROJECT / "07-testing/raw/stage18c"
LOGS = PROJECT / "08-evidence/logs/stage18c"
CANONICAL_CSV_SHA = "57a0df73089b1942b3555a84a4c56b146f2940c658e52787fa510701782000e1"
EXPECTED_PREFIX14_UTIL = 47.2441
CONTAINER = "netbox-lab-netbox-1"
SIDES = ("a", "b")
SW = SPEC["oob_switches"]
CS = SPEC["console_servers"]
NEW_NAMES = {SW["a"]["name"], SW["b"]["name"], CS["a"]["name"], CS["b"]["name"]}

OBJ_TYPE = {"dcim/manufacturers": "dcim.manufacturer", "dcim/device-types": "dcim.devicetype",
            "dcim/devices": "dcim.device", "dcim/cables": "dcim.cable", "dcim/interfaces": "dcim.interface",
            "ipam/ip-addresses": "ipam.ipaddress", "extras/custom-fields": "extras.customfield",
            "tenancy/contact-assignments": "tenancy.contactassignment",
            "dcim/interface-templates": "dcim.interfacetemplate",
            "dcim/console-server-port-templates": "dcim.consoleserverporttemplate",
            "dcim/power-port-templates": "dcim.powerporttemplate"}
JOURNAL_TYPES = {"dcim.manufacturer", "dcim.devicetype", "dcim.device", "dcim.cable", "dcim.interface", "ipam.ipaddress"}
CANARY = {
    "A1": set(),                                   # definitional only: everything is canary
    "A2": {SW["a"]["name"]},
    "A3": {"dub-b01-spine-a"},
    "A4": {"dub-b01-spine-a"},
    "A5": {"dub-b01-spine-a"},
    "B1": {CS["a"]["name"]},
    "B2": {"dub-b01-spine-a"},
    "B3": {CS["a"]["name"]},
    "B4": {SW["a"]["name"]},
}

nb = common.NetBox()
LOGBUF = []


def out(*a):
    s = " ".join(str(x) for x in a)
    LOGBUF.append(s)
    print(s)


# ===================================================================== HTTP helpers
def req(method, path, payload=None, params=None):
    if method == "DELETE":
        raise RuntimeError("DELETE is forbidden in Stage 18C-2")
    return nb.session.request(method, nb.api(path), json=payload, params=params, timeout=180)


def get(path, **params):
    r = req("GET", path, params=params)
    r.raise_for_status()
    return r.json()


def get_all(path, **params):
    params.setdefault("limit", 500)
    j = get(path, **params)
    res = list(j["results"])
    while j.get("next"):
        r = nb.session.get(j["next"], timeout=180)
        r.raise_for_status()
        j = r.json()
        res += j["results"]
    return res


def count(path, **params):
    return int(get(path, limit=1, **params)["count"])


def write(method, path, payload):
    r = req(method, path, payload)
    if r.status_code not in (200, 201):
        raise RuntimeError(f"{method} {path} -> HTTP {r.status_code}: {r.text[:500]}")
    return r.json()


# ===================================================================== small utils
def cfv(obj, field):
    v = (obj.get("custom_fields") or {}).get(field)
    return v.get("value") if isinstance(v, dict) and "value" in v else (v.get("id") if isinstance(v, dict) else v)


def oid(v):
    return v.get("id") if isinstance(v, dict) else v


def empty(v):
    return v in (None, "", [])


def sha(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True, default=str).encode()).hexdigest()


def unresolved(payload):
    return "(new) " in json.dumps(payload)


# ===================================================================== live state
def load():
    L = {}
    for key, ep in {"sites": "dcim/sites/", "locations": "dcim/locations/", "racks": "dcim/racks/",
                    "devices": "dcim/devices/", "roles": "dcim/device-roles/", "manufacturers": "dcim/manufacturers/",
                    "dtypes": "dcim/device-types/", "if_tpl": "dcim/interface-templates/",
                    "csp_tpl": "dcim/console-server-port-templates/", "pp_tpl": "dcim/power-port-templates/",
                    "cp_tpl": "dcim/console-port-templates/", "po_tpl": "dcim/power-outlet-templates/",
                    "interfaces": "dcim/interfaces/", "console_ports": "dcim/console-ports/",
                    "console_server_ports": "dcim/console-server-ports/", "power_ports": "dcim/power-ports/",
                    "cables": "dcim/cables/", "reservations": "dcim/rack-reservations/",
                    "ips": "ipam/ip-addresses/", "prefixes": "ipam/prefixes/", "vlans": "ipam/vlans/",
                    "ranges": "ipam/ip-ranges/", "asns": "ipam/asns/", "vrfs": "ipam/vrfs/",
                    "owners": "users/owners/", "contacts": "tenancy/contacts/", "contact_roles": "tenancy/contact-roles/",
                    "assignments": "tenancy/contact-assignments/", "custom_fields": "extras/custom-fields/",
                    "tags": "extras/tags/", "config_contexts": "extras/config-contexts/"}.items():
        L[key] = get_all(ep)
    L["site"] = next(s for s in L["sites"] if s["name"] == SPEC["site"])
    L["location"] = next(x for x in L["locations"] if x["name"] == SPEC["location"])
    L["dev"] = {d["name"]: d for d in L["devices"]}
    L["rack"] = {r["name"]: r for r in L["racks"]}
    L["oob_prefix"] = next(p for p in L["prefixes"] if p["prefix"] == SPEC["oob"]["prefix"] and not p.get("vrf"))
    L["oob_vlan"] = next(v for v in L["vlans"] if v["vid"] == SPEC["oob"]["vlan_vid"])
    L["oob_available"] = get(f"ipam/prefixes/{L['oob_prefix']['id']}/available-ips/", limit=0)
    L["ifaces_by_dev"] = {}
    for i in L["interfaces"]:
        L["ifaces_by_dev"].setdefault(i["device"]["name"], {})[i["name"]] = i
    L["cp_by_dev"] = {}
    for p in L["console_ports"]:
        L["cp_by_dev"].setdefault(p["device"]["name"], []).append(p)
    L["csp_by_dev"] = {}
    for p in L["console_server_ports"]:
        L["csp_by_dev"].setdefault(p["device"]["name"], {})[p["name"]] = p
    L["ips_by_iface"] = {}
    for ip in L["ips"]:
        if ip.get("assigned_object_type") == "dcim.interface":
            L["ips_by_iface"].setdefault(ip["assigned_object_id"], []).append(ip)
    L["id"] = {
        "owner": {o["name"]: o["id"] for o in L["owners"]},
        "role": {r["slug"]: r["id"] for r in L["roles"]},
        "tag": {t["slug"]: t["id"] for t in L["tags"]},
        "contact": {c["name"]: c["id"] for c in L["contacts"]},
        "contact_role": {c["slug"]: c["id"] for c in L["contact_roles"]},
        "manufacturer": {m["slug"]: m["id"] for m in L["manufacturers"]},
        "dtype": {t["slug"]: t["id"] for t in L["dtypes"]},
    }
    return L


def idref(L, kind, key):
    return L["id"][kind].get(key, f"(new) {kind}:{key}")


# ===================================================================== BRK-B01 mapping (metadata, not names)
def brk_mapping(L):
    """Return ({'a': [...8 devices], 'b': [...]}, problems). Side from fabric_domain AND failure_domain."""
    brk = [d for d in L["devices"] if cfv(d, "brick_id") == SPEC["brick"] and d["name"] not in NEW_NAMES
           and d["role"]["slug"] in ("spine-switch", "tor-switch")]
    side, problems = {"a": [], "b": []}, []
    for d in brk:
        fab, fd = cfv(d, "fabric_domain"), cfv(d, "failure_domain")
        s = {"fabric_a": "a", "fabric_b": "b"}.get(fab)
        if s is None or fd != s:
            problems.append(f"{d['name']}: fabric_domain={fab} failure_domain={fd} disagree/unknown")
            continue
        side[s].append(d)
    for s in SIDES:
        side[s].sort(key=lambda d: (d["role"]["slug"] != "spine-switch", d["rack"]["name"], d["name"]))
    return side, problems


def canonical_network_order(side):
    devs = side["a"] + side["b"]
    return sorted(devs, key=lambda d: (d["role"]["slug"] != "spine-switch", d["name"]))


def switch_port_name(n):
    return f"{SPEC['device_types']['oob_switch']['interfaces']['prefix']}{n}"


def cs_port_name(n):
    return f"{SPEC['device_types']['console_server']['console_server_ports']['prefix']}{n}"


# ===================================================================== plan container
class Plan:
    def __init__(self, sub):
        self.sub, self.ops, self.blocked = sub, [], []

    def create(self, endpoint, target, payload, reason, definitional=False):
        self.ops.append({"kind": "create", "endpoint": endpoint, "target": target, "payload": payload,
                         "reason": reason, "definitional": definitional})

    def update(self, endpoint, obj, target, fields, reason, current=None):
        if fields:
            self.ops.append({"kind": "update", "endpoint": endpoint, "object_id": obj["id"], "target": target,
                             "payload": fields, "current": current or {}, "reason": reason, "definitional": False})

    def block(self, target, field, current, desired, why):
        self.blocked.append({"target": target, "field": field, "current": current, "desired": desired, "why": why})


# ===================================================================== A1 definitions
def expected_templates(kind):
    t, c = SPEC["device_types"][kind], SPEC["type_common"]
    exp = {"dcim/interface-templates/": [], "dcim/console-server-port-templates/": [], "dcim/power-port-templates/": []}
    if t["interfaces"]:
        for n in range(1, t["interfaces"]["count"] + 1):
            exp["dcim/interface-templates/"].append({"name": f"{t['interfaces']['prefix']}{n}", "type": t["interfaces"]["type"]})
    m = c["mgmt_interface"]
    exp["dcim/interface-templates/"].append({"name": m["name"], "type": m["type"], "mgmt_only": m["mgmt_only"]})
    if t["console_server_ports"]:
        for n in range(1, t["console_server_ports"]["count"] + 1):
            exp["dcim/console-server-port-templates/"].append({"name": f"{t['console_server_ports']['prefix']}{n}",
                                                               "type": t["console_server_ports"]["type"]})
    for p in c["power_ports"]:
        exp["dcim/power-port-templates/"].append({"name": p, "type": c["power_port_type"]})
    return exp


TPL_KEY = {"dcim/interface-templates/": "if_tpl", "dcim/console-server-port-templates/": "csp_tpl",
           "dcim/power-port-templates/": "pp_tpl"}


def plan_A1(L):
    P = Plan("A1")
    m = SPEC["manufacturer"]
    if m["slug"] not in L["id"]["manufacturer"]:
        P.create("dcim/manufacturers/", f"dcim.manufacturer:{m['slug']}",
                 {"name": m["name"], "slug": m["slug"], "description": m["description"],
                  "owner": L["id"]["owner"]["Network Engineering"]}, "simulation manufacturer required by NetBox", True)
    for kind, t in SPEC["device_types"].items():
        dt = next((x for x in L["dtypes"] if x["slug"] == t["slug"]), None)
        if dt is None:
            P.create("dcim/device-types/", f"dcim.devicetype:{t['slug']}",
                     {"manufacturer": idref(L, "manufacturer", m["slug"]), "model": t["model"], "slug": t["slug"],
                      "u_height": t["u_height"], "description": t["description"],
                      "owner": L["id"]["owner"]["Network Engineering"],
                      "comments": "SIMULATED generic device type created by Stage 18C-2 (lab only)."},
                     f"generic simulated {kind} device type", True)
        else:
            if dt["model"] != t["model"] or float(dt["u_height"]) != float(t["u_height"]):
                P.block(f"dcim.devicetype:{t['slug']}", "model/u_height", (dt["model"], dt["u_height"]),
                        (t["model"], t["u_height"]), "existing type differs")
        dt_ref = dt["id"] if dt else f"(new) dtype:{t['slug']}"
        for ep, items in expected_templates(kind).items():
            have = {x["name"]: x for x in L[TPL_KEY[ep]] if oid(x.get("device_type")) == (dt or {}).get("id")} if dt else {}
            for it in items:
                if it["name"] in have:
                    cur = have[it["name"]]
                    if (cur.get("type") or {}).get("value") != it["type"]:
                        P.block(f"{ep}{t['slug']}:{it['name']}", "type", cur.get("type"), it["type"], "template differs")
                    continue
                P.create(ep, f"{ep.split('/')[1]}:{t['slug']}:{it['name']}", {"device_type": dt_ref, **it},
                         f"component template for {t['model']}", True)
    for name, extra in SPEC["custom_field_extensions"].items():
        cf = next(c for c in L["custom_fields"] if c["name"] == name)
        missing = [x for x in extra if x not in cf["object_types"]]
        if missing:
            P.update("extras/custom-fields/", cf, f"extras.customfield:{name}",
                     {"object_types": sorted(set(cf["object_types"]) | set(extra))},
                     f"additive object-type extension {missing} so change references can be recorded",
                     {"object_types": cf["object_types"]})
            P.ops[-1]["definitional"] = True
    return P


def type_complete(L, kind):
    t = SPEC["device_types"][kind]
    dt = next((x for x in L["dtypes"] if x["slug"] == t["slug"]), None)
    if not dt:
        return None
    for ep, items in expected_templates(kind).items():
        have = {x["name"] for x in L[TPL_KEY[ep]] if oid(x.get("device_type")) == dt["id"]}
        if not {i["name"] for i in items} <= have:
            return None
    return dt


# ===================================================================== A2 / B1 infrastructure devices
def plan_infra_devices(L, sub, kind, spec_map):
    P = Plan(sub)
    dt = type_complete(L, kind)
    if not dt:
        P.block(kind, "device_type", None, SPEC["device_types"][kind]["slug"], "device type or templates incomplete (A1)")
        return P
    dc = SPEC["device_common"]
    for s in SIDES:
        want = spec_map[s]
        rack = L["rack"][want["rack"]]
        d = L["dev"].get(want["name"])
        if d is None:
            uh = {t["id"]: float(t["u_height"]) for t in L["dtypes"]}
            occupant = [x["name"] for x in L["devices"] if oid(x.get("rack")) == rack["id"] and x.get("position") is not None
                        and float(x["position"]) <= want["position"] < float(x["position"]) + uh[x["device_type"]["id"]]]
            occupant += [f"reservation {r['id']}" for r in L["reservations"]
                         if r["rack"]["id"] == rack["id"] and want["position"] in r["units"]]
            if occupant:
                P.block(want["name"], "position", occupant, f"{want['rack']} U{want['position']}", "rack unit occupied - STOP")
                continue
            P.create("dcim/devices/", want["name"], {
                "name": want["name"], "device_type": dt["id"], "role": L["id"]["role"][dc["role"][kind]],
                "site": L["site"]["id"], "location": L["location"]["id"], "rack": rack["id"],
                "position": want["position"], "face": dc["face"], "status": dc["status"],
                "owner": L["id"]["owner"][dc["owner"]], "tags": [L["id"]["tag"][t] for t in dc["tags"]],
                "custom_fields": {**dc["custom_fields"], "failure_domain": s,
                                  "change_ticket": SPEC["change_references"][sub]},
                "description": f"SIMULATED {SPEC['device_types'][kind]['model']} - BRK-B01 side {s.upper()}",
            }, f"BRK-B01 {kind} side {s.upper()} at {want['rack']} U{want['position']}")
            dev_ref = f"(new) device:{want['name']}"
        else:
            for f, cur, exp in (("device_type", oid(d["device_type"]), dt["id"]), ("rack", oid(d.get("rack")), rack["id"]),
                                ("position", int(d["position"] or 0), want["position"])):
                if cur != exp:
                    P.block(want["name"], f, cur, exp, "existing device differs - not overwritten")
            dev_ref = d["id"]
        have = {(a["contact"]["id"], a["role"]["id"]) for a in L["assignments"]
                if a["object_type"] == "dcim.device" and d and a["object_id"] == d["id"]}
        for c in SPEC["contacts"]:
            key = (L["id"]["contact"][c["contact"]], L["id"]["contact_role"][c["role"]])
            if key in have:
                continue
            P.create("tenancy/contact-assignments/", f"{want['name']}|contact:{c['role']}",
                     {"object_type": "dcim.device", "object_id": dev_ref, "contact": key[0], "role": key[1],
                      "priority": c["priority"]}, f"functional contact {c['contact']} as {c['role']}")
    return P


def plan_A2(L):
    return plan_infra_devices(L, "A2", "oob_switch", SW)


def plan_B1(L):
    return plan_infra_devices(L, "B1", "console_server", CS)


# ===================================================================== cabling helpers
def cable_peer(obj):
    peers = obj.get("link_peers") or []
    return [(p.get("device", {}).get("name"), p.get("name")) for p in peers]


def plan_cable(P, L, sub, target, a_type, a_obj, b_type, b_obj, ctype, label, owner, descr):
    """Create one cable a<->b unless the exact cable exists; BLOCK on any conflicting termination."""
    a_peer, b_peer = cable_peer(a_obj), cable_peer(b_obj)
    want_a = (b_obj["device"]["name"], b_obj["name"])
    if a_obj.get("cable") or b_obj.get("cable"):
        if a_peer == [want_a] and a_obj.get("cable", {}).get("id") == (b_obj.get("cable") or {}).get("id"):
            return
        P.block(target, "cable", {"a": a_peer, "b": b_peer}, want_a, "termination already cabled elsewhere - conflict")
        return
    P.create("dcim/cables/", target, {
        "a_terminations": [{"object_type": a_type, "object_id": a_obj["id"]}],
        "b_terminations": [{"object_type": b_type, "object_id": b_obj["id"]}],
        "type": ctype, "status": "connected", "label": label, "owner": owner, "description": descr,
        "custom_fields": {"change_ticket": SPEC["change_references"][sub]},
    }, descr)


def plan_switch_port_vlan(P, L, target, port, descr):
    fields, cur = {}, {}
    vlan_id = L["oob_vlan"]["id"]
    mode = (port.get("mode") or {}).get("value") if isinstance(port.get("mode"), dict) else port.get("mode")
    if empty(mode):
        fields["mode"], cur["mode"] = "access", mode
    elif mode != "access":
        P.block(target, "mode", mode, "access", "switch port mode differs")
    uv = oid(port.get("untagged_vlan"))
    if empty(uv):
        fields["untagged_vlan"], cur["untagged_vlan"] = vlan_id, uv
    elif uv != vlan_id:
        P.block(target, "untagged_vlan", uv, vlan_id, "switch port VLAN differs")
    if empty(port.get("description")):
        fields["description"], cur["description"] = descr, port.get("description")
    P.update("dcim/interfaces/", port, target, fields, f"OOB access port VLAN {SPEC['oob']['vlan_vid']} {SPEC['oob']['vlan_name']}", cur)


# ===================================================================== A3 OOB cabling
def plan_A3(L):
    P = Plan("A3")
    side, problems = brk_mapping(L)
    for p in problems:
        P.block("mapping", "side", p, None, "A/B metadata inconsistent")
    o = SPEC["oob"]
    owner = L["id"]["owner"][o["ip_owner"]]
    for s in SIDES:
        sw = L["ifaces_by_dev"].get(SW[s]["name"])
        if not sw:
            P.block(SW[s]["name"], "device", None, "present", "OOB switch missing (A2)")
            continue
        for n, d in enumerate(side[s], start=1):
            mg = L["ifaces_by_dev"][d["name"]].get("mgmt0")
            port = sw[switch_port_name(n)]
            if not mg:
                P.block(d["name"], "mgmt0", None, "present", "no mgmt0 interface")
                continue
            label = o["cable_label"].format(side=s.upper(), n=n)
            plan_cable(P, L, "A3", f"{d['name']}|oob-cable", "dcim.interface", mg, "dcim.interface", port,
                       o["cable_type"], label, owner, f"OOB management: {d['name']}:mgmt0 -> {SW[s]['name']}:{port['name']}")
            plan_switch_port_vlan(P, L, f"{d['name']}|oob-switchport", port, f"OOB access - {d['name']} mgmt0")
    return P


# ===================================================================== IPAM helpers
def in_oob(ip):
    return ipaddress.ip_interface(ip["address"]).ip in ipaddress.ip_network(SPEC["oob"]["prefix"]) and not ip.get("vrf")


def allocate(L, targets):
    """Deterministic policy: lowest native available-ips address, targets in canonical order.
    Returns list of (device, iface, status, address_with_mask, ip_obj_or_None)."""
    pool = sorted(ipaddress.ip_interface(a["address"]).ip for a in L["oob_available"])
    plen = ipaddress.ip_network(SPEC["oob"]["prefix"]).prefixlen
    taken, res = set(), []
    for dname, iface in targets:
        cur = [ip for ip in L["ips_by_iface"].get(iface["id"], []) if in_oob(ip)] if iface else []
        if cur:
            res.append((dname, iface, "existing", cur[0]["address"], cur[0]))
            continue
        addr = next(a for a in pool if a not in taken)
        taken.add(addr)
        res.append((dname, iface, "new", f"{addr}/{plen}", None))
    return res


def plan_ip(P, L, sub, target, dname, iface, address):
    o = SPEC["oob"]
    dup = [ip for ip in L["ips"] if not ip.get("vrf") and ipaddress.ip_interface(ip["address"]).ip == ipaddress.ip_interface(address).ip]
    if dup:
        P.block(target, "address", [d["address"] for d in dup], address, "address already exists in global table - collision")
        return
    P.create("ipam/ip-addresses/", target, {
        "address": address, "status": o["ip_status"], "assigned_object_type": "dcim.interface",
        "assigned_object_id": iface["id"], "owner": L["id"]["owner"][o["ip_owner"]],
        "description": f"OOB management - {dname} mgmt0 (VLAN {o['vlan_vid']} {o['vlan_name']})",
        "custom_fields": {"automation_owner": o["ip_automation_owner"], "change_ticket": SPEC["change_references"][sub]},
    }, f"deterministic OOB allocation from {o['prefix']} for {dname}:mgmt0")


def a4_targets(L):
    side, _ = brk_mapping(L)
    t = [(SW[s]["name"], (L["ifaces_by_dev"].get(SW[s]["name"]) or {}).get("mgmt0")) for s in SIDES]
    t += [(d["name"], L["ifaces_by_dev"][d["name"]].get("mgmt0")) for d in canonical_network_order(side)]
    return t


def mgmt_cabled_ok(L, dname):
    """Network device mgmt0 must be cabled to the expected OOB switch port (A3 design)."""
    side, _ = brk_mapping(L)
    for s in SIDES:
        for n, d in enumerate(side[s], start=1):
            if d["name"] == dname:
                mg = L["ifaces_by_dev"][dname].get("mgmt0") or {}
                return cable_peer(mg) == [(SW[s]["name"], switch_port_name(n))]
    for s in SIDES:
        if dname == CS[s]["name"]:
            mg = (L["ifaces_by_dev"].get(dname) or {}).get("mgmt0") or {}
            return cable_peer(mg) == [(SW[s]["name"], switch_port_name(SPEC["oob"]["console_server_switch_port"]))]
    return dname in (SW["a"]["name"], SW["b"]["name"])     # OOB switches: no upstream modelled (see doc)


def plan_A4(L):
    P = Plan("A4")
    for dname, iface, status, address, _ in allocate(L, a4_targets(L)):
        if iface is None:
            P.block(dname, "mgmt0", None, "present", "mgmt0 missing")
            continue
        if not mgmt_cabled_ok(L, dname):
            P.block(dname, "mgmt0", "not cabled to expected OOB port", "cabled", "physical management path invalid - no IP")
            continue
        if status == "new":
            plan_ip(P, L, "A4", f"{dname}|oob-ip", dname, iface, address)
    return P


def plan_primary(P, L, names):
    for dname in names:
        d = L["dev"].get(dname)
        mg = (L["ifaces_by_dev"].get(dname) or {}).get("mgmt0")
        if not d or not mg:
            P.block(dname, "primary_ip4", None, "mgmt0 IP", "device or mgmt0 missing")
            continue
        ips = [ip for ip in L["ips_by_iface"].get(mg["id"], []) if in_oob(ip)]
        if len(ips) != 1 or not mgmt_cabled_ok(L, dname):
            continue                                    # not yet valid: never set primary without the relationship
        cur = oid(d.get("primary_ip4"))
        if cur == ips[0]["id"]:
            continue
        if cur is not None:
            P.block(dname, "primary_ip4", cur, ips[0]["id"], "primary_ip4 already set to a different IP - not overwritten")
            continue
        P.update("dcim/devices/", d, f"{dname}|primary_ip4", {"primary_ip4": ips[0]["id"]},
                 f"primary_ip4 = OOB {ips[0]['address']} on mgmt0", {"primary_ip4": cur})


def plan_A5(L):
    P = Plan("A5")
    names = [n for n, _ in a4_targets(L)]
    for dname in names:
        mg = (L["ifaces_by_dev"].get(dname) or {}).get("mgmt0")
        if not mg or not [ip for ip in L["ips_by_iface"].get(mg["id"], []) if in_oob(ip)]:
            P.block(dname, "primary_ip4", None, "mgmt0 IP", "no OOB IP on mgmt0 (A4)")
    plan_primary(P, L, names)
    return P


# ===================================================================== B2 console cabling
def plan_B2(L):
    P = Plan("B2")
    side, problems = brk_mapping(L)
    for p in problems:
        P.block("mapping", "side", p, None, "A/B metadata inconsistent")
    c = SPEC["console"]
    owner = L["id"]["owner"][SPEC["device_common"]["owner"]]
    for s in SIDES:
        csp = L["csp_by_dev"].get(CS[s]["name"])
        if not csp:
            P.block(CS[s]["name"], "device", None, "present", "console server missing (B1)")
            continue
        if len(side[s]) > c["ports_used"]:
            P.block(CS[s]["name"], "ports", len(side[s]), c["ports_used"], "more devices than allotted ports")
            continue
        for n, d in enumerate(side[s], start=1):
            cps = L["cp_by_dev"].get(d["name"], [])
            if len(cps) != 1:
                P.block(d["name"], "console_port", len(cps), 1, "expected exactly one console port")
                continue
            label = c["cable_label"].format(side=s.upper(), n=n)
            plan_cable(P, L, "B2", f"{d['name']}|console-cable", "dcim.consoleport", cps[0], "dcim.consoleserverport",
                       csp[cs_port_name(n)], c["cable_type"], label, owner,
                       f"Console: {d['name']}:{cps[0]['name']} -> {CS[s]['name']}:{cs_port_name(n)}")
    return P


# ===================================================================== B3 console-server management
def plan_B3(L):
    P = Plan("B3")
    o = SPEC["oob"]
    owner = L["id"]["owner"][o["ip_owner"]]
    n = o["console_server_switch_port"]
    targets = []
    for s in SIDES:
        mg = (L["ifaces_by_dev"].get(CS[s]["name"]) or {}).get("mgmt0")
        sw = L["ifaces_by_dev"].get(SW[s]["name"])
        if not mg or not sw:
            P.block(CS[s]["name"], "mgmt0", None, "present", "console server or OOB switch missing")
            continue
        port = sw[switch_port_name(n)]
        label = o["cable_label"].format(side=s.upper(), n=n)
        plan_cable(P, L, "B3", f"{CS[s]['name']}|oob-cable", "dcim.interface", mg, "dcim.interface", port,
                   o["cable_type"], label, owner, f"OOB management: {CS[s]['name']}:mgmt0 -> {SW[s]['name']}:{port['name']}")
        plan_switch_port_vlan(P, L, f"{CS[s]['name']}|oob-switchport", port, f"OOB access - {CS[s]['name']} mgmt0")
        targets.append((CS[s]["name"], mg))
    for dname, iface, status, address, _ in allocate(L, targets):
        if status == "new" and mgmt_cabled_ok(L, dname):
            plan_ip(P, L, "B3", f"{dname}|oob-ip", dname, iface, address)
    plan_primary(P, L, [t[0] for t in targets])
    return P


# ===================================================================== B4 commission
def plan_B4(L):
    P = Plan("B4")
    rep = full_report(L)
    if not rep["pass"]:
        P.block("BRK-B01", "validation", rep["summary"], "all PASS", "full validation not passing - no commissioning")
        return P
    for name in sorted(NEW_NAMES):
        d = L["dev"][name]
        cur = cfv(d, "commissioning_state")
        if cur == "deployment":
            P.update("dcim/devices/", d, name, {"custom_fields": {"commissioning_state": "complete",
                                                                  "change_ticket": SPEC["change_references"]["B4"]}},
                     "commissioning deployment -> complete after full 16/16 OOB + console validation",
                     {"commissioning_state": cur, "change_ticket": cfv(d, "change_ticket")})
        elif cur != "complete":
            P.block(name, "commissioning_state", cur, "complete", "unexpected state")
    return P


PLANS = {"A1": plan_A1, "A2": plan_A2, "A3": plan_A3, "A4": plan_A4, "A5": plan_A5,
         "B1": plan_B1, "B2": plan_B2, "B3": plan_B3, "B4": plan_B4}


# ===================================================================== validation
def trace_far(path_kind, obj_id):
    tr = get(f"dcim/{path_kind}/{obj_id}/trace/")
    if not tr:
        return None, 0
    far = tr[-1][2]
    if isinstance(far, list):
        far = far[0] if far else None
    return ((far or {}).get("device", {}).get("name"), (far or {}).get("name")) if far else None, len(tr)


def full_report(L, with_traces=False):
    side, problems = brk_mapping(L)
    rows, ok = [], True
    for s in SIDES:
        for n, d in enumerate(side[s], start=1):
            mg = L["ifaces_by_dev"][d["name"]].get("mgmt0") or {}
            ips = [ip for ip in L["ips_by_iface"].get(mg.get("id"), []) if in_oob(ip)]
            cps = L["cp_by_dev"].get(d["name"], [])
            cp = cps[0] if cps else {}
            prim = d.get("primary_ip4") or {}
            r = {
                "device": d["name"], "rack_u": f"{d['rack']['name']}/U{int(d['position'])}",
                "fabric": cfv(d, "fabric_domain"), "side": s, "mgmt0": mg.get("name"),
                "oob_ip": ips[0]["address"] if len(ips) == 1 else [i["address"] for i in ips],
                "mgmt_switch_port": cable_peer(mg), "mgmt_cable": (mg.get("cable") or {}).get("label"),
                "console_port": cp.get("name"), "console_cable": (cp.get("cable") or {}).get("label"),
                "console_server_port": cable_peer(cp), "primary_ip4": prim.get("address"),
                "owner": (d.get("owner") or {}).get("name"), "status": d["status"]["value"],
            }
            r["mgmt_ok"] = r["mgmt_switch_port"] == [(SW[s]["name"], switch_port_name(n))]
            r["ip_ok"] = len(ips) == 1
            r["primary_ok"] = bool(ips) and oid(d.get("primary_ip4")) == ips[0]["id"]
            r["console_ok"] = r["console_server_port"] == [(CS[s]["name"], cs_port_name(n))]
            if with_traces:
                r["mgmt_trace"] = trace_far("interfaces", mg["id"]) if mg.get("cable") else None
                r["console_trace"] = trace_far("console-ports", cp["id"]) if cp.get("cable") else None
                r["mgmt_ok"] = r["mgmt_ok"] and bool(r["mgmt_trace"]) and r["mgmt_trace"][0] == (SW[s]["name"], switch_port_name(n))
                r["console_ok"] = r["console_ok"] and bool(r["console_trace"]) and r["console_trace"][0] == (CS[s]["name"], cs_port_name(n))
            ok = ok and all(r[k] for k in ("mgmt_ok", "ip_ok", "primary_ok", "console_ok"))
            rows.append(r)
    infra = {}
    for kind, m in (("oob_switch", SW), ("console_server", CS)):
        for s in SIDES:
            d = L["dev"].get(m[s]["name"])
            if not d:
                infra[m[s]["name"]] = None
                ok = False
                continue
            mg = (L["ifaces_by_dev"].get(d["name"]) or {}).get("mgmt0") or {}
            ips = [ip for ip in L["ips_by_iface"].get(mg.get("id"), []) if in_oob(ip)]
            rec = {"rack_u": f"{d['rack']['name']}/U{int(d['position'])}", "owner": (d.get("owner") or {}).get("name"),
                   "role": d["role"]["name"], "status": d["status"]["value"], "commissioning": cfv(d, "commissioning_state"),
                   "mgmt_ip": ips[0]["address"] if len(ips) == 1 else None,
                   "primary_ip4": (d.get("primary_ip4") or {}).get("address"), "mgmt_uplink": cable_peer(mg)}
            if kind == "console_server":
                csp = L["csp_by_dev"].get(d["name"], {})
                rec["console_connections"] = sum(1 for p in csp.values() if p.get("cable"))
                rec["spare_ports"] = sorted((p["name"] for p in csp.values() if not p.get("cable")),
                                            key=lambda x: int(re.sub(r"\D", "", x)))
                rec_ok = (rec["console_connections"] == 8 and rec["mgmt_uplink"] == [(SW[s]["name"], switch_port_name(SPEC["oob"]["console_server_switch_port"]))])
            else:
                rec["ports_used"] = sum(1 for k, i in L["ifaces_by_dev"][d["name"]].items() if i.get("cable"))
                rec_ok = rec["ports_used"] == 9
            want_u = m[s]["position"]
            rec_ok = rec_ok and rec["mgmt_ip"] and rec["primary_ip4"] == rec["mgmt_ip"] and rec["owner"] == "Network Engineering" \
                and rec["rack_u"] == f"{m[s]['rack']}/U{want_u}"
            rec["ok"] = bool(rec_ok)
            ok = ok and rec["ok"]
            infra[m[s]["name"]] = rec
    # global integrity
    glob = [ipaddress.ip_interface(ip["address"]).ip for ip in L["ips"] if not ip.get("vrf")]
    dups = sorted({str(a) for a in glob if glob.count(a) > 1})
    term_count = {}
    for c in L["cables"]:
        for t in (c.get("a_terminations") or []) + (c.get("b_terminations") or []):
            k = (t["object_type"], t["object_id"])
            term_count[k] = term_count.get(k, 0) + 1
    conflicts = [k for k, v in term_count.items() if v > 1]
    labels = [c.get("label") for c in L["cables"] if c.get("label")]
    dup_labels = sorted({x for x in labels if labels.count(x) > 1})
    loop_primary = [r["device"] for r in rows if r["primary_ip4"] and r["primary_ip4"].endswith("/32")]
    summary = {
        "devices": len(rows), "mapping_problems": problems,
        "management_paths": f"{sum(r['mgmt_ok'] for r in rows)}/16", "oob_ips": f"{sum(r['ip_ok'] for r in rows)}/16",
        "primary_ip4_on_mgmt0": f"{sum(r['primary_ok'] for r in rows)}/16", "console_paths": f"{sum(r['console_ok'] for r in rows)}/16",
        "duplicate_ips_global": dups, "cable_termination_conflicts": conflicts, "duplicate_cable_labels": dup_labels,
        "primary_is_loopback": loop_primary, "infra_ok": {k: (v or {}).get("ok") for k, v in infra.items()},
    }
    ok = ok and len(rows) == 16 and not problems and not dups and not conflicts and not dup_labels and not loop_primary
    return {"pass": ok, "summary": summary, "rows": rows, "infrastructure": infra}


def validate(sub, L):
    rep = full_report(L, with_traces=sub in ("A3", "B2", "B3", "B4"))
    s = rep["summary"]
    c = {"report_summary": s}
    if sub == "A1":
        c["types"] = {k: bool(type_complete(L, k)) for k in SPEC["device_types"]}
        c["cf_extended"] = {n: all(x in next(f for f in L["custom_fields"] if f["name"] == n)["object_types"] for x in e)
                            for n, e in SPEC["custom_field_extensions"].items()}
        c["pass"] = all(c["types"].values()) and all(c["cf_extended"].values())
    elif sub in ("A2", "B1"):
        m, kind = (SW, "oob_switch") if sub == "A2" else (CS, "console_server")
        recs = {}
        for side_ in SIDES:
            d = L["dev"].get(m[side_]["name"])
            comps = len(L["ifaces_by_dev"].get(m[side_]["name"], {})) + len(L["csp_by_dev"].get(m[side_]["name"], {}))
            contacts = sum(1 for a in L["assignments"] if d and a["object_type"] == "dcim.device" and a["object_id"] == d["id"])
            pp = sum(1 for p in L["power_ports"] if d and p["device"]["id"] == d["id"])
            recs[m[side_]["name"]] = {"exists": bool(d), "rack_u": d and f"{d['rack']['name']}/U{int(d['position'])}",
                                      "owner": d and d["owner"]["name"], "role": d and d["role"]["slug"],
                                      "components": comps, "power_ports": pp, "contacts": contacts,
                                      "failure_domain": d and cfv(d, "failure_domain")}
        exp_comp = 25 if kind == "oob_switch" else 17
        c["devices"] = recs
        c["pass"] = all(r["exists"] and r["components"] == exp_comp and r["power_ports"] == 2 and r["contacts"] == 3
                        and r["owner"] == "Network Engineering" for r in recs.values())
    elif sub == "A3":
        c["pass"] = s["management_paths"] == "16/16" and not s["cable_termination_conflicts"] and not s["duplicate_cable_labels"]
        c["switch_ports_vlan110"] = {SW[x]["name"]: sum(1 for i in L["ifaces_by_dev"].get(SW[x]["name"], {}).values()
                                                        if oid(i.get("untagged_vlan")) == L["oob_vlan"]["id"]) for x in SIDES}
        c["pass"] = c["pass"] and all(v >= 8 for v in c["switch_ports_vlan110"].values())
    elif sub == "A4":
        recs = alloc_records(L, [n for n, _ in a4_targets(L)], "A4")
        c["allocations"] = recs
        c["policy_reproduced"] = policy_reproduced(L, a4_targets(L))
        c["pass"] = (len([r for r in recs if r["address"]]) == 18 and not s["duplicate_ips_global"] and c["policy_reproduced"])
    elif sub == "A5":
        names = [n for n, _ in a4_targets(L)]
        c["primary"] = {n: (L["dev"][n].get("primary_ip4") or {}).get("address") for n in names}
        c["pass"] = s["primary_ip4_on_mgmt0"] == "16/16" and all(c["primary"].values()) and not s["primary_is_loopback"]
    elif sub == "B2":
        c["pass"] = s["console_paths"] == "16/16" and not s["cable_termination_conflicts"] and not s["duplicate_cable_labels"]
    elif sub == "B3":
        c["allocations"] = alloc_records(L, [CS[x]["name"] for x in SIDES], "B3")
        c["pass"] = all(rep["infrastructure"].get(CS[x]["name"], {}) and rep["infrastructure"][CS[x]["name"]]["ok"] for x in SIDES)
    elif sub == "B4":
        c["full_report"] = rep
        c["pass"] = rep["pass"] and all(cfv(L["dev"][n], "commissioning_state") == "complete" for n in NEW_NAMES)
    return c


def canary_check(sub, L):
    """The canary target itself must be fully valid for the sub-stage."""
    if sub in ("A1",):
        return validate("A1", L)["pass"]
    rep = full_report(L, with_traces=sub in ("A3", "B2"))
    row = next((r for r in rep["rows"] if r["device"] == "dub-b01-spine-a"), {})
    if sub == "A3":
        return bool(row.get("mgmt_ok"))
    if sub == "A4":
        return bool(row.get("ip_ok"))
    if sub == "A5":
        return bool(row.get("primary_ok"))
    if sub == "B2":
        return bool(row.get("console_ok"))
    if sub in ("A2", "B1"):
        r = validate(sub, L)["devices"].get(next(iter(CANARY[sub])), {})
        return bool(r.get("exists")) and r.get("contacts") == 3 and r.get("power_ports") == 2
    if sub == "B3":
        d = next(iter(CANARY[sub]))
        mg = (L["ifaces_by_dev"].get(d) or {}).get("mgmt0") or {}
        ips = [ip for ip in L["ips_by_iface"].get(mg.get("id"), []) if in_oob(ip)]
        return mgmt_cabled_ok(L, d) and len(ips) == 1 and oid(L["dev"][d].get("primary_ip4")) == ips[0]["id"]
    if sub == "B4":
        return cfv(L["dev"][next(iter(CANARY[sub]))], "commissioning_state") == "complete"
    return False


def alloc_records(L, names, sub):
    o, recs = SPEC["oob"], []
    for n in names:
        mg = (L["ifaces_by_dev"].get(n) or {}).get("mgmt0") or {}
        ips = [ip for ip in L["ips_by_iface"].get(mg.get("id"), []) if in_oob(ip)]
        ip = ips[0] if ips else {}
        recs.append({"device": n, "interface": "mgmt0", "address": ip.get("address"), "prefix": o["prefix"],
                     "vlan": f"{o['vlan_vid']} {o['vlan_name']}", "owner": (ip.get("owner") or {}).get("name"),
                     "lifecycle": (ip.get("status") or {}).get("value"), "automation_owner": cfv(ip, "automation_owner") if ip else None,
                     "change_reference": cfv(ip, "change_ticket") if ip else None})
    return recs


def policy_reproduced(L, targets):
    """Re-derive the allocation from (available now + addresses we hold) and compare with what exists."""
    held = []
    for _, iface in targets:
        held += [ip for ip in L["ips_by_iface"].get((iface or {}).get("id"), []) if in_oob(ip)]
    pool = sorted({ipaddress.ip_interface(a["address"]).ip for a in L["oob_available"]} |
                  {ipaddress.ip_interface(h["address"]).ip for h in held})
    expected = pool[:len(targets)]
    actual = []
    for _, iface in targets:
        ips = [ip for ip in L["ips_by_iface"].get((iface or {}).get("id"), []) if in_oob(ip)]
        actual.append(ipaddress.ip_interface(ips[0]["address"]).ip if ips else None)
    return actual == expected


# ===================================================================== invariants
def nbshell(code):
    p = subprocess.run(["docker", "exec", CONTAINER, "/opt/netbox/venv/bin/python", "/opt/netbox/netbox/manage.py",
                        "nbshell", "--command", code], capture_output=True, text=True, timeout=180)
    m = re.search(r"^OUT=(.+)$", p.stdout, re.M)
    return json.loads(m.group(1)) if m else None


def prefix14_util():
    r = nbshell("import json; from ipam.models import Prefix; p = Prefix.objects.get(prefix='10.20.30.0/24', vrf=None); "
                "print('OUT=' + json.dumps(round(p.get_utilization(), 4)))")
    return r


def snapshots(L):
    brown = [d for d in L["devices"] if not cfv(d, "brick_id")]
    brown_ids = {d["id"] for d in brown}
    brk = [d for d in L["devices"] if cfv(d, "brick_id") == SPEC["brick"] and d["name"] not in NEW_NAMES]
    brk_ids = {d["id"] for d in brk}
    cisco_dell = {t["id"] for t in L["dtypes"] if t["manufacturer"]["slug"] in ("cisco", "dell-technologies")}
    comp = lambda items, ids: sorted((x["id"], x["name"], x["last_updated"], oid(x.get("cable"))) for x in items if x["device"]["id"] in ids)  # noqa: E731
    brownfield = {
        "devices": sorted((d["id"], d["name"], d["last_updated"], oid(d.get("primary_ip4")), oid(d.get("rack")), d.get("position"))
                          for d in brown),
        "interfaces": comp(L["interfaces"], brown_ids), "console_ports": comp(L["console_ports"], brown_ids),
        "power_ports": comp(L["power_ports"], brown_ids),
        "ips": sorted((ip["id"], ip["address"], ip["last_updated"]) for ip in L["ips"]
                      if ip.get("assigned_object") and ip["assigned_object"].get("device", {}).get("id") in brown_ids),
    }
    fabric_cables = [c for c in L["cables"] if all(t["object_type"] == "dcim.interface" and str((t.get("object") or {}).get("name", "")).startswith("Ethernet")
                                                   for t in (c.get("a_terminations") or []) + (c.get("b_terminations") or []))]
    protected = {
        "fabric_cables": sorted((c["id"], c.get("label"), c["last_updated"], (c.get("type") or ""), sha(c["a_terminations"]), sha(c["b_terminations"])) for c in fabric_cables),
        "brk_non_mgmt_interfaces": sorted((i["id"], i["name"], i["last_updated"], oid(i.get("cable"))) for i in L["interfaces"]
                                          if i["device"]["id"] in brk_ids and i["name"] != "mgmt0"),
        "brk_devices_except_primary": sorted((d["id"], d["name"], oid(d["role"]), oid(d["device_type"]), oid(d.get("platform")),
                                              oid(d.get("rack")), d.get("position"), sha(d["custom_fields"]),
                                              sorted(t["slug"] for t in d["tags"]), oid(d.get("owner")), d["status"]["value"])
                                             for d in brk),
        "underlay_and_loopback_ips": sorted((ip["id"], ip["address"], ip["last_updated"], ip.get("assigned_object_id")) for ip in L["ips"] if ip.get("vrf")),
        "asns": sorted((a["id"], a["asn"], a["last_updated"]) for a in L["asns"]),
        "config_contexts": sorted((c["id"], c["last_updated"], sha(c["data"])) for c in L["config_contexts"]),
        "prefixes": sorted((p["id"], p["prefix"], p["last_updated"]) for p in L["prefixes"]),
        "vlans": sorted((v["id"], v["last_updated"]) for v in L["vlans"]),
        "ip_ranges": sorted((r["id"], r["last_updated"]) for r in L["ranges"]),
        "cisco_dell_device_types": sorted((t["id"], t["last_updated"]) for t in L["dtypes"] if t["id"] in cisco_dell),
        "cisco_dell_templates": sorted((k, x["id"], x["last_updated"]) for k in ("if_tpl", "cp_tpl", "pp_tpl", "csp_tpl", "po_tpl")
                                       for x in L[k] if oid(x.get("device_type")) in cisco_dell),
    }
    return {"brownfield_sha256": sha(brownfield), "protected_sha256": sha(protected),
            "brownfield_counts": {k: len(v) for k, v in brownfield.items()},
            "protected_counts": {k: len(v) for k, v in protected.items()}}


def invariants(L):
    addrs = nb.prefix_addresses()
    return {
        "canonical_address_set_sha256": common.canonical_hash(addrs),
        "canonical_matches_baseline": common.canonical_hash(addrs) == common.BASELINE_SHA256,
        "canonical_count": len(addrs),
        "canonical_csv_sha256_ok": common.file_sha256(PROJECT / "06-baseline/manual-ipam.csv") == CANONICAL_CSV_SHA,
        "prefix14_utilisation": prefix14_util(),
        "ip_address_count": count("ipam/ip-addresses/"),
        "cable_count": count("dcim/cables/"),
        "changelog_total": count("core/object-changes/"),
        "changelog_deletes": count("core/object-changes/", action="delete"),
        **snapshots(L),
    }


def inv_ok(b, a, ips_created):
    t = (a["canonical_matches_baseline"] and a["canonical_csv_sha256_ok"] and a["prefix14_utilisation"] == EXPECTED_PREFIX14_UTIL
         and b["canonical_address_set_sha256"] == a["canonical_address_set_sha256"] and b["canonical_count"] == a["canonical_count"])
    return {
        "t01_t10": bool(t),
        "no_deletes": b["changelog_deletes"] == a["changelog_deletes"],
        "ip_count_delta_matches": a["ip_address_count"] - b["ip_address_count"] == ips_created,
        "brownfield_unchanged": b["brownfield_sha256"] == a["brownfield_sha256"],
        "protected_unchanged": b["protected_sha256"] == a["protected_sha256"],
    }


# ===================================================================== precheck (read-only)
def precheck(L):
    R = {"checks": {}, "facts": {}}
    ck = R["checks"]
    side, problems = brk_mapping(L)
    brk = side["a"] + side["b"]
    R["facts"]["mapping"] = {s: [{"port": n, "device": d["name"], "role": d["role"]["slug"], "rack": d["rack"]["name"],
                                  "fabric_domain": cfv(d, "fabric_domain"), "failure_domain": cfv(d, "failure_domain")}
                                 for n, d in enumerate(side[s], start=1)] for s in SIDES}
    ck["brk_16_devices"] = len(brk) == 16
    ck["mapping_8_8_from_metadata"] = not problems and len(side["a"]) == 8 and len(side["b"]) == 8
    R["facts"]["mapping_problems"] = problems
    mg = {d["name"]: L["ifaces_by_dev"][d["name"]].get("mgmt0") for d in brk}
    ck["mgmt0_present_mgmt_only_uncabled_no_ip"] = all(m and m["mgmt_only"] and not m.get("cable") and not L["ips_by_iface"].get(m["id"])
                                                      for m in mg.values())
    ck["one_console_port_uncabled_each"] = all(len(L["cp_by_dev"].get(d["name"], [])) == 1 and not L["cp_by_dev"][d["name"]][0].get("cable")
                                               for d in brk)
    R["facts"]["primary_ip4_before"] = f"{sum(1 for d in brk if d.get('primary_ip4'))}/16"
    # placement
    place = {}
    for want in (SW["a"], SW["b"], CS["a"], CS["b"]):
        rk = L["rack"][want["rack"]]
        faces = {}
        for face in ("front", "rear"):
            u = get(f"dcim/racks/{rk['id']}/elevation/", face=face, limit=200)
            u = u["results"] if isinstance(u, dict) else u
            faces[face] = [(x["id"], x["occupied"], (x.get("device") or {}).get("name")) for x in u
                           if int(float(x["id"])) == want["position"]]
        resv = [r for r in L["reservations"] if r["rack"]["id"] == rk["id"] and want["position"] in r["units"]]
        free = all(not occ for f in faces.values() for _, occ, _n in f) and not resv
        place[f"{want['rack']} U{want['position']} ({want['name']})"] = {"free_front_rear": free, "elevation": faces,
                                                                         "reservations": [r["id"] for r in resv],
                                                                         "existing_name": want["name"] in L["dev"]}
    R["facts"]["placement"] = place
    ck["u39_u40_free_and_unreserved"] = all(v["free_front_rear"] for v in place.values())
    ck["new_device_names_unused"] = not any(n in L["dev"] for n in NEW_NAMES)
    ck["roles_exist"] = all(r in L["id"]["role"] for r in SPEC["device_common"]["role"].values())
    ck["owner_and_contacts_exist"] = SPEC["device_common"]["owner"] in L["id"]["owner"] and all(
        c["contact"] in L["id"]["contact"] and c["role"] in L["id"]["contact_role"] for c in SPEC["contacts"])
    ck["shared_types_untouched_by_design"] = all(t["slug"] not in L["id"]["dtype"] for t in SPEC["device_types"].values())
    ck["manufacturer_slug_free_or_simulated"] = SPEC["manufacturer"]["slug"] not in L["id"]["manufacturer"]
    # IPAM
    p, v = L["oob_prefix"], L["oob_vlan"]
    R["facts"]["oob_prefix"] = {"prefix": p["prefix"], "status": p["status"]["value"], "vlan": (p.get("vlan") or {}).get("vid"),
                                "role": (p.get("role") or {}).get("name"), "owner": (p.get("owner") or {}).get("name"),
                                "description": p.get("description"), "available": len(L["oob_available"])}
    R["facts"]["oob_vlan"] = {"vid": v["vid"], "name": v["name"], "group": (v.get("group") or {}).get("name")}
    R["facts"]["existing_ips_in_prefix"] = [(ip["address"], (ip.get("assigned_object") or {}).get("device", {}).get("name"))
                                            for ip in L["ips"] if in_oob(ip)]
    R["facts"]["reserved_ranges_in_prefix"] = [(r["start_address"], r["end_address"], r["mark_populated"]) for r in L["ranges"]
                                               if not r.get("vrf") and ipaddress.ip_interface(r["start_address"]).ip in ipaddress.ip_network(p["prefix"])]
    ck["oob_prefix_active_vlan110"] = p["status"]["value"] == "active" and (p.get("vlan") or {}).get("vid") == 110 and v["name"] == "OOB-MGMT"
    ck["oob_available_ge_20"] = len(L["oob_available"]) >= 20
    glob = [ipaddress.ip_interface(ip["address"]).ip for ip in L["ips"] if not ip.get("vrf")]
    ck["no_duplicate_global_ips"] = len(glob) == len(set(glob))
    # predicted allocation: A4 targets (switches not yet existing -> placeholder order), then B3
    order = [SW["a"]["name"], SW["b"]["name"]] + [d["name"] for d in canonical_network_order(side)] + [CS["a"]["name"], CS["b"]["name"]]
    pool = sorted(ipaddress.ip_interface(a["address"]).ip for a in L["oob_available"])
    R["facts"]["predicted_allocation_policy_preview"] = {n: str(pool[i]) for i, n in enumerate(order)}
    R["facts"]["predicted_note"] = "preview only; each address is re-derived from the live available-ips set at allocation time"
    R["pass"] = all(ck.values())
    return R


# ===================================================================== execution
def in_canary(sub, op):
    if op["definitional"]:
        return True
    return op["target"].split("|")[0] in CANARY[sub]


def journal(otype, obj_id, chg, sub, op, evidence_name):
    if otype not in JOURNAL_TYPES:
        return None
    text = (f"[{chg}] Stage 18C-2 {sub} {op['kind']}: {op['reason']}. Fields: {', '.join(sorted(op['payload']))}. "
            f"Actor: 05-automation/56-stage18c2-oob-console.py (shared API identity). Evidence: 07-testing/raw/stage18c/{evidence_name}")
    return write("POST", "extras/journal-entries/", {"assigned_object_type": otype, "assigned_object_id": obj_id,
                                                    "kind": "info", "comments": text})["id"]


def latest(sub, mode):
    f = sorted(EVID.glob(f"18c2-{sub}-{mode}-*.json"))
    return json.loads(f[-1].read_text(encoding="utf-8")).get("result") if f else None


def gate(sub, mode):
    order = SPEC["order"]
    if mode in ("canary", "apply"):
        prev = order[order.index(sub) - 1]
        need = "precheck" if prev == "P" else "verify"
        if latest(prev, need) != "PASS":
            sys.exit(f"GATE: {prev} has no PASS {need} evidence")
    if mode == "apply" and latest(sub, "canary") != "PASS":
        sys.exit(f"GATE: {sub} has no PASS canary evidence")


def finish(sub, mode, stamp, payload):
    name = f"18c2-{sub}-{mode}-{stamp}"
    common.refuse_existing(EVID / f"{name}.json", LOGS / f"{name}.txt")
    common.write_json(EVID / f"{name}.json", payload)
    out(f"Evidence: 07-testing/raw/stage18c/{name}.json")
    LOGS.mkdir(parents=True, exist_ok=True)
    (LOGS / f"{name}.txt").write_text("\n".join(LOGBUF) + "\n", encoding="utf-8")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--substage", required=True, choices=SPEC["order"])
    ap.add_argument("--mode", required=True, choices=("precheck", "plan", "canary", "apply", "verify"))
    a = ap.parse_args()
    sub, mode = a.substage, a.mode
    if (sub == "P") != (mode == "precheck"):
        sys.exit("precheck mode only with --substage P")
    EVID.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    evidence_name = f"18c2-{sub}-{mode}-{stamp}.json"
    out("=" * 100)
    out(f"Stage 18C-2 | substage={sub} | mode={mode} | {stamp} | change reference {SPEC['change_references'].get(sub, '-')}")
    out("=" * 100)
    L = load()
    inv_before = invariants(L)
    out("Invariants before:", json.dumps({k: v for k, v in inv_before.items() if not k.endswith("_counts")}))

    if mode == "precheck":
        R = precheck(L)
        for k, v in R["checks"].items():
            out(f"  {'PASS' if v else 'FAIL'}  {k}")
        out("Facts:", json.dumps(R["facts"], indent=1, default=str))
        t_ok = (inv_before["canonical_matches_baseline"] and inv_before["canonical_csv_sha256_ok"]
                and inv_before["prefix14_utilisation"] == EXPECTED_PREFIX14_UTIL)
        result = "PASS" if (R["pass"] and t_ok) else "FAIL"
        out(f"T01-T10 invariants hold: {t_ok}")
        out(f"RESULT: {result}")
        finish(sub, mode, stamp, {"stage": "18C-2", "substage": sub, "mode": mode, "timestamp_utc": stamp, "result": result,
                                  "precheck": R, "invariants": inv_before})
        sys.exit(0 if result == "PASS" else 1)

    if not (inv_before["canonical_matches_baseline"] and inv_before["canonical_csv_sha256_ok"]
            and inv_before["prefix14_utilisation"] == EXPECTED_PREFIX14_UTIL):
        sys.exit("PRECHECK FAILED: T01-T10 invariants do not hold")
    gate(sub, mode)
    chg = SPEC["change_references"][sub]
    plan = PLANS[sub](L)
    first = {"operations": plan.ops, "blocked": plan.blocked}
    executed, deferred = [], []
    if mode in ("canary", "apply"):
        if plan.blocked:
            for b in plan.blocked:
                out(f"  BLOCKED {b['target']} {b['field']}: {b['why']} (current={b['current']}, desired={b['desired']})")
            sys.exit("STOP: blocked operations present - nothing written")
        for _ in range(8):
            todo = [op for op in plan.ops if mode == "apply" or in_canary(sub, op)]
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
                jid = journal(otype, obj["id"], chg, sub, op, evidence_name)
                executed.append({"kind": op["kind"], "endpoint": op["endpoint"], "target": op["target"], "object_type": otype,
                                 "object_id": obj["id"], "payload": op["payload"], "previous": op.get("current"),
                                 "journal_entry": jid, "reason": op["reason"]})
                out(f"  {op['kind'].upper():<6} {op['target']:<48} {json.dumps(op['payload'], default=str)[:120]}")
            L = load()
            plan = PLANS[sub](L)
            if plan.blocked:
                break
    elif mode == "plan":
        for op in plan.ops:
            tag = "CANARY" if in_canary(sub, op) else "      "
            out(f"  {tag} {op['kind'].upper():<6} {op['target']:<48} {json.dumps(op['payload'], default=str)[:120]}")

    L = load()
    checks = validate(sub, L) if mode != "plan" else {}
    if mode == "canary":
        checks["canary_target_valid"] = canary_check(sub, L)
    inv_after = invariants(L)
    ips_created = sum(1 for e in executed if e["object_type"] == "ipam.ipaddress" and e["kind"] == "create")
    ok = inv_ok(inv_before, inv_after, ips_created)
    remaining = PLANS[sub](L)
    left = [op for op in remaining.ops if mode in ("apply", "verify", "plan") or in_canary(sub, op)]
    if mode == "verify":
        result = "PASS" if (not remaining.ops and not remaining.blocked and all(ok.values()) and checks.get("pass")) else "FAIL"
    elif mode in ("canary", "apply"):
        result = "PASS" if (all(ok.values()) and not left and not remaining.blocked
                            and (checks.get("pass") if mode == "apply" else checks.get("canary_target_valid"))) else "FAIL"
    else:
        result = "PLANNED" if not plan.blocked else "PLANNED-WITH-BLOCKS"
    for b in plan.blocked:
        out(f"  BLOCKED {b['target']} {b['field']}: {b['why']} (current={b['current']}, desired={b['desired']})")
    out(f"Operations planned={len(first['operations'])} executed={len(executed)} remaining={len(left)} "
        f"blocked={len(remaining.blocked)} deferred={len(deferred)} ips_created={ips_created}")
    out("Invariants after :", json.dumps({k: v for k, v in inv_after.items() if not k.endswith("_counts")}))
    out("Invariant checks :", json.dumps(ok))
    out("Validation       :", json.dumps({k: v for k, v in checks.items() if k != "full_report"}, default=str)[:3000])
    out(f"RESULT: {result}")
    finish(sub, mode, stamp, {
        "stage": "18C-2", "substage": sub, "mode": mode, "change_reference": chg, "timestamp_utc": stamp, "result": result,
        "plan": first, "executed": executed, "remaining_operations": left, "blocked": remaining.blocked,
        "invariants_before": inv_before, "invariants_after": inv_after, "invariant_checks": ok,
        "validation": checks, "canary_targets": sorted(CANARY[sub]),
    })
    if result == "FAIL":
        sys.exit(1)


if __name__ == "__main__":
    main()
