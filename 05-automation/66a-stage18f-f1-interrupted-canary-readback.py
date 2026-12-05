"""
Stage 18F - READ-ONLY recovery read-back of the interrupted F1 canary (18f-F1-canary-20261205T202734Z).

What happened: every F1 write of that run returned HTTP_SUCCESS_AND_CONVERGED (read-back postcondition per object), but the
post-write invariant collection aborted with HTTP 500 on GET core/object-changes/?limit=1 (observed NetBox 4.7.1 API
serialization limitation: "Could not determine serializer for dcim.PortTemplateMapping"). The process stopped before
Stage.finish(), so NO raw evidence JSON / log was written for that run; the NetBox change log and the 9 journal entries that
reference the never-written file are the primary records. This script does not recreate or alter anything:

  * HTTP guard: only GET is allowed (any other method raises);
  * intended F1 objects (from config) vs live objects (native endpoints): present / converged / missing / duplicated / unexpected;
  * port-template mappings verified through the front-port-template `rear_ports` field (native representation);
  * bounded change-log inspection of the canary window (change-log adapter: counts include every record; the internal
    port-mapping types are excluded from DETAILED serialization only);
  * full 18D-r2 invariants vs the last evidence before the canary (18f-F1-plan-20261205T202349Z);
  * outcome A (canary fully converged -> CANARY RECOVERED), B (partial -> minimal plan) or C (structural conflict -> STOP).

Usage: python 66a-stage18f-f1-interrupted-canary-readback.py
"""

import importlib.util
import json
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
_spec = importlib.util.spec_from_file_location("s66", HERE / "66-stage18f-physical-media-dci.py")
S66 = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(S66)
FP, D, E, SPEC = S66.FP, S66.D, S66.E, S66.SPEC
import ipam_experiment_common as common  # noqa: E402

INTERRUPTED = "18f-F1-canary-20261205T202734Z"
WINDOW_START = "2026-12-05T20:27:34Z"
PRE_EVIDENCE = "18f-F1-plan-20261205T202349Z.json"
_real_req = E.req


def get_only(method, path, payload=None, params=None):
    if method != "GET":
        raise RuntimeError(f"read-only recovery: {method} refused")
    return _real_req(method, path, payload, params)


E.req = get_only


