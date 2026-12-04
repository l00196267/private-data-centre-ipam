"""
Stage 18C-5 - BRK-B01 native cooling model (NetBox 4.7.1 cooling-sources / cooling-feeds / rack + device fields).

Trace the model answers:  rack -> cooling feed (A, B) -> cooling source (CRAH-A, CRAH-B) ; rack cooling capability ;
                          device in rack -> cooling method.

Usage:
  python 59-stage18c5-cooling.py --substage P  --mode precheck
  python 59-stage18c5-cooling.py --substage K1 --mode plan|canary|apply|verify     (K1..K5)

  K1 change_ticket extension to cooling sources/feeds
  K2 cooling sources CRAH-A / CRAH-B (Data Hall B)
  K3 one cooling feed per in-scope rack per source
  K4 rack cooling_capability: TYPE-CONTROLLED / NOT APPLIED (see below) - recorded as a model constraint, nothing written
  K5 device cooling_method = air on the 20 operational devices (fill-empty)

No measured or capacity value is written. Canary: rack DUB-B01-R03 (K3); simulated console server dub-b01-r01-cs-a (K5).

K4 schema constraint (found by the failed canary 18c5-K4-canary-20261204T230009Z, confirmed in NetBox 4.7.1 source
dcim/models/racks.py): Rack.RACKTYPE_FIELDS includes cooling_capability and cooling_capacity ("Fields which cannot be set
locally if a RackType is assigned"); Rack.save() -> copy_racktype_attrs() overwrites them from the RackType. All 200 racks
share the RackType "Standard 42U 19-inch", so setting it there exceeds BRK-B01 scope. rack.cooling_capability stays null.
K5: Device.save() inherits cooling_method from the DeviceType only when the device is created (is_new); on existing
devices it is an independent, writable instance field (OPTIONS read_only=False), so K5 is applied at device level only.
"""

import sys
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
import stage18c_engine as E  # noqa: E402

SPEC = yaml.safe_load((E.PROJECT / "05-automation/config/stage18c5-cooling.yaml").read_text(encoding="utf-8"))
SIDES = ("a", "b")
SRC = SPEC["sources"]
CANARY_RACK = "DUB-B01-R03"
CANARY_DEVICE_K5 = "dub-b01-r01-cs-a"     # simulated infrastructure, not a protected Cisco/Dell fabric device
RACKTYPE_CONTROLLED = ("cooling_capability", "cooling_capacity")   # NetBox 4.7.1 Rack.RACKTYPE_FIELDS (subset)


def chg(sub):
    return SPEC["change_references"][sub]


def owner_id(L):
    return L["id"]["owner"][SPEC["owner"]]


def scope_racks(L):
    return sorted({d["rack"]["name"] for d in E.operational_devices(L) if d["status"]["value"] == "active"})


def feed_name(rack, s):
    return SPEC["feed_name"].format(rack=rack, SIDE=s.upper())


def feed(L, rack, s):
    return next((f for f in L["cooling_feeds"] if f["name"] == feed_name(rack, s)), None)


def plan_K1(L):
    P = E.Plan("K1")
    E.cf_extension(P, L, SPEC["custom_field_extensions"])
    return P


def plan_K2(L):
    P = E.Plan("K2")
    site = next(s for s in L["sites"] if s["name"] == SPEC["site"])
    loc = next(x for x in L["locations"] if x["name"] == SPEC["location"])
    for s in SIDES:
        src = SRC[s]
        cur = next((c for c in L["cooling_sources"] if c["name"] == src["name"]), None)
        if cur is None:
            P.create("dcim/cooling-sources/", f"dcim.coolingsource:{src['name']}", {
                "name": src["name"], "site": site["id"], "location": loc["id"], "type": src["type"], "status": src["status"],
                "owner": owner_id(L), "custom_fields": {"change_ticket": chg("K2")},
                "description": f"SIMULATED air-handling unit, cooling path {s.upper()} for Data Hall B; no capacity is claimed",
            }, f"cooling source path {s.upper()}", True)
        else:
            E.fill(P, "dcim/cooling-sources/", cur, f"dcim.coolingsource:{src['name']}",
                   {"site": site["id"], "type": src["type"], "status": src["status"]}, "fill-empty cooling source")
    return P


