"""
Stage 18C-4 - Complete physical trace validation of the BRK-B01 operational infrastructure (READ-ONLY).

Every NetBox call goes through a guard that refuses anything but GET / HEAD / OPTIONS; the change-log
count is captured before and after and must be identical.

Per device (spines, ToRs, OOB switches, console servers):
  rack/U valid | OOB path (native trace mgmt0 -> OOB switch of the same side) | management IP (one OOB IP on
  mgmt0, primary_ip4 = that IP, not a /32) | console path (native trace console port -> console server of the
  same side) | PSU1 -> PDU A -> Feed A (domain a, panel A) | PSU2 -> PDU B -> Feed B (domain b, panel B)
Global: no cable termination conflicts, no duplicate cable labels, no duplicate IPs.

A check that does not apply to a device type is reported as N/A with the reason - never as PASS.
Also reports the 18 PDUs (inlet -> feed) and the per-rack cooling trace when the 18C-5 model exists.

Outputs:
  07-testing/raw/stage18c/18c4-physical-validation-<stamp>.json   (immutable)
  08-evidence/logs/stage18c/18c4-physical-validation-<stamp>.txt   (immutable)
  07-testing/processed/stage18c-physical-connectivity.json        (derived, latest run)
"""

import ipaddress
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import stage18c_engine as E  # noqa: E402

_request = E.nb.session.request


def _guarded(method, url, *a, **k):
    if method.upper() not in ("GET", "HEAD", "OPTIONS"):
        raise RuntimeError(f"READ-ONLY GUARD: refused {method} {url}")
    return _request(method, url, *a, **k)


E.nb.session.request = _guarded
PROCESSED = E.PROJECT / "07-testing/processed/stage18c-physical-connectivity.json"
SIDE_OF = {"a": "a", "b": "b"}
NA = "N/A"


def side_of(d):
    return E.cfv(d, "failure_domain")


def trace_far(kind, obj):
    if not obj or not obj.get("cable"):
        return None
    tr = E.trace(kind, obj["id"])
    if not tr:
        return None
    far = E._end(tr[-1][2])
    return ((far.get("device") or {}).get("name"), far.get("name"))


def occupied(L, d):
    uh = {t["id"]: float(t["u_height"]) for t in L["dtypes"]}
    h = uh[d["device_type"]["id"]]
    return set(range(int(float(d["position"])), int(float(d["position"]) + h))) if d.get("position") and h else set()


