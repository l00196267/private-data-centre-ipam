"""
Shared gated-reconciler engine for Stage 18C-3 (power A/B) and 18C-5 (native cooling).

Same contract as 56-stage18c2-oob-console.py (which stays unchanged as committed evidence):
  precheck (read-only) -> plan (dry-run) -> canary -> apply -> verify (idempotency: plan must be empty)
  * create-missing / fill-empty only; a differing value is BLOCKED, never overwritten;
  * DELETE is refused at the HTTP layer;
  * every run records before/after invariants: T01-T10 canonical set + CSV + Prefix 14 utilisation,
    change-log delete count, IP count delta, brownfield snapshot, protected fabric/routing/OOB snapshot;
  * gate: sub-stage N requires PASS verify of N-1 (first requires PASS precheck); apply requires PASS canary.

Protected snapshot (18C-3 definition) = 18C-2 definition + the 18C-2 OOB/console objects (cables, OOB IPs,
primary_ip4), with ONE documented exclusion: the device custom field `power_redundancy_class` is left out
of the BRK device custom-field hash because 18C-3 fills it (fill-empty) by design.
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

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ipam_experiment_common as common  # noqa: E402

PROJECT = Path(__file__).resolve().parent.parent
EVID = PROJECT / "07-testing/raw/stage18c"
LOGS = PROJECT / "08-evidence/logs/stage18c"
CANONICAL_CSV_SHA = "57a0df73089b1942b3555a84a4c56b146f2940c658e52787fa510701782000e1"
EXPECTED_PREFIX14_UTIL = 47.2441
CONTAINER = "netbox-lab-netbox-1"
BRICK = "BRK-B01"
OOB_PREFIX = ipaddress.ip_network("10.10.10.0/24")
NETWORK_ROLES = ("spine-switch", "tor-switch")
OPERATIONAL_ROLES = ("spine-switch", "tor-switch", "management-switch", "console-server")
PROTECTED_CF_EXCLUDE = {"power_redundancy_class"}

OBJ_TYPE = {
    "dcim/manufacturers": "dcim.manufacturer", "dcim/device-types": "dcim.devicetype", "dcim/device-roles": "dcim.devicerole",
    "dcim/devices": "dcim.device", "dcim/cables": "dcim.cable", "dcim/racks": "dcim.rack",
    "dcim/power-panels": "dcim.powerpanel", "dcim/power-feeds": "dcim.powerfeed",
    "dcim/power-port-templates": "dcim.powerporttemplate", "dcim/power-outlet-templates": "dcim.poweroutlettemplate",
    "dcim/cooling-sources": "dcim.coolingsource", "dcim/cooling-feeds": "dcim.coolingfeed",
    "extras/custom-fields": "extras.customfield", "tenancy/contact-assignments": "tenancy.contactassignment",
}
JOURNAL_TYPES = {"dcim.devicetype", "dcim.devicerole", "dcim.device", "dcim.cable", "dcim.rack", "dcim.powerpanel",
                 "dcim.powerfeed", "dcim.coolingsource", "dcim.coolingfeed"}

nb = common.NetBox()
LOGBUF = []


def out(*a):
    s = " ".join(str(x) for x in a)
    LOGBUF.append(s)
    print(s)


# ===================================================================== HTTP
def req(method, path, payload=None, params=None):
    if method == "DELETE":
        raise RuntimeError("DELETE is forbidden in Stage 18C")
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
    if path.rstrip("/") == OBJECT_CHANGES.rstrip("/"):
        return object_change_count(**params)
    return int(get(path, limit=1, **params)["count"])


# ===================================================================== change-log adapter (Stage 18F)
# Observed NetBox 4.7.1 API serialization limitation (observed SerializerNotFound condition, 2026-12-05, Stage 18F F1 canary):
# GET core/object-changes/ returns HTTP 500 "Could not determine serializer for dcim.PortTemplateMapping" whenever the
# returned PAGE contains a change record of the internal port-mapping models (dcim.porttemplatemapping, dcim.portmapping)
# created with front/rear ports. The count itself is computed server-side and is unaffected.
# Therefore:
#   A. COUNTS (total, deletes) use a count-only request ordered by id (limit=1: the single serialized row is the oldest
#      record). Every record - including the port-mapping records - is still counted. Failure raises (fail-closed, never 0).
#   B. DETAILED inspection must be bounded (time window / request id / object type) and may exclude the internal mapping
#      types from SERIALIZATION ONLY; their ContentType ids are resolved dynamically, never hard-coded.
OBJECT_CHANGES = "core/object-changes/"
DETAIL_SERIALIZER_EXCLUSIONS = (("dcim", "portmapping"), ("dcim", "porttemplatemapping"))


def object_change_count(**filters):
    """Server-side count of change records matching filters, without serializing the result set. Raises on any HTTP error."""
    r = req("GET", OBJECT_CHANGES, params={**filters, "limit": 1, "ordering": "id"})
    r.raise_for_status()
    return int(r.json()["count"])


def object_type_ids(pairs):
    """{app_label.model: ContentType id} resolved live from core/object-types (missing models are simply absent)."""
    res = {}
    for app, model in pairs:
        r = req("GET", "core/object-types/", params={"app_label": app, "model": model, "limit": 5})
        r.raise_for_status()
        for o in r.json()["results"]:
            if o.get("app_label") == app and o.get("model") == model:
                res[f"{app}.{model}"] = o["id"]
    return res


def bounded_object_changes(*, time_after=None, request_id=None, changed_object_type=None, changed_object_id=None,
                           exclude_unserializable=True):
    """Detailed change records for a BOUNDED query. Returns (records, scope). Refuses an unbounded query."""
    params = {k: v for k, v in (("time_after", time_after), ("request_id", request_id), ("changed_object_type", changed_object_type),
                                ("changed_object_id", changed_object_id)) if v is not None}
    if not params:
        raise ValueError("bounded_object_changes: refuse to enumerate the whole change log (give a time window, request id or object)")
    excl = object_type_ids(DETAIL_SERIALIZER_EXCLUSIONS) if exclude_unserializable else {}
    q = dict(params, limit=500, ordering="id")
    if excl:
        q["changed_object_type_id__n"] = sorted(excl.values())
    recs, url = [], OBJECT_CHANGES
    while url:
        r = req("GET", url, params=q) if url == OBJECT_CHANGES else nb.session.get(url, timeout=180)
        r.raise_for_status()
        j = r.json()
        recs += j["results"]
        url = j.get("next")
    total_in_scope = object_change_count(**params)
    scope = {"filters": params, "detailed_change_records_inspected": len(recs), "records_in_scope_total_count": total_in_scope,
             "change_log_serializer_exclusions_for_detail_only": excl,
             "excluded_from_detail_count": total_in_scope - len(recs)}
    return recs, scope


def options(path):
    r = nb.session.options(nb.api(path), timeout=60)
    r.raise_for_status()
    return r.json().get("actions", {}).get("POST", {})


def write(method, path, payload):
    r = req(method, path, payload)
    if r.status_code not in (200, 201):
        raise RuntimeError(f"{method} {path} -> HTTP {r.status_code}: {r.text[:500]}")
    return r.json()


# ===================================================================== convergence (read-back postcondition)
# Every state-changing operation is followed by an authoritative GET of the object and an evaluation of the intended
# postcondition. HTTP success alone is NOT success: NetBox can accept a PATCH and keep a different value (e.g. 4.7.1
# Rack.copy_racktype_attrs() overwrites rack.cooling_capability from the shared RackType - 18c5-K4 canary 20261204T230009Z).
HTTP_SUCCESS_AND_CONVERGED = "HTTP_SUCCESS_AND_CONVERGED"
HTTP_SUCCESS_BUT_NOT_CONVERGED = "HTTP_SUCCESS_BUT_NOT_CONVERGED"   # target marked FAILED_NON_CONVERGENT, never retried
HTTP_FAILURE = "HTTP_FAILURE"
BLOCKED_BY_POLICY = "BLOCKED_BY_POLICY"
ALREADY_DESIRED_STATE = "ALREADY_DESIRED_STATE"
FAILED_NON_CONVERGENT = "FAILED_NON_CONVERGENT"
MAX_ATTEMPTS_PER_TARGET_ACTION = 1   # no automatic retry until a workflow defines safe retry semantics


def _scalar_eq(w, h):
    if isinstance(h, dict):                       # choice {"value",..} or FK {"id",..} rendered by the API
        h = h.get("value", h.get("id"))
    if w is None or h is None:
        return w is None and h is None
    try:
        return float(w) == float(h)
    except (TypeError, ValueError):
        return str(w) == str(h)


def matches(want, have):
    """True when the live representation `have` satisfies the written value `want` (dicts: keys of want only;
    lists: same length, every wanted element present; scalars: compared against choice value / FK id)."""
    if isinstance(want, dict):
        return isinstance(have, dict) and all(matches(v, have.get(k)) for k, v in want.items())
    if isinstance(want, list):
        return (isinstance(have, list) and len(want) == len(have)
                and all(any(matches(w, h) for h in have) for w in want))
    return _scalar_eq(want, have)


def postcondition(payload, obj):
    """Fields of payload that the live object does NOT hold. Empty dict = converged."""
    diff = {}
    for k, w in payload.items():
        h = obj.get(k)
        if k == "custom_fields":
            bad = {ck: {"desired": cw, "read_back": (h or {}).get(ck)} for ck, cw in w.items() if not matches(cw, (h or {}).get(ck))}
            if bad:
                diff[k] = bad
        elif not matches(w, h):
            diff[k] = {"desired": w, "read_back": h if not isinstance(h, dict) else {x: h.get(x) for x in ("id", "value", "name") if x in h}}
    return diff


def _subset(obj, payload):
    if not isinstance(obj, dict):
        return obj
    keep = {"id", "last_updated", "url"} | set(payload)
    return {k: v for k, v in obj.items() if k in keep}


def execute_op(op):
    """One state-changing operation with read-back. Returns a record whose 'outcome' is one of the constants above.
    Never raises on HTTP errors; never retries."""
    rec = {"kind": op["kind"], "endpoint": op["endpoint"], "target": op["target"], "payload": op["payload"],
           "previous": op.get("current"), "reason": op["reason"]}
    if op["kind"] == "update":
        path = f"{op['endpoint']}{op['object_id']}/"
        pre = req("GET", path)
        if pre.status_code == 200 and not postcondition(op["payload"], pre.json()):
            rec.update(outcome=ALREADY_DESIRED_STATE, object_id=op["object_id"], http_status=None)
            return rec
        r = req("PATCH", path, op["payload"])
    else:
        r = req("POST", op["endpoint"], op["payload"])
    rec["http_status"] = r.status_code
    if r.status_code not in (200, 201):
        rec.update(outcome=HTTP_FAILURE, object_id=op.get("object_id"), http_response=r.text[:2000])
        return rec
    body = r.json()
    rec["object_id"] = body["id"]
    rec["http_response"] = _subset(body, op["payload"])
    rb = req("GET", f"{op['endpoint']}{body['id']}/")
    rec["read_back_http_status"] = rb.status_code
    if rb.status_code != 200:
        rec.update(outcome=HTTP_SUCCESS_BUT_NOT_CONVERGED, status=FAILED_NON_CONVERGENT, read_back=None,
                   non_converged_fields={"_object": "read-back GET failed"})
        return rec
    live = rb.json()
    rec["read_back"] = _subset(live, op["payload"])
    diff = postcondition(op["payload"], live)
    if diff:
        rec.update(outcome=HTTP_SUCCESS_BUT_NOT_CONVERGED, status=FAILED_NON_CONVERGENT, non_converged_fields=diff)
    else:
        rec["outcome"] = HTTP_SUCCESS_AND_CONVERGED
    return rec


# ===================================================================== utils
def cfv(obj, field):
    v = (obj.get("custom_fields") or {}).get(field)
    return v.get("value") if isinstance(v, dict) and "value" in v else (v.get("id") if isinstance(v, dict) else v)


def oid(v):
    return v.get("id") if isinstance(v, dict) else v


def val(v):
    return v.get("value") if isinstance(v, dict) else v


def empty(v):
    return v in (None, "", [])


def sha(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True, default=str).encode()).hexdigest()


def unresolved(payload):
    return "(new) " in json.dumps(payload)


def in_oob(ip):
    return not ip.get("vrf") and ipaddress.ip_interface(ip["address"]).ip in OOB_PREFIX


# ===================================================================== live state
ENDPOINTS = {
    "sites": "dcim/sites/", "locations": "dcim/locations/", "racks": "dcim/racks/", "devices": "dcim/devices/",
    "roles": "dcim/device-roles/", "manufacturers": "dcim/manufacturers/", "dtypes": "dcim/device-types/",
    "if_tpl": "dcim/interface-templates/", "csp_tpl": "dcim/console-server-port-templates/",
    "pp_tpl": "dcim/power-port-templates/", "cp_tpl": "dcim/console-port-templates/", "po_tpl": "dcim/power-outlet-templates/",
    "interfaces": "dcim/interfaces/", "console_ports": "dcim/console-ports/", "console_server_ports": "dcim/console-server-ports/",
    "power_ports": "dcim/power-ports/", "power_outlets": "dcim/power-outlets/", "power_panels": "dcim/power-panels/",
    "power_feeds": "dcim/power-feeds/", "cooling_sources": "dcim/cooling-sources/", "cooling_feeds": "dcim/cooling-feeds/",
    "cooling_intakes": "dcim/cooling-intakes/", "cooling_outflows": "dcim/cooling-outflows/",
    "cables": "dcim/cables/", "reservations": "dcim/rack-reservations/", "ips": "ipam/ip-addresses/",
    "prefixes": "ipam/prefixes/", "vlans": "ipam/vlans/", "ranges": "ipam/ip-ranges/", "asns": "ipam/asns/",
    "owners": "users/owners/", "contacts": "tenancy/contacts/", "contact_roles": "tenancy/contact-roles/",
    "assignments": "tenancy/contact-assignments/", "custom_fields": "extras/custom-fields/", "tags": "extras/tags/",
    "config_contexts": "extras/config-contexts/",
}


def load():
    L = {k: get_all(ep) for k, ep in ENDPOINTS.items()}
    L["dev"] = {d["name"]: d for d in L["devices"]}
    L["rack"] = {r["name"]: r for r in L["racks"]}
    L["by_dev"] = {}
    for key in ("interfaces", "console_ports", "console_server_ports", "power_ports", "power_outlets"):
        for x in L[key]:
            L["by_dev"].setdefault(key, {}).setdefault(x["device"]["name"], {})[x["name"]] = x
    L["ips_by_iface"] = {}
    for ip in L["ips"]:
        if ip.get("assigned_object_type") == "dcim.interface":
            L["ips_by_iface"].setdefault(ip["assigned_object_id"], []).append(ip)
    L["id"] = {
        "owner": {o["name"]: o["id"] for o in L["owners"]}, "role": {r["slug"]: r["id"] for r in L["roles"]},
        "tag": {t["slug"]: t["id"] for t in L["tags"]}, "contact": {c["name"]: c["id"] for c in L["contacts"]},
        "contact_role": {c["slug"]: c["id"] for c in L["contact_roles"]},
        "manufacturer": {m["slug"]: m["id"] for m in L["manufacturers"]}, "dtype": {t["slug"]: t["id"] for t in L["dtypes"]},
        "panel": {p["name"]: p["id"] for p in L["power_panels"]}, "csource": {c["name"]: c["id"] for c in L["cooling_sources"]},
    }
    return L


def comp(L, key, dname):
    return (L["by_dev"].get(key) or {}).get(dname) or {}


def idref(L, kind, key):
    return L["id"][kind].get(key, f"(new) {kind}:{key}")


def operational_devices(L):
    """BRK-B01 operational infrastructure (network + OOB + console), from metadata (brick_id + role)."""
    return sorted((d for d in L["devices"] if cfv(d, "brick_id") == BRICK and d["role"]["slug"] in OPERATIONAL_ROLES),
                  key=lambda d: (d["rack"]["name"], -float(d["position"] or 0), d["name"]))


def network_devices(L):
    return [d for d in L["devices"] if cfv(d, "brick_id") == BRICK and d["role"]["slug"] in NETWORK_ROLES]


# ===================================================================== plan container
class Plan:
    def __init__(self, sub):
        self.sub, self.ops, self.blocked, self.constraints = sub, [], [], []

    def constraint(self, target, field, why, classification="TYPE-CONTROLLED / NOT APPLIED"):
        """A desired value that is deliberately NOT written because the live model controls it elsewhere."""
        self.constraints.append({"target": target, "field": field, "classification": classification, "why": why})

    def create(self, endpoint, target, payload, reason, definitional=False):
        self.ops.append({"kind": "create", "endpoint": endpoint, "target": target, "payload": payload,
                         "reason": reason, "definitional": definitional})

    def update(self, endpoint, obj, target, fields, reason, current=None, definitional=False):
        if fields:
            self.ops.append({"kind": "update", "endpoint": endpoint, "object_id": obj["id"], "target": target,
                             "payload": fields, "current": current or {}, "reason": reason, "definitional": definitional})

    def block(self, target, field, current, desired, why):
        self.blocked.append({"target": target, "field": field, "current": current, "desired": desired, "why": why})


def fill(P, endpoint, obj, target, desired, reason, extra=None):
    """Fill-empty PATCH: empty fields are set, equal fields skipped, differing fields BLOCKED."""
    fields, cur = {}, {}
    for f, want in desired.items():
        have = val(obj.get(f)) if f != "custom_fields" else None
        if f == "custom_fields":
            cf_set = {}
            for k, w in want.items():
                h = cfv(obj, k)
                if empty(h):
                    cf_set[k] = w
                    cur[f"cf.{k}"] = h
                elif h != w:
                    P.block(target, f"cf.{k}", h, w, "custom field holds a different value - not overwritten")
            if cf_set:
                fields["custom_fields"] = cf_set
            continue
        if isinstance(obj.get(f), dict) and "id" in obj[f]:
            have = obj[f]["id"]
        if empty(have):
            fields[f], cur[f] = want, have
        elif str(have) != str(want):
            P.block(target, f, have, want, "field holds a different value - not overwritten")
    if fields and extra:
        fields.setdefault("custom_fields", {}).update(extra)
    P.update(endpoint, obj, target, fields, reason, cur)


def cf_extension(P, L, extensions):
    for name, extra in extensions.items():
        cf = next(c for c in L["custom_fields"] if c["name"] == name)
        missing = [x for x in extra if x not in cf["object_types"]]
        if missing:
            P.update("extras/custom-fields/", cf, f"extras.customfield:{name}",
                     {"object_types": sorted(set(cf["object_types"]) | set(extra))},
                     f"additive object-type extension {missing} so change references can be recorded",
                     {"object_types": cf["object_types"]}, definitional=True)


def cf_extended(L, extensions):
    return {n: all(x in next(f for f in L["custom_fields"] if f["name"] == n)["object_types"] for x in e)
            for n, e in extensions.items()}


def link_peers(obj):
    return [((p.get("device") or {}).get("name") or (p.get("power_panel") and p.get("name")), p.get("name"))
            for p in obj.get("link_peers") or []]


def plan_cable(P, chg, target, a_type, a_obj, b_type, b_obj, ctype, label, owner, descr):
    """Create one cable a<->b unless that exact cable exists; BLOCK on any conflicting termination."""
    if a_obj.get("cable") or b_obj.get("cable"):
        if a_obj.get("cable") and oid(a_obj["cable"]) == oid(b_obj.get("cable")):
            return
        P.block(target, "cable", {"a": link_peers(a_obj), "b": link_peers(b_obj)}, (a_obj.get("name"), b_obj.get("name")),
                "termination already cabled elsewhere - conflict")
        return
    P.create("dcim/cables/", target, {
        "a_terminations": [{"object_type": a_type, "object_id": a_obj["id"]}],
        "b_terminations": [{"object_type": b_type, "object_id": b_obj["id"]}],
        "type": ctype, "status": "connected", "label": label, "owner": owner, "description": descr,
        "custom_fields": {"change_ticket": chg},
    }, descr)


def global_integrity(L):
    glob = [ipaddress.ip_interface(ip["address"]).ip for ip in L["ips"] if not ip.get("vrf")]
    dups = sorted({str(a) for a in glob if glob.count(a) > 1})
    term_count = {}
    for c in L["cables"]:
        for t in (c.get("a_terminations") or []) + (c.get("b_terminations") or []):
            k = (t["object_type"], t["object_id"])
            term_count[k] = term_count.get(k, 0) + 1
    conflicts = [list(k) for k, v in term_count.items() if v > 1]
    labels = [c.get("label") for c in L["cables"] if c.get("label")]
    dup_labels = sorted({x for x in labels if labels.count(x) > 1})
    return {"duplicate_ips_global": dups, "cable_termination_conflicts": conflicts, "duplicate_cable_labels": dup_labels}


# ===================================================================== traces
def trace(kind, obj_id):
    return get(f"dcim/{kind}/{obj_id}/trace/")


def _end(x):
    if isinstance(x, list):
        x = x[0] if x else None
    return x or {}


def power_path(L, pp):
    """PSU -> outlet (PDU) -> PDU inlet -> feed -> panel. None when the PSU is not cabled.

    NetBox 4.7.1 ends the native power-port trace at the PDU outlet; the PDU starts a new path at its inlet.
    The full path therefore uses two native hops: trace(PSU) -> outlet; outlet.power_port (the inlet the outlet
    is fed from, a native relation) -> trace(inlet) -> power feed (identified by its API URL)."""
    if not pp.get("cable"):
        return None
    tr = trace("power-ports", pp["id"])
    if not tr:
        return None
    first_far = _end(tr[-1][2])
    if "/power-outlets/" not in str(first_far.get("url")):
        return {"outlet": None, "pdu": None, "feed": None, "feed_failure_domain": None, "feed_type": None, "panel": None,
                "segments": len(tr), "pdu_cable": (pp.get("cable") or {}).get("label"), "error": "PSU does not end at a PDU outlet"}
    outlet = get(f"dcim/power-outlets/{first_far['id']}/")
    inlet_id = oid(outlet.get("power_port"))
    feed, inlet_name, seg2 = None, None, 0
    if inlet_id:
        tr2 = trace("power-ports", inlet_id)
        seg2 = len(tr2)
        far2 = _end(tr2[-1][2]) if tr2 else {}
        inlet_name = (outlet.get("power_port") or {}).get("name")
        if "/power-feeds/" in str(far2.get("url")):
            feed = next((f for f in L["power_feeds"] if f["id"] == far2["id"]), None)
    return {
        "outlet": ((first_far.get("device") or {}).get("name"), first_far.get("name")),
        "pdu": (first_far.get("device") or {}).get("name"), "pdu_inlet": inlet_name,
        "feed": feed and feed["name"], "feed_failure_domain": feed and cfv(feed, "failure_domain"),
        "feed_type": feed and val(feed.get("type")), "panel": feed and feed["power_panel"]["name"],
        "segments": len(tr) + seg2, "pdu_cable": (pp.get("cable") or {}).get("label"),
    }


# ===================================================================== invariants
def nbshell(code):
    p = subprocess.run(["docker", "exec", CONTAINER, "/opt/netbox/venv/bin/python", "/opt/netbox/netbox/manage.py",
                        "nbshell", "--command", code], capture_output=True, text=True, timeout=180)
    m = re.search(r"^OUT=(.+)$", p.stdout, re.M)
    return json.loads(m.group(1)) if m else None


def prefix14_util():
    return nbshell("import json; from ipam.models import Prefix; p = Prefix.objects.get(prefix='10.20.30.0/24', vrf=None); "
                   "print('OUT=' + json.dumps(round(p.get_utilization(), 4)))")


def snapshots(L):
    brown = [d for d in L["devices"] if not cfv(d, "brick_id")]
    brown_ids = {d["id"] for d in brown}
    brk = network_devices(L)
    brk_ids = {d["id"] for d in brk}
    cisco_dell = {t["id"] for t in L["dtypes"] if t["manufacturer"]["slug"] in ("cisco", "dell-technologies")}
    cmp_ = lambda items, ids: sorted((x["id"], x["name"], x["last_updated"], oid(x.get("cable"))) for x in items if x["device"]["id"] in ids)  # noqa: E731
    brownfield = {
        "devices": sorted((d["id"], d["name"], d["last_updated"], oid(d.get("primary_ip4")), oid(d.get("rack")), d.get("position"))
                          for d in brown),
        "interfaces": cmp_(L["interfaces"], brown_ids), "console_ports": cmp_(L["console_ports"], brown_ids),
        "power_ports": cmp_(L["power_ports"], brown_ids),
        "ips": sorted((ip["id"], ip["address"], ip["last_updated"]) for ip in L["ips"]
                      if ip.get("assigned_object") and ip["assigned_object"].get("device", {}).get("id") in brown_ids),
    }
    fabric_cables = [c for c in L["cables"] if all(t["object_type"] == "dcim.interface" and str((t.get("object") or {}).get("name", "")).startswith("Ethernet")
                                                   for t in (c.get("a_terminations") or []) + (c.get("b_terminations") or []))]
    cf_hash = lambda d: sha({k: v for k, v in (d.get("custom_fields") or {}).items() if k not in PROTECTED_CF_EXCLUDE})  # noqa: E731
    protected = {
        "fabric_cables": sorted((c["id"], c.get("label"), c["last_updated"], (c.get("type") or ""), sha(c["a_terminations"]), sha(c["b_terminations"])) for c in fabric_cables),
        "brk_non_mgmt_interfaces": sorted((i["id"], i["name"], i["last_updated"], oid(i.get("cable"))) for i in L["interfaces"]
                                          if i["device"]["id"] in brk_ids and i["name"] != "mgmt0"),
        "brk_devices_identity": sorted((d["id"], d["name"], oid(d["role"]), oid(d["device_type"]), oid(d.get("platform")),
                                        oid(d.get("rack")), d.get("position"), cf_hash(d),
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
        # 18C-2 OOB / console objects
        "oob_console_cables": sorted((c["id"], c.get("label"), c["last_updated"], sha(c["a_terminations"]), sha(c["b_terminations"]))
                                     for c in L["cables"] if str(c.get("label") or "").startswith(("BRK-B01-OOB-", "BRK-B01-CON-"))),
        "oob_ips": sorted((ip["id"], ip["address"], ip["last_updated"], ip.get("assigned_object_id")) for ip in L["ips"] if in_oob(ip)),
        # scoped to the operational roles (16 network + 4 OOB/console). Before 18C-3 C3 this enumerated every BRK-B01
        # device, so new PDUs (no primary_ip4) changed the hash without any protected object changing (false positive,
        # proven in 18c3-C3-canary-20261204T201044Z: hash without PDUs == 1f101059...). Scoping keeps the hash identical.
        "primary_ip4": sorted((d["name"], oid(d.get("primary_ip4"))) for d in L["devices"]
                              if cfv(d, "brick_id") == BRICK and d["role"]["slug"] in OPERATIONAL_ROLES),
    }
    return {"brownfield_sha256": sha(brownfield), "protected_sha256": sha(protected),
            "protected_component_sha256": {k: sha(v)[:16] for k, v in protected.items()},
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
        "changelog_total": object_change_count(),                 # count-only adapter (see change-log adapter note)
        "changelog_deletes": object_change_count(action="delete"),
        **snapshots(L),
    }


def t_ok(i):
    return bool(i["canonical_matches_baseline"] and i["canonical_csv_sha256_ok"] and i["prefix14_utilisation"] == EXPECTED_PREFIX14_UTIL)


def inv_ok(b, a):
    return {
        "t01_t10": t_ok(a) and b["canonical_address_set_sha256"] == a["canonical_address_set_sha256"] and b["canonical_count"] == a["canonical_count"],
        "no_deletes": b["changelog_deletes"] == a["changelog_deletes"],
        "ip_count_unchanged": a["ip_address_count"] == b["ip_address_count"],
        "brownfield_unchanged": b["brownfield_sha256"] == a["brownfield_sha256"],
        "protected_unchanged": b["protected_sha256"] == a["protected_sha256"],
    }


# ===================================================================== runner
class Stage:
    """cfg: name, prefix, order, change_references, plans{sub: fn(L)->Plan}, validate(sub, L)->dict,
    canary_check(sub, L)->bool, canary{sub: set}, precheck(L)->dict, actor."""

    def __init__(self, **cfg):
        self.__dict__.update(cfg)

    def in_canary(self, sub, op):
        return op["definitional"] or any(part in self.canary[sub] for part in op["target"].split("|")[:2])

    def journal(self, otype, obj_id, chg, sub, op, evidence_name):
        if otype not in JOURNAL_TYPES:
            return None
        text = (f"[{chg}] Stage {self.name} {sub} {op['kind']}: {op['reason']}. Fields: {', '.join(sorted(op['payload']))}. "
                f"Actor: {self.actor} (shared API identity). Evidence: 07-testing/raw/stage18c/{evidence_name}")
        return write("POST", "extras/journal-entries/", {"assigned_object_type": otype, "assigned_object_id": obj_id,
                                                        "kind": "info", "comments": text})["id"]

    def latest(self, sub, mode):
        f = sorted(EVID.glob(f"{self.prefix}-{sub}-{mode}-*.json"))
        return json.loads(f[-1].read_text(encoding="utf-8")).get("result") if f else None

    def gate(self, sub, mode):
        if mode in ("canary", "apply"):
            prev = self.order[self.order.index(sub) - 1]
            need = "precheck" if prev == "P" else "verify"
            if self.latest(prev, need) not in ("PASS", "TYPE-CONTROLLED"):
                sys.exit(f"GATE: {prev} has no PASS {need} evidence")
        if mode == "apply" and self.latest(sub, "canary") != "PASS":
            sys.exit(f"GATE: {sub} has no PASS canary evidence")

    def finish(self, name, payload):
        common.refuse_existing(EVID / f"{name}.json", LOGS / f"{name}.txt")
        common.write_json(EVID / f"{name}.json", payload)
        out(f"Evidence: 07-testing/raw/stage18c/{name}.json")
        LOGS.mkdir(parents=True, exist_ok=True)
        (LOGS / f"{name}.txt").write_text("\n".join(LOGBUF) + "\n", encoding="utf-8")

    def main(self):
        ap = argparse.ArgumentParser()
        ap.add_argument("--substage", required=True, choices=self.order)
        ap.add_argument("--mode", required=True, choices=("precheck", "plan", "canary", "apply", "verify"))
        a = ap.parse_args()
        sub, mode = a.substage, a.mode
        if (sub == "P") != (mode == "precheck"):
            sys.exit("precheck mode only with --substage P")
        EVID.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        name = f"{self.prefix}-{sub}-{mode}-{stamp}"
        out("=" * 100)
        out(f"Stage {self.name} | substage={sub} | mode={mode} | {stamp} | change reference {self.change_references.get(sub, '-')}")
        out("=" * 100)
        L = load()
        inv_before = invariants(L)
        out("Invariants before:", json.dumps({k: v for k, v in inv_before.items() if not k.endswith("_counts")}))

        if mode == "precheck":
            R = self.precheck(L)
            for k, v in R["checks"].items():
                out(f"  {'PASS' if v else 'FAIL'}  {k}")
            out("Facts:", json.dumps(R["facts"], indent=1, default=str))
            result = "PASS" if (R["pass"] and t_ok(inv_before)) else "FAIL"
            out(f"T01-T10 invariants hold: {t_ok(inv_before)}")
            out(f"RESULT: {result}")
            self.finish(name, {"stage": self.name, "substage": sub, "mode": mode, "timestamp_utc": stamp, "result": result,
                               "precheck": R, "invariants": inv_before})
            sys.exit(0 if result == "PASS" else 1)

        if not t_ok(inv_before):
            sys.exit("PRECHECK FAILED: T01-T10 invariants do not hold")
        self.gate(sub, mode)
        chg = self.change_references[sub]
        plan = self.plans[sub](L)
        first = {"operations": plan.ops, "blocked": plan.blocked}
        executed, deferred, suppressed = [], [], []
        if mode in ("canary", "apply"):
            if plan.blocked:
                for b in plan.blocked:
                    out(f"  BLOCKED {b['target']} {b['field']}: {b['why']} (current={b['current']}, desired={b['desired']})")
                sys.exit("STOP: blocked operations present - nothing written")
            attempts, stop = {}, False
            for _ in range(8):   # passes only resolve "(new) " placeholders; a target/action is attempted at most once
                todo = [op for op in plan.ops if mode == "apply" or self.in_canary(sub, op)]
                fresh = []
                for op in todo:
                    key = (op["kind"], op["endpoint"], op["target"])
                    if attempts.get(key, 0) >= MAX_ATTEMPTS_PER_TARGET_ACTION:
                        if key not in {tuple(x["key"]) for x in suppressed}:
                            suppressed.append({"key": list(key), "why": "re-planned after its single attempt - automatic retry suppressed"})
                    else:
                        fresh.append(op)
                ready = [op for op in fresh if not unresolved(op["payload"])]
                if not ready:
                    deferred = [op for op in fresh if unresolved(op["payload"])]
                    break
                for op in ready:
                    key = (op["kind"], op["endpoint"], op["target"])
                    attempts[key] = attempts.get(key, 0) + 1
                    rec = execute_op(op)
                    otype = OBJ_TYPE.get(op["endpoint"].rstrip("/"))
                    rec["object_type"] = otype
                    # journal only a converged change: a non-convergent or failed write must not be recorded as a change
                    rec["journal_entry"] = (self.journal(otype, rec["object_id"], chg, sub, op, f"{name}.json")
                                            if rec["outcome"] == HTTP_SUCCESS_AND_CONVERGED else None)
                    executed.append(rec)
                    out(f"  {op['kind'].upper():<6} {op['target']:<52} {rec['outcome']:<30} {json.dumps(op['payload'], default=str)[:80]}")
                    if rec["outcome"] != HTTP_SUCCESS_AND_CONVERGED and rec["outcome"] != ALREADY_DESIRED_STATE:
                        out(f"         -> {rec.get('status', rec['outcome'])}: HTTP {rec.get('http_status')} "
                            f"{json.dumps(rec.get('non_converged_fields') or rec.get('http_response'), default=str)[:300]}")
                    if rec["outcome"] == HTTP_FAILURE:
                        stop = True
                        break
                if stop:
                    break
                L = load()
                plan = self.plans[sub](L)
                if plan.blocked:
                    break
        elif mode == "plan":
            for op in plan.ops:
                tag = "CANARY" if self.in_canary(sub, op) else "      "
                out(f"  {tag} {op['kind'].upper():<6} {op['target']:<52} {json.dumps(op['payload'], default=str)[:110]}")

        L = load()
        checks = self.validate(sub, L) if mode != "plan" else {}
        if mode == "canary":
            checks["canary_target_valid"] = self.canary_check(sub, L)
        inv_after = invariants(L)
        ok = inv_ok(inv_before, inv_after)
        remaining = self.plans[sub](L)
        outcomes = {}
        for e in executed:
            outcomes[e["outcome"]] = outcomes.get(e["outcome"], 0) + 1
        outcomes[BLOCKED_BY_POLICY] = len(remaining.blocked)
        failed_writes = [e for e in executed if e["outcome"] in (HTTP_FAILURE, HTTP_SUCCESS_BUT_NOT_CONVERGED)]
        writes = [e for e in executed if e["outcome"] != ALREADY_DESIRED_STATE]
        left = [op for op in remaining.ops if mode in ("apply", "verify", "plan") or self.in_canary(sub, op)]
        if mode == "verify":
            result = "PASS" if (not remaining.ops and not remaining.blocked and all(ok.values()) and checks.get("pass")) else "FAIL"
        elif mode in ("canary", "apply"):
            result = "PASS" if (all(ok.values()) and not left and not remaining.blocked and not failed_writes
                                and (checks.get("pass") if mode == "apply" else checks.get("canary_target_valid"))) else "FAIL"
        else:
            result = "PLANNED" if not plan.blocked else "PLANNED-WITH-BLOCKS"
        if result == "PASS" and checks.get("result_label"):
            result = checks["result_label"]          # e.g. TYPE-CONTROLLED: valid classification, nothing written
        for c in remaining.constraints:
            out(f"  CONSTRAINT {c['target']} {c['field']}: {c['classification']} - {c['why']}")
        for b in plan.blocked:
            out(f"  BLOCKED {b['target']} {b['field']}: {b['why']} (current={b['current']}, desired={b['desired']})")
        out(f"Operations planned={len(first['operations'])} executed={len(writes)} remaining={len(left)} "
            f"blocked={len(remaining.blocked)} deferred={len(deferred)} non_converged={len(failed_writes)} "
            f"retry_suppressed={len(suppressed) if mode in ('canary', 'apply') else 0}")
        out("Outcomes         :", json.dumps(outcomes))
        out("Invariants after :", json.dumps({k: v for k, v in inv_after.items() if not k.endswith("_counts")}))
        out("Invariant checks :", json.dumps(ok))
        out("Validation       :", json.dumps({k: v for k, v in checks.items() if k != "detail"}, default=str)[:3000])
        out(f"RESULT: {result}")
        self.finish(name, {
            "stage": self.name, "substage": sub, "mode": mode, "change_reference": chg, "timestamp_utc": stamp, "result": result,
            "plan": first, "executed": executed, "remaining_operations": left, "blocked": remaining.blocked,
            "outcomes": outcomes, "constraints": remaining.constraints,
            "retry_suppressed": suppressed if mode in ("canary", "apply") else [],
            "max_attempts_per_target_action": MAX_ATTEMPTS_PER_TARGET_ACTION,
            "invariants_before": inv_before, "invariants_after": inv_after, "invariant_checks": ok,
            "validation": checks, "canary_targets": sorted(self.canary[sub]),
        })
        if result == "FAIL":
            sys.exit(1)
        if failed_writes:
            sys.exit(1)