def plan_K3(L):
    P = E.Plan("K3")
    for rk in scope_racks(L):
        for s in SIDES:
            f = feed(L, rk, s)
            want = {"rack": L["rack"][rk]["id"], "status": "active"}
            if f is None:
                P.create("dcim/cooling-feeds/", f"{rk}|cool-{s}", {
                    "name": feed_name(rk, s), "cooling_source": E.idref(L, "csource", SRC[s]["name"]), **want,
                    "owner": owner_id(L), "custom_fields": {"change_ticket": chg("K3")},
                    "description": f"SIMULATED air-cooling path {s.upper()} from {SRC[s]['name']} to {rk}; no capacity or flow is claimed",
                }, f"cooling feed path {s.upper()} for {rk}")
            else:
                if f["cooling_source"]["name"] != SRC[s]["name"]:
                    P.block(feed_name(rk, s), "cooling_source", f["cooling_source"]["name"], SRC[s]["name"], "feed on another source")
                E.fill(P, "dcim/cooling-feeds/", f, f"{rk}|cool-{s}", want, "fill-empty cooling feed")
    return P


def type_controlled(rack):
    return bool(rack.get("rack_type"))


def plan_K4(L):
    """Reclassified after the failed canary: rack.cooling_capability is controlled by the shared RackType -> no write."""
    P = E.Plan("K4")
    for rk in scope_racks(L):
        rack = L["rack"][rk]
        if type_controlled(rack):
            P.constraint(f"{rk}|rack", "cooling_capability",
                         f"controlled by shared RackType '{rack['rack_type']['display']}' (used by "
                         f"{sum(1 for r in L['racks'] if E.oid(r.get('rack_type')) == rack['rack_type']['id'])} racks); "
                         f"changing it exceeds BRK-B01 scope - left null")
        else:
            E.fill(P, "dcim/racks/", rack, f"{rk}|rack", {"cooling_capability": SPEC["rack_cooling_capability"]},
                   "rack cooling capability air-only (air-cooled switches only) - fill-empty")
    return P


def plan_K5(L):
    P = E.Plan("K5")
    for d in E.operational_devices(L):
        E.fill(P, "dcim/devices/", d, f"{d['rack']['name']}|{d['name']}", {"cooling_method": SPEC["device_cooling_method"]},
               "device cooling method air - fill-empty")
    return P


PLANS = {"K1": plan_K1, "K2": plan_K2, "K3": plan_K3, "K4": plan_K4, "K5": plan_K5}
CANARY = {"P": set(), "K1": set(), "K2": set(), "K3": {CANARY_RACK}, "K4": {CANARY_RACK}, "K5": {CANARY_DEVICE_K5}}