def validate(L):
    ops = E.operational_devices(L)
    infra = {d["name"]: d for d in ops}
    oob_sw = {side_of(d): d["name"] for d in ops if d["role"]["slug"] == "management-switch"}
    cs = {side_of(d): d["name"] for d in ops if d["role"]["slug"] == "console-server"}
    lo = {}
    for ip in L["ips"]:
        ao = ip.get("assigned_object") or {}
        if ao.get("name") == "Loopback0":
            lo[(ao.get("device") or {}).get("name")] = ip["address"]
    g = E.global_integrity(L)
    rows = []
    for d in ops:
        name, role, s = d["name"], d["role"]["slug"], side_of(d)
        rack = L["rack"][d["rack"]["name"]]
        net = role in E.NETWORK_ROLES
        mg = E.comp(L, "interfaces", name).get("mgmt0") or {}
        oob_ips = [ip for ip in L["ips_by_iface"].get(mg.get("id"), []) if E.in_oob(ip)]
        cps = list(E.comp(L, "console_ports", name).values())
        cp = cps[0] if len(cps) == 1 else None
        mgmt_far = trace_far("interfaces", mg)
        con_far = trace_far("console-ports", cp)
        p1 = E.power_path(L, E.comp(L, "power_ports", name).get("PSU1") or {})
        p2 = E.power_path(L, E.comp(L, "power_ports", name).get("PSU2") or {})
        prim = d.get("primary_ip4") or {}
        # overlap with any other device in the rack
        mine = occupied(L, d)
        overlap = [x["name"] for x in L["devices"] if x["id"] != d["id"] and E.oid(x.get("rack")) == rack["id"] and occupied(L, x) & mine]
        r = {
            "DEVICE": name, "ROLE": d["role"]["name"], "RACK/U": f"{rack['name']}/U{int(float(d['position']))}",
            "FABRIC": E.cfv(d, "fabric_domain"), "SIDE": s,
            "ASN": (d["custom_fields"].get("bgp_asn") or {}).get("asn") if net else NA,
            "LOOPBACK": lo.get(name) if net else NA,
            "MGMT0": mg.get("name"), "OOB IP": oob_ips[0]["address"] if len(oob_ips) == 1 else [i["address"] for i in oob_ips],
            "MGMT SWITCH": f"{mgmt_far[0]}:{mgmt_far[1]}" if mgmt_far else (NA + " (is the OOB switch; upstream not modelled - FUTURE)" if role == "management-switch" else None),
            "OOB CABLE": (mg.get("cable") or {}).get("label") or (NA if role == "management-switch" else None),
            "CONSOLE PORT": cp["name"] if cp else (NA + " (device type has no console port)" if not cps else None),
            "CONSOLE CABLE": ((cp or {}).get("cable") or {}).get("label") or (NA if not cps else None),
            "CONSOLE SERVER": f"{con_far[0]}:{con_far[1]}" if con_far else (NA if not cps else None),
            "PSU1": (p1 or {}).get("outlet") and f"{p1['outlet'][0]}:{p1['outlet'][1]}", "PDU A": (p1 or {}).get("pdu"),
            "FEED A": (p1 or {}).get("feed") and f"{p1['feed']} ({p1['panel']}, domain {p1['feed_failure_domain']})",
            "PSU2": (p2 or {}).get("outlet") and f"{p2['outlet'][0]}:{p2['outlet'][1]}", "PDU B": (p2 or {}).get("pdu"),
            "FEED B": (p2 or {}).get("feed") and f"{p2['feed']} ({p2['panel']}, domain {p2['feed_failure_domain']})",
            "OWNER": (d.get("owner") or {}).get("name"), "LIFECYCLE": E.cfv(d, "lifecycle_state"),
            "COMMISSIONING STATE": E.cfv(d, "commissioning_state"), "STATUS": d["status"]["value"],
            "POWER CLASS": E.cfv(d, "power_redundancy_class"), "COOLING METHOD": E.val(d.get("cooling_method")),
        }
        chk = {}
        chk["rack_u_valid"] = bool(d.get("rack") and d.get("position")) and not overlap and max(mine) <= rack["u_height"] \
            and E.cfv(d, "brick_id") == E.BRICK
        if role == "management-switch":
            chk["oob_path_valid"] = NA
        else:
            chk["oob_path_valid"] = bool(mgmt_far) and mgmt_far[0] == oob_sw.get(s) and s in ("a", "b")
        chk["mgmt_ip_valid"] = len(oob_ips) == 1 and E.oid(d.get("primary_ip4")) == oob_ips[0]["id"] \
            and ipaddress.ip_interface(oob_ips[0]["address"]).network.prefixlen < 32 and not (prim.get("address") or "").endswith("/32")
        if not cps:
            chk["console_path_valid"] = NA
        else:
            chk["console_path_valid"] = bool(cp) and bool(con_far) and con_far[0] == cs.get(s)
        rk = rack["name"]
        chk["psu1_reaches_a"] = bool(p1) and p1["feed_failure_domain"] == "a" and p1["pdu"] == f"{rk.lower()}-pdu-a" \
            and p1["panel"] == "DUB-DHB-PP-A"
        chk["psu2_reaches_b"] = bool(p2) and p2["feed_failure_domain"] == "b" and p2["pdu"] == f"{rk.lower()}-pdu-b" \
            and p2["panel"] == "DUB-DHB-PP-B"
        # cooling topology (18C-5): the device's rack is served by feed A from CRAH-A and feed B from CRAH-B.
        # Enrichment attributes (device cooling_method, rack cooling_capability) are reported, not required:
        # rack.cooling_capability is controlled by the shared RackType in NetBox 4.7.1 (TYPE-CONTROLLED / NOT SET).
        rfeeds = {f["cooling_source"]["name"] for f in L["cooling_feeds"] if E.oid(f.get("rack")) == rack["id"]}
        r["COOLING FEEDS"] = sorted(f["name"] for f in L["cooling_feeds"] if E.oid(f.get("rack")) == rack["id"])
        cap = E.val(rack.get("cooling_capability"))
        r["RACK COOLING CAPABILITY"] = cap or ("TYPE-CONTROLLED / NOT SET" if rack.get("rack_type") else None)
        chk["cooling_feed_association"] = {"DUB-DHB-CRAH-A", "DUB-DHB-CRAH-B"} <= rfeeds
        chk["no_cable_termination_conflicts"] = not g["cable_termination_conflicts"]
        chk["no_duplicate_cable_labels"] = not g["duplicate_cable_labels"]
        chk["no_duplicate_ips"] = not g["duplicate_ips_global"]
        r["checks"] = chk
        r["overlap"] = overlap
        r["RESULT"] = "PASS" if all(v is True or v == NA for v in chk.values()) else "FAIL"
        rows.append(r)
    # PDUs
    pdus = []
    for d in L["devices"]:
        if d["role"]["slug"] != "pdu" or E.cfv(d, "brick_id") != E.BRICK:
            continue
        inlet = E.comp(L, "power_ports", d["name"]).get("Inlet") or {}
        outs = E.comp(L, "power_outlets", d["name"])
        peers = E.link_peers(inlet)
        pdus.append({"pdu": d["name"], "rack": d["rack"]["name"], "failure_domain": side_of(d), "owner": (d.get("owner") or {}).get("name"),
                     "inlet_feed": peers[0][1] if peers else None, "outlets_used": sum(1 for o in outs.values() if o.get("cable")),
                     "outlets_total": len(outs), "commissioning": E.cfv(d, "commissioning_state"),
                     "ok": bool(peers) and peers[0][1].endswith(f"FEED-{(side_of(d) or '').upper()}") and (d.get("owner") or {}).get("name") == "DCO Operations"})
    # cooling (18C-5) - reported, not required for the 18C-4 verdict
    cooling = []
    for rk in sorted({d["rack"]["name"] for d in ops}):
        rack = L["rack"][rk]
        feeds = [f for f in L["cooling_feeds"] if E.oid(f.get("rack")) == rack["id"]]
        cap = E.val(rack.get("cooling_capability"))
        cooling.append({"rack": rk, "airflow": E.val(rack.get("airflow")),
                        "cooling_capability": cap or ("TYPE-CONTROLLED / NOT SET" if rack.get("rack_type") else None),
                        "feeds": sorted(f"{f['name']} <- {f['cooling_source']['name']}" for f in feeds),
                        "device_cooling_methods": {d["name"]: E.val(d.get("cooling_method")) for d in ops if d["rack"]["name"] == rk}})
    cnt = lambda k: f"{sum(1 for r in rows if r['checks'][k] is True)}/{sum(1 for r in rows if r['checks'][k] != NA)}"  # noqa: E731
    summary = {
        "devices": len(rows), "devices_pass": f"{sum(1 for r in rows if r['RESULT'] == 'PASS')}/{len(rows)}",
        "rack_u_valid": cnt("rack_u_valid"), "oob_path_valid": cnt("oob_path_valid"), "mgmt_ip_valid": cnt("mgmt_ip_valid"),
        "console_path_valid": cnt("console_path_valid"), "psu1_reaches_a": cnt("psu1_reaches_a"), "psu2_reaches_b": cnt("psu2_reaches_b"),
        "not_applicable": {r["DEVICE"]: [k for k, v in r["checks"].items() if v == NA] for r in rows if NA in r["checks"].values()},
        "pdus_ok": f"{sum(p['ok'] for p in pdus)}/{len(pdus)}",
        "cooling_feed_association": cnt("cooling_feed_association"),
        "cooling_enrichment_reported_not_required": {
            "device_cooling_method_air": f"{sum(1 for r in rows if r['COOLING METHOD'] == 'air')}/{len(rows)}",
            "rack_cooling_capability": {"set": sum(1 for c in cooling if c["cooling_capability"] not in (None, "TYPE-CONTROLLED / NOT SET")),
                                        "type_controlled_not_set": sum(1 for c in cooling if c["cooling_capability"] == "TYPE-CONTROLLED / NOT SET")}},
        **g,
    }
    ok = len(rows) == 20 and all(r["RESULT"] == "PASS" for r in rows) and all(p["ok"] for p in pdus) and len(pdus) == 18
    return {"pass": ok, "summary": summary, "rows": rows, "pdus": pdus, "cooling": cooling}


