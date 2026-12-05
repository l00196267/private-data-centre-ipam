"""
Stage 18F - READ-ONLY recovery read-back of the interrupted F4 canary (journal entry refused for a circuit termination after a
converged write; no raw evidence was written by that run). GET only; writes one evidence file. Kept for reproducibility.
"""
import sys, json
from datetime import datetime, timezone
sys.path.insert(0, ".")
import stage18f_paths as FP
E, D = FP.E, FP.D
D.configure("stage18f")
import ipam_experiment_common as common
real = E.req
def g(m, p, payload=None, params=None):
    if m != "GET": raise RuntimeError("read-only")
    return real(m, p, payload, params)
E.req = g
stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
L = E.load()
recs, scope = E.bounded_object_changes(time_after="2026-12-05T21:24:00Z")
rows = [{"time": r["time"], "type": r["changed_object_type"], "action": r["action"]["value"], "object": r.get("object_repr")} for r in recs]
inv = E.invariants(L)
pre = json.loads((E.EVID / "18f-F4-plan-20261205T212349Z.json").read_text(encoding="utf-8"))["invariants_after"]
ok = {**D.inv_ok(pre, inv), "ip_address_count_unchanged": pre["ip_address_count"] == inv["ip_address_count"]}
state = {"circuits": [c["cid"] for c in L["circuits"]],
         "terminations": [(t["circuit"]["cid"], t["term_side"], t.get("xconnect_id"), bool(t.get("cable"))) for t in L["circuit_terminations"]],
         "f4_cables": [c["label"] for c in L["cables"] if str(c.get("label") or "").startswith(("SIM-DCI-A-OPT", "SIM-DCI-A-XC", "SIM-DCI-B", "SIM-DCI-A-PL-Z"))]}
payload = {"stage": "18F", "substage": "F4", "kind": "READ-ONLY recovery read-back of an interrupted canary",
           "interrupted_run": {"classification": "INTERRUPTED_AFTER_CONVERGED_WRITE / WRITE_STATE_REQUIRES_READBACK", "raw_evidence_written": False,
                               "cause": "POST extras/journal-entries/ -> HTTP 400 'Journaling is not supported for this object type (Circuits | circuit termination)': "
                                        "circuits.circuittermination had been added to the journal types in stage18f_paths.py (fixed: removed)."},
           "timestamp_utc": stamp, "change_log_window": scope, "change_records": rows, "live_state": state,
           "invariants_vs_F4_plan": ok, "object_changes_total_count": inv["changelog_total"], "object_changes_delete_count": inv["changelog_deletes"],
           "outcome": "B_PARTIAL_MINIMAL_PLAN_REQUIRED" if all(ok.values()) else "C_STOP", "http_methods_used": ["GET"]}
name = f"18f-recovery-F4-canary-interrupted-readback-{stamp}"   # prefix kept out of the gate globs
common.refuse_existing(E.EVID / f"{name}.json")
common.write_json(E.EVID / f"{name}.json", payload)
print(json.dumps({k: payload[k] for k in ("change_records", "live_state", "invariants_vs_F4_plan", "object_changes_delete_count", "outcome")}, indent=1))
print("Evidence", name)