def cooling_report(L):
    rows, ok = [], True
    for rk in scope_racks(L):
        rack = L["rack"][rk]
        feeds = {s: feed(L, rk, s) for s in SIDES}
        devs = [d for d in E.operational_devices(L) if d["rack"]["name"] == rk]
        cap = E.val(rack.get("cooling_capability"))
        r = {"rack": rk, "airflow": E.val(rack.get("airflow")),
             "cooling_capability": cap if cap else ("TYPE-CONTROLLED / NOT SET" if type_controlled(rack) else None),
             "cooling_capacity_kw": rack.get("cooling_capacity"),
             "feeds": {s: (f and {"feed": f["name"], "source": f["cooling_source"]["name"], "status": E.val(f.get("status"))}) for s, f in feeds.items()},
             "devices": {d["name"]: E.val(d.get("cooling_method")) for d in devs}}
        # topology: both feeds on the right source and bound to the rack; enrichment: device cooling_method.
        # rack.cooling_capability is NOT required when type-controlled (reported separately, never counted as PASS).
        r["topology_ok"] = all(feeds[s] and feeds[s]["cooling_source"]["name"] == SRC[s]["name"] and E.oid(feeds[s].get("rack")) == rack["id"] for s in SIDES)
        r["rack_attribute_ok"] = cap == SPEC["rack_cooling_capability"] or (not cap and type_controlled(rack))
        r["ok"] = (r["rack_attribute_ok"]
                   and all(feeds[s] and feeds[s]["cooling_source"]["name"] == SRC[s]["name"] and E.oid(feeds[s].get("rack")) == rack["id"] for s in SIDES)
                   and all(v == SPEC["device_cooling_method"] for v in r["devices"].values()))
        ok = ok and r["ok"]
        rows.append(r)
    return {"pass": ok and len(rows) == 9, "rows": rows,
            "summary": {"racks_ok": f"{sum(r['ok'] for r in rows)}/{len(rows)}",
                        "sources": [c["name"] for c in L["cooling_sources"]], "feeds": len(L["cooling_feeds"]),
                        "devices_cooling_method_air": f"{sum(1 for d in E.operational_devices(L) if E.val(d.get('cooling_method')) == 'air')}/20",
                        "topology_racks_ok": f"{sum(r['topology_ok'] for r in rows)}/{len(rows)}",
                        "rack_cooling_capability": {"set": sum(1 for r in rows if r['cooling_capability'] == SPEC['rack_cooling_capability']),
                                                    "type_controlled_not_set": sum(1 for r in rows if r['cooling_capability'] == "TYPE-CONTROLLED / NOT SET")},
                        "intakes": len(L["cooling_intakes"]), "outflows": len(L["cooling_outflows"])}}


def validate(sub, L):
    c = {}
    racks = scope_racks(L)
    if sub == "K1":
        c["cf_extended"] = E.cf_extended(L, SPEC["custom_field_extensions"])
        c["pass"] = all(c["cf_extended"].values())
    elif sub == "K2":
        c["sources"] = {SRC[s]["name"]: any(x["name"] == SRC[s]["name"] and E.val(x["type"]) == SRC[s]["type"] for x in L["cooling_sources"]) for s in SIDES}
        c["pass"] = all(c["sources"].values())
    elif sub == "K3":
        f = {feed_name(rk, s): bool(feed(L, rk, s)) and feed(L, rk, s)["cooling_source"]["name"] == SRC[s]["name"]
             and E.oid(feed(L, rk, s).get("rack")) == L["rack"][rk]["id"] for rk in racks for s in SIDES}
        c["feeds_ok"] = f"{sum(f.values())}/{len(f)}"
        c["pass"] = all(f.values()) and len(f) == 2 * len(racks)
    elif sub == "K4":
        c["racks_air_only"] = f"{sum(1 for rk in racks if E.val(L['rack'][rk].get('cooling_capability')) == 'air-only')}/{len(racks)}"
        tc = [rk for rk in racks if type_controlled(L["rack"][rk])]
        c["racks_type_controlled"] = f"{len(tc)}/{len(racks)}"
        c["racks_cooling_capability_null"] = f"{sum(1 for rk in racks if E.empty(E.val(L['rack'][rk].get('cooling_capability'))))}/{len(racks)}"
        rt_ids = {L["rack"][rk]["rack_type"]["id"] for rk in tc}
        c["shared_rack_types"] = {str(i): {"racks_using": sum(1 for r in L["racks"] if E.oid(r.get("rack_type")) == i)} for i in rt_ids}
        c["classification"] = "K4 = NOT APPLIED / TYPE-CONTROLLED (model/schema constraint, not a cooling-topology failure)"
        c["evidence_of_constraint"] = ["07-testing/raw/stage18c/18c5-K4-canary-20261204T230009Z.json (HTTP 200, no convergence)",
                                       "NetBox 4.7.1 dcim/models/racks.py Rack.RACKTYPE_FIELDS + copy_racktype_attrs()"]
        all_tc = len(tc) == len(racks)
        c["pass"] = c["racks_air_only"] == f"{len(racks)}/{len(racks)}" or (all_tc and c["racks_cooling_capability_null"] == f"{len(racks)}/{len(racks)}")
        if all_tc and c["pass"]:
            c["result_label"] = "TYPE-CONTROLLED"
    elif sub == "K5":
        rep = cooling_report(L)
        c["summary"], c["detail"] = rep["summary"], rep["rows"]
        c["pass"] = rep["pass"]
    return c