def main():
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    name = f"18f-recovery-F1-canary-20261205T202734Z-readback-{stamp}"   # prefix kept out of the gate globs
    out = E.out
    out("=" * 100)
    out(f"Stage 18F | READ-ONLY recovery read-back of interrupted {INTERRUPTED} | {stamp}")
    out("=" * 100)
    L = E.load()
    intended, present, converged, missing = {}, {}, {}, []

    def want(key, obj, fields):
        intended[key] = fields
        present[key] = obj is not None
        converged[key] = obj is not None and all(E.matches(v, obj.get(k)) for k, v in fields.items())
        if obj is None:
            missing.append(key)

    t = SPEC["tag_def"]
    want(f"tag:{SPEC['tag']}", next((x for x in L["tags"] if x["slug"] == SPEC["tag"]), None),
         {"name": t["name"], "color": t["color"], "description": t["description"]})
    for slug, r in SPEC["device_roles"].items():
        want(f"role:{slug}", next((x for x in L["roles"] if x["slug"] == slug), None), {"name": r["name"], "color": r["color"], "description": r["description"]})
    ir = SPEC["inventory_role"]
    want(f"inventory_role:{ir['slug']}", next((x for x in L["inventory_roles"] if x["slug"] == ir["slug"]), None), {"name": ir["name"], "color": ir["color"]})
    pv, ct, rs = SPEC["provider"], SPEC["circuit_type"], SPEC["remote_site"]
    want(f"provider:{pv['slug']}", next((x for x in L["providers"] if x["slug"] == pv["slug"]), None), {"name": pv["name"], "description": pv["description"]})
    want(f"circuit_type:{ct['slug']}", next((x for x in L["circuit_types"] if x["slug"] == ct["slug"]), None), {"name": ct["name"]})
    want(f"site:{rs['slug']}", next((x for x in L["sites"] if x["slug"] == rs["slug"]), None), {"name": rs["name"], "status": "active"})
    mappings = {}
    for slug, dt_spec in SPEC["device_types"].items():
        dt = next((x for x in L["dtypes"] if x["slug"] == slug), None)
        want(f"device_type:{slug}", dt, {"model": dt_spec["model"], "u_height": dt_spec["u_height"], "manufacturer": L["id"]["manufacturer"]["simulated-infrastructure"]})
        did = (dt or {}).get("id")
        for i in dt_spec.get("interfaces", []):
            want(f"interface_template:{slug}:{i['name']}", next((x for x in L["if_tpl"] if E.oid(x.get("device_type")) == did and x["name"] == i["name"]), None),
                 {"type": i["type"]})
        rps = {}
        for r in dt_spec.get("rear_ports", []):
            o = next((x for x in L["rp_tpl"] if E.oid(x.get("device_type")) == did and x["name"] == r["name"]), None)
            rps[r["name"]] = o
            want(f"rear_port_template:{slug}:{r['name']}", o, {"type": r["type"], "positions": r["positions"]})
        for f in S66.front_port_specs(dt_spec):
            o = next((x for x in L["fp_tpl"] if E.oid(x.get("device_type")) == did and x["name"] == f["name"]), None)
            want(f"front_port_template:{slug}:{f['name']}", o, {"type": f["type"]})
            m = (o or {}).get("rear_ports") or []
            ok = len(m) == 1 and E.oid(m[0]["rear_port"]) == (rps.get(f["rear_port"]) or {}).get("id") and m[0]["rear_port_position"] == f["position"]
            mappings[f"{slug}:{f['name']}->{f['rear_port']}#{f['position']}"] = ok
    # duplicates / unexpected (same names in the 18F namespace)
    dup = {
        "device_types": [k for k, v in Counter(x["slug"] for x in L["dtypes"]).items() if v > 1],
        "roles": [k for k, v in Counter(x["slug"] for x in L["roles"]).items() if v > 1],
        "front_port_templates": [k for k, v in Counter((E.oid(x["device_type"]), x["name"]) for x in L["fp_tpl"]).items() if v > 1],
        "rear_port_templates": [k for k, v in Counter((E.oid(x["device_type"]), x["name"]) for x in L["rp_tpl"]).items() if v > 1],
    }
    sim_dt_ids = {x["id"] for x in L["dtypes"] if x["slug"] in SPEC["device_types"]}
    unexpected = {
        "templates_on_18f_types_not_in_spec": [f"{x['device_type']['model']}:{x['name']}" for k in ("if_tpl", "rp_tpl", "fp_tpl", "pp_tpl", "cp_tpl", "csp_tpl", "po_tpl")
                                               for x in L[k] if E.oid(x.get("device_type")) in sim_dt_ids
                                               and not any(key.endswith(f":{x['name']}") and key.split(":")[1] == x["device_type"].get("slug", key.split(":")[1])
                                                           for key in intended)],
        "devices_18f_already_present": [d["name"] for d in L["devices"] if FP.is_18f(d)],
        "front_rear_ports_on_devices": len(L["front_ports"]) + len(L["rear_ports"]),
        "circuits": [c["cid"] for c in L["circuits"]],
    }
    recs, scope = E.bounded_object_changes(time_after=WINDOW_START)
    by = Counter((r["changed_object_type"], r["action"]["value"]) for r in recs)
    journals = [r for r in recs if r["changed_object_type"] == "extras.journalentry"]
    ref_missing = [j["postchange_data"].get("comments", "")[:200] for j in journals]
    inv = E.invariants(L)
    pre = json.loads((E.EVID / PRE_EVIDENCE).read_text(encoding="utf-8"))["invariants_after"]
    ok = S66.inv_ok_18f(pre, inv)
    v = S66.validate("F1", L)
    structural = any(dup.values()) or unexpected["devices_18f_already_present"] or unexpected["front_rear_ports_on_devices"] or unexpected["circuits"] \
        or any(a != "create" for (_, a) in by) or not all(mappings.values())
    if structural or not all(ok.values()):
        outcome = "C_UNEXPECTED_STATE_STOP"
    elif all(converged.values()) and v["pass"]:
        outcome = "A_CANARY_RECOVERED"
    else:
        outcome = "B_PARTIAL_MINIMAL_PLAN_REQUIRED"
    out(f"Intended F1 objects: {len(intended)} | present {sum(present.values())} | converged {sum(converged.values())} | missing {missing}")
    out(f"Port-template mappings correct: {sum(mappings.values())}/{len(mappings)}")
    out("Duplicates:", json.dumps(dup))
    out("Unexpected:", json.dumps(unexpected))
    out("Change log in canary window (detailed):", json.dumps({f"{k[0]}:{k[1]}": n for k, n in by.items()}))
    out("Change-log scope:", json.dumps(scope))
    out(f"Change log totals: object_changes_total_count={inv['changelog_total']} object_changes_delete_count={inv['changelog_deletes']}")
    out("Invariants vs last pre-canary evidence:", json.dumps(ok))
    out(f"F1 validator (read-only): pass={v['pass']} scope={v['scope']}")
    out(f"OUTCOME: {outcome}")
    payload = {
        "stage": "18F", "substage": "F1", "kind": "READ-ONLY recovery read-back", "timestamp_utc": stamp,
        "interrupted_run": {"name": INTERRUPTED, "classification": "BLOCKED_BY_CHANGELOG_SERIALIZATION / WRITE_STATE_REQUIRES_READBACK",
                            "raw_evidence_written": False,
                            "note": ("NetBox object creation/read-back succeeded for every executed operation (console: HTTP_SUCCESS_AND_CONVERGED), "
                                     "but the post-write invariant collection was interrupted by core/object-changes serialization of "
                                     "PortTemplateMapping (HTTP 500 SerializerNotFound). The process stopped before Stage.finish(): the run "
                                     "has no raw evidence file; 9 journal entries reference the never-written evidence name."),
                            "journal_entries_referencing_unwritten_evidence": ref_missing},
        "observed_platform_limitation": ("During Stage 18F, NetBox 4.7.1 returned SerializerNotFound when detailed core/object-changes API "
                                         "results included internal PortTemplateMapping records. The project therefore separated server-side "
                                         "change counts from bounded detailed change inspection. This preserved delete/change invariants without "
                                         "modifying NetBox core or suppressing legitimate change records."),
        "intended": intended, "present": present, "converged": converged, "missing": missing,
        "port_template_mappings": mappings, "duplicates": dup, "unexpected": unexpected,
        "change_log": {"object_changes_total_count": inv["changelog_total"], "object_changes_delete_count": inv["changelog_deletes"],
                       "detailed_change_query_scope": scope["filters"], "detailed_change_records_inspected": scope["detailed_change_records_inspected"],
                       "records_in_scope_total_count": scope["records_in_scope_total_count"],
                       "change_log_serializer_exclusions_for_detail_only": scope["change_log_serializer_exclusions_for_detail_only"],
                       "excluded_from_detail_count": scope["excluded_from_detail_count"],
                       "detailed_by_type_action": {f"{k[0]}:{k[1]}": n for k, n in by.items()}},
        "invariants_pre_canary_evidence": PRE_EVIDENCE, "invariants_now": inv, "invariant_checks": ok, "f1_validation": v,
        "outcome": outcome, "http_methods_used": ["GET"],
    }
    common.refuse_existing(E.EVID / f"{name}.json", E.LOGS / f"{name}.txt")
    common.write_json(E.EVID / f"{name}.json", payload)
    E.LOGS.mkdir(parents=True, exist_ok=True)
    (E.LOGS / f"{name}.txt").write_text("\n".join(E.LOGBUF) + "\n", encoding="utf-8")
    out(f"Evidence: 07-testing/raw/stage18f/{name}.json")
    sys.exit(0 if outcome == "A_CANARY_RECOVERED" else 1)


if __name__ == "__main__":
    main()