def main():
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    name = f"18c4-physical-validation-{stamp}"
    ch_before = E.count("core/object-changes/")
    L = E.load()
    rep = validate(L)
    inv = E.invariants(L)
    ch_after = E.count("core/object-changes/")
    cols = ["DEVICE", "ROLE", "RACK/U", "FABRIC", "ASN", "LOOPBACK", "MGMT0", "OOB IP", "MGMT SWITCH", "OOB CABLE",
            "CONSOLE PORT", "CONSOLE CABLE", "CONSOLE SERVER", "PSU1", "PDU A", "FEED A", "PSU2", "PDU B", "FEED B",
            "OWNER", "LIFECYCLE", "COMMISSIONING STATE", "STATUS", "POWER CLASS", "COOLING FEEDS", "COOLING METHOD",
            "RACK COOLING CAPABILITY", "RESULT"]
    E.out("=" * 100)
    E.out(f"Stage 18C-4 physical trace validation | {stamp} | READ-ONLY")
    E.out("=" * 100)
    for r in rep["rows"]:
        E.out(" | ".join(f"{c}={r[c]}" for c in cols))
        E.out("    checks: " + json.dumps(r["checks"]))
    E.out("PDUs:")
    for p in rep["pdus"]:
        E.out("  " + json.dumps(p))
    E.out("Cooling:")
    for c in rep["cooling"]:
        E.out("  " + json.dumps(c))
    E.out("Summary:", json.dumps(rep["summary"]))
    read_only = ch_before == ch_after
    E.out(f"Change log before/after: {ch_before} / {ch_after} (read-only proof: {read_only})")
    E.out("Invariants:", json.dumps({k: v for k, v in inv.items() if not k.endswith("_counts")}))
    result = "PASS" if rep["pass"] and read_only and E.t_ok(inv) else "FAIL"
    E.out(f"RESULT: {result}")
    payload = {"stage": "18C-4", "timestamp_utc": stamp, "result": result, "read_only": read_only,
               "changelog_before": ch_before, "changelog_after": ch_after, "columns": cols, **rep, "invariants": inv}
    E.Stage(prefix="18c4").finish(name, payload)
    E.common.write_json(PROCESSED, {**payload, "evidence": f"07-testing/raw/stage18c/{name}.json"})
    E.out(f"Wrote {PROCESSED.relative_to(E.PROJECT).as_posix()}")
    sys.exit(0 if result == "PASS" else 1)


if __name__ == "__main__":
    main()