def canary_check(sub, L):
    if sub in ("K1", "K2"):
        return validate(sub, L)["pass"]
    rk = CANARY_RACK
    if sub == "K3":
        return all(feed(L, rk, s) for s in SIDES)
    if sub == "K4":
        return E.val(L["rack"][rk].get("cooling_capability")) == "air-only"
    if sub == "K5":
        return all(E.val(d.get("cooling_method")) == "air" for d in E.operational_devices(L) if d["name"] == CANARY_DEVICE_K5)
    return False


def precheck(L):
    R = {"checks": {}, "facts": {}}
    ck, fx = R["checks"], R["facts"]
    racks = scope_racks(L)
    fx["scope_racks_derived"] = racks
    ck["scope_racks_R01_R09"] = racks == [f"DUB-B01-R0{i}" for i in range(1, 10)]
    so, fo, ro, do = (E.options(p) for p in ("dcim/cooling-sources/", "dcim/cooling-feeds/", "dcim/racks/", "dcim/devices/"))
    ch = lambda o, f: [x["value"] for x in o.get(f, {}).get("choices", [])]  # noqa: E731
    fx["cooling_source_required"] = sorted(k for k, v in so.items() if v.get("required"))
    fx["cooling_feed_required"] = sorted(k for k, v in fo.items() if v.get("required"))
    ck["schema_no_numeric_value_required"] = set(fx["cooling_source_required"]) <= {"site", "name", "type"} and \
        set(fx["cooling_feed_required"]) <= {"cooling_source", "name"}
    ck["schema_choices_support_design"] = "crah" in ch(so, "type") and "air-only" in ch(ro, "cooling_capability") and \
        "air" in ch(do, "cooling_method") and "rack" in fo
    ck["no_existing_cooling_objects"] = not (L["cooling_sources"] or L["cooling_feeds"] or L["cooling_intakes"] or L["cooling_outflows"])
    ck["rack_cooling_fields_empty"] = all(E.empty(E.val(L["rack"][rk].get("cooling_capability"))) and L["rack"][rk].get("cooling_capacity") is None for rk in racks)
    ck["device_cooling_method_empty"] = all(E.empty(E.val(d.get("cooling_method"))) for d in E.operational_devices(L))
    fx["rack_airflow"] = {rk: E.val(L["rack"][rk].get("airflow")) for rk in racks}
    ck["owner_and_location_exist"] = SPEC["owner"] in L["id"]["owner"] and any(x["name"] == SPEC["location"] for x in L["locations"])
    fx["historical_18A_conclusion"] = "Stage 18A gap analysis: 'No native NetBox cooling object' -> cooling modelled as custom fields (assumption)."
    fx["live_schema_correction"] = "Stage 18C-1 (2026-12-04): NetBox 4.7.1 exposes dcim/cooling-sources, cooling-feeds, cooling-intakes, cooling-outflows, rack cooling_capability/cooling_capacity and device cooling_method."
    R["pass"] = all(ck.values())
    return R


STAGE = E.Stage(name="18C-5", prefix="18c5", order=SPEC["order"], change_references=SPEC["change_references"],
                plans=PLANS, validate=validate, canary_check=canary_check, canary=CANARY, precheck=precheck,
                actor="05-automation/59-stage18c5-cooling.py")

if __name__ == "__main__":
    STAGE.main()
