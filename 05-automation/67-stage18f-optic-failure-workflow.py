"""
Stage 18F-8 - high-speed optic failure canary on the SIMULATED DCI path A (sim-dci-rtr-a qsfp28-0/0/0, optic OPT-qsfp28-0/0/0).

  SIMULATED_MONITORING event (fixture config/stage18f-optical-fixtures.json) -> correlate device / interface / optic / patch path /
  circuit through the Source of Truth -> priority TT OPEN (readiness not_ready; DCI still serviceable via path B) -> TRIAGED ->
  ASSIGNED -> Break-Fix IN_PROGRESS (simulated diagnostic: TX low at the local optic) -> REPLACEMENT_REQUESTED -> unauthorised
  attempt BLOCKED_BY_POLICY (0 HTTP calls) -> AUTHORIZED -> SIMULATED_REMEDIATION (optic replaced: original retained as
  decommissioning, OPT-qsfp28-0/0/0-R1 active on the same interface) -> VALIDATING -> TX/RX fixture healthy + expected neighbour
  PASS + path A traced end to end -> readiness gate READY -> RETURN_TO_SERVICE -> RESOLVED -> CLOSED.

Reuse instead of duplication: the transition table is 64-stage18e-failure-workflows.steps() (the 18E state machine, unchanged)
with one scenario registered in memory; the primitives (journal markers, compare-and-set, refresh, inventory lookup) are the
18E helpers; writes go through stage18c_engine.execute_op (read-back, 1 attempt, DELETE refused). Only the 18F-specific parts
are new: SoT correlation of the optical path, optical health checks and the DCI path readiness gate (stage18f_paths).

No device configuration is pushed; no protected BRK-B01 object is touched; the circuit and cabling are never modified.

Usage:  python 67-stage18f-optic-failure-workflow.py --mode plan|apply|verify|idempotency
"""

import argparse
import importlib.util
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
_spec = importlib.util.spec_from_file_location("wf18e", HERE / "64-stage18e-failure-workflows.py")
wf = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(wf)                      # imports stage18d_engine and configures it for stage18e ...
import stage18f_paths as FP  # noqa: E402

D, E = FP.D, FP.E
D.configure("stage18f")                           # ... evidence and logs of this script go to stage18f
import ipam_experiment_common as common  # noqa: E402

SC = "optic"
ACTOR = "05-automation/67-stage18f-optic-failure-workflow.py"
EVENTS = {e["event_id"]: e for e in FP.FIX["events"]}
wf.EVENTS.update(EVENTS)
wf.SCENARIOS[SC] = {
    "device": "sim-dci-rtr-a", "tt": "TT-18F-0001", "rpl": "RPL-18F-0001", "chg": FP.SPEC["change_references"]["W"],
    "event": "EVT-18F-0001", "duplicate": "EVT-18F-0002", "clear": "EVT-18F-0003",
    "component": "OPT-qsfp28-0/0/0", "replacement": "OPT-qsfp28-0/0/0-R1", "failed_health": "degraded", "replace": True,
    "approver": "Network Engineering (simulated approver role)", "component_kind": "inventory_item",
    "diagnosis": "SIMULATED diagnostic: local optic TX below range, far-end RX below range, connector inspection and polarity PASS, "
                 "link loss within budget -> fault isolated to the local 100G optic; replacement required",
    "remediation": "SIMULATED_REMEDIATION: OPT-qsfp28-0/0/0 removed (retained as decommissioning), OPT-qsfp28-0/0/0-R1 "
                   "(same generic class 100G-LR4-CLASS) installed on sim-dci-rtr-a qsfp28-0/0/0; no cabling, circuit or configuration change",
}
S = wf.SCENARIOS[SC]


def steps():
    """The 18E transition table; only the triage text is replaced by the optical-path correlation."""
    st = wf.steps(SC)
    for s in st:
        if s["n"] == 4:
            s["text"] = lambda c: (f"TRIAGED via NetBox SoT lookup: {c['corr']['where']}; interface {c['corr']['interface']}; optic "
                                   f"{c['corr']['optic']}; patch path {c['corr']['patch_path']}; circuit {c['corr']['circuit']} "
                                   f"(provider {c['corr']['provider']}); remote end {c['corr']['remote_end']}; owner {c['corr']['owner']}; "
                                   f"DCI serviceable via path B: {c['corr']['path_b_ready']}.")
    return st


def correlate(L, d):
    q = FP.answer_questions(L)
    pa = FP.path_status(L, "A", FP.current_measurement_set(L))
    pb = FP.path_status(L, "B")
    seg1 = pa["detail"]["segments"].get("local-client (patching canary)") or {}
    return {"where": q["WHERE is it?"], "rack": (d.get("rack") or {}).get("name"), "position_u": d.get("position"),
            "owner": (d.get("owner") or {}).get("name"), "operational_owner": E.cfv(d, "operational_owner"),
            "criticality": E.cfv(d, "criticality"), "lifecycle_state": E.cfv(d, "lifecycle_state"),
            "interface": "qsfp28-0/0/0", "optic": [o["name"] for o in FP.optic_on(L, d["name"], "qsfp28-0/0/0", active_only=False)],
            "patch_path": " -> ".join(f"{h[0]}:{h[2]}" for h in seg1.get("hops", [])),
            "circuit": FP.SPEC["paths"]["A"]["circuit"], "provider": FP.SPEC["provider"]["name"],
            "remote_end": FP.SPEC["paths"]["A"]["remote_router"], "path_a": {k: pa[k] for k in ("ready", "reasons", "measurement_set")},
            "path_b_ready": pb["ready"], "path_b_reasons": pb["reasons"], "questions": q}


def context(L, d):
    corr = correlate(L, d)
    gate = FP.path_status(L, "A", FP.current_measurement_set(L), allow_ticket=S["tt"])
    ev = EVENTS[S["event"]]
    return {"corr": corr, "priority": wf.OPS.priority(wf.SPEC, ev["severity"], corr["criticality"]), "gate_reasons": gate["reasons"],
            "gate_checks": gate["checks"], "gate": gate, "power_short": "not modelled for 18F objects", "console_short": "not modelled"}


def health_checks(L, d):
    clear, rng = EVENTS[S["clear"]], FP.FIX["expected_range"]
    ms = FP.FIX["measurement_sets"][clear["measurement_set"]]
    new, old = wf.item(L, d["name"], S["replacement"]), wf.item(L, d["name"], S["component"])
    iface = E.comp(L, "interfaces", d["name"]).get("qsfp28-0/0/0") or {}
    pa = FP.path_status(L, "A", clear["measurement_set"], allow_ticket=S["tt"])
    _, b2_sha, _ = D.baseline_r2()
    return {
        "clear_event_observed_healthy": clear["observed_state"] == "healthy" and clear["correlation_key"] == EVENTS[S["event"]]["correlation_key"],
        "replacement_optic_active_on_same_interface": bool(new) and E.val(new.get("status")) == "active" and new.get("component_id") == iface.get("id")
                                                      and new.get("label") == (old or {}).get("label"),
        "failed_optic_retained_decommissioning": bool(old) and E.val(old.get("status")) == "decommissioning",
        "simulated_tx_rx_in_range": FP.fixture_ok(ms, rng),
        "connector_inspection_and_polarity_pass": ms["connector_inspection"] == "PASS" and ms["polarity"] == "PASS",
        "lldp_expected_neighbour_observed": ms.get("lldp_observed") == FP.expected_neighbour("A"),
        "path_a_traced_end_to_end": all(v for k, v in pa["checks"].items() if k.startswith("segment_")) and pa["checks"]["transport_passes_channel_and_circuit"],
        "path_b_unaffected": FP.path_status(L, "B")["ready"],
        "circuits_unchanged_active": all(E.val(L["circuit"][c]["status"]) == "active" for c in FP.SPEC["circuits"]),
        "protected_set_equals_r2_baseline": E.snapshots(L)["protected_sha256"] == b2_sha,
    }


def gate_file(glob, folder):
    f = sorted((E.PROJECT / "07-testing/raw" / folder).glob(glob))
    return json.loads(f[-1].read_text(encoding="utf-8")).get("result") if f else None


def run(mode):
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    name = f"18f-optic-{mode}-{stamp}"
    E.EVID.mkdir(parents=True, exist_ok=True)
    out = E.out
    out("=" * 100)
    out(f"Stage 18F-8 | optic failure canary | mode={mode} | {stamp} | TT {S['tt']} | change reference {S['chg']}")
    out("=" * 100)
    if mode == "apply":
        for g, folder in (("18f-G-verify-*.json", "stage18f"), ("18f-F5-verify-*.json", "stage18f"),
                          ("18d-final-validation-*.json", "stage18d"), ("18de-final-validation-*.json", "stage18e")):
            if gate_file(g, folder) != "PASS":
                sys.exit(f"GATE: {g} has no PASS evidence")
    if mode == "idempotency" and gate_file("18f-optic-verify-*.json", "stage18f") != "PASS":
        sys.exit("GATE: optic workflow has no PASS verify evidence")
    L = E.load()
    inv_before = E.invariants(L)
    if not E.t_ok(inv_before):
        sys.exit("PRECHECK FAILED: T01-T10 invariants do not hold")
    d = L["dev"][S["device"]]
    js = wf.journals(d["id"])
    done = wf.done_steps(SC, js)
    records, blocked, policy_blocks, dedupe, snaps = [], [], [], [], {}
    stop = None
    for st in steps():
        if st["n"] in done:
            continue
        if mode != "apply":
            records.append({"step": st["n"], "name": st["name"], "status": "PENDING"})
            continue
        d = wf.refresh(L, S["device"])
        ctx = context(L, d)
        rec = {"step": st["n"], "name": st["name"], "writes": []}
        if st.get("check") == "dedupe":
            e2 = EVENTS[S["duplicate"]]
            active = E.cfv(d, "last_health_event")
            same = active in EVENTS and e2["correlation_key"] == EVENTS[active]["correlation_key"]
            rec.update(status="DEDUPLICATED" if same else "NEW_INCIDENT", event=S["duplicate"], correlation_key=e2["correlation_key"],
                       active_event=active)
            dedupe.append(rec)
            records.append(rec)
            if not same:
                stop = "duplicate event did not correlate to the active incident"
                break
            continue
        if st.get("check") == "authorization_block":
            authorized = E.cfv(d, "replacement_authorized") is True and E.cfv(d, "replacement_state") == "replacement_authorized"
            rec.update(status=E.BLOCKED_BY_POLICY if not authorized else "UNEXPECTED_AUTHORIZED",
                       attempted_payload={"custom_fields": {"replacement_state": "repair_or_replacement"}},
                       state_at_attempt=wf.device_state(d, ("replacement_state", "replacement_authorized", "replacement_ticket")),
                       rule="optic replacement requires replacement_authorized=true AND replacement_state=replacement_authorized",
                       http_calls=0)
            policy_blocks.append(rec)
            records.append(rec)
            if authorized:
                stop = "authorisation block test did not block"
                break
            continue
        if st.get("guard") == "authorized" and not (E.cfv(d, "replacement_authorized") is True
                                                    and E.cfv(d, "replacement_state") == "replacement_authorized"):
            rec.update(status=E.BLOCKED_BY_POLICY, why="replacement not authorised")
            records.append(rec)
            stop = "repair attempted without authorisation"
            break
        if st.get("guard") == "health_checks":
            L = E.load()
            d = L["dev"][S["device"]]
            hc = health_checks(L, d)
            ctx["health_checks"] = rec["health_checks"] = hc
            if not all(hc.values()):
                rec.update(status="FAIL", why="optical health checks failed")
                records.append(rec)
                stop = "health checks failed"
                break
        if st.get("guard") == "readiness":
            rec["readiness"] = {k: ctx["gate"][k] for k in ("ready", "reasons", "checks", "measurement_set")}
            if not ctx["gate"]["ready"]:
                rec.update(status="FAIL", why=f"path readiness gate failed: {ctx['gate']['reasons']}")
                records.append(rec)
                stop = "readiness gate failed"
                break
        if st["n"] == 1:
            pb = FP.path_status(L, "B")
            rec["serviceable_via_path_b"] = pb["ready"]
            snaps["sot_lookup_at_failure_before_write"] = {k: v for k, v in ctx["corr"].items() if k != "questions"}
            if not pb["ready"]:
                rec.update(status="FAIL", why=f"path B not ready ({pb['reasons']}) - DCI would not remain serviceable")
                records.append(rec)
                stop = "no surviving DCI path"
                break
        want = {f: (to if to != "{priority}" else ctx["priority"]) for f, (_, to) in st.get("dev", {}).items()}
        bad = {f: {"expected_from": list(fr), "live": E.cfv(d, f)} for f, (fr, _) in st.get("dev", {}).items()
               if wf.norm(E.cfv(d, f)) not in tuple(wf.norm(x) for x in fr) and E.cfv(d, f) != want[f]}
        if bad:
            rec.update(status="BLOCKED", why="unexpected FROM state (compare-and-set)", conflict=bad)
            blocked.append(rec)
            records.append(rec)
            stop = "compare-and-set conflict"
            break
        if want:
            r = E.execute_op({"kind": "update", "endpoint": "dcim/devices/", "object_id": d["id"], "target": f"{S['device']}|{st['name']}",
                              "payload": {"custom_fields": want}, "current": wf.device_state(d, want), "reason": st["name"]})
            rec["writes"].append(r)
            if r["outcome"] not in (E.HTTP_SUCCESS_AND_CONVERGED, E.ALREADY_DESIRED_STATE):
                rec["status"] = r.get("status", r["outcome"])
                records.append(rec)
                stop = f"device write {r['outcome']}"
                break
        for a in st.get("inv", []):
            if a[0] == "status":
                _, nm, fr, to = a
                it = wf.item(L, S["device"], nm)
                if it is None or (E.val(it.get("status")) not in fr and E.val(it.get("status")) != to):
                    rec.update(status="BLOCKED", why=f"optic {nm} not in expected state {fr}")
                    stop = "inventory compare-and-set conflict"
                    break
                r = E.execute_op({"kind": "update", "endpoint": "dcim/inventory-items/", "object_id": it["id"], "target": f"{S['device']}|{nm}",
                                  "payload": {"status": to}, "current": {"status": E.val(it.get("status"))}, "reason": st["name"]})
            else:
                _, nm = a
                if wf.item(L, S["device"], nm):
                    continue
                orig = wf.item(L, S["device"], S["component"])
                r = E.execute_op({"kind": "create", "endpoint": "dcim/inventory-items/", "target": f"{S['device']}|{nm}", "reason": st["name"],
                                  "payload": {"device": d["id"], "name": nm, "label": orig.get("label"), "role": E.oid(orig.get("role")),
                                              "status": "active", "component_type": "dcim.interface", "component_id": orig.get("component_id"),
                                              "asset_tag": f"SIM-AT-OPT-{S['device'].upper()}-qsfp28-0/0/0-R1", "discovered": False,
                                              "description": f"SIMULATED replacement optic for {S['component']} under {S['rpl']} - "
                                                             f"{orig.get('description')}",
                                              "tags": [t["id"] for t in orig.get("tags") or []],
                                              "custom_fields": {"asset_identity_source": "simulated"}}})
            rec["writes"].append(r)
            if r["outcome"] not in (E.HTTP_SUCCESS_AND_CONVERGED, E.ALREADY_DESIRED_STATE):
                stop = f"inventory write {r['outcome']}"
                break
        if stop:
            rec.setdefault("status", "FAIL")
            records.append(rec)
            break
        d = wf.refresh(L, S["device"])
        ctx2 = {**ctx, "corr": correlate(L, d)}
        text = (wf.marker(SC, st["n"]) + f"{st['name']} [{(E.cfv(d, 'tt_priority') or ctx['priority']).upper()}] {st['text'](ctx2)} "
                f"Change {S['chg']}. Actor {ACTOR} (shared API identity). Evidence 07-testing/raw/stage18f/{name}.json")
        j = E.execute_op({"kind": "create", "endpoint": "extras/journal-entries/", "target": f"{S['device']}|journal|{st['n']}",
                          "reason": "TT transition record", "payload": {"assigned_object_type": "dcim.device", "assigned_object_id": d["id"],
                                                                        "kind": st["kind"], "comments": text}})
        rec["journal"] = {"outcome": j["outcome"], "id": j.get("object_id")}
        rec["state_after"] = wf.device_state(d, ("health_state", "readiness_state", "tt_state", "tt_priority", "incident_ticket",
                                                 "replacement_state", "replacement_authorized", "replacement_ticket", "last_health_event"))
        rec["status"] = "DONE" if j["outcome"] == E.HTTP_SUCCESS_AND_CONVERGED else "JOURNAL_" + j["outcome"]
        records.append(rec)
        out(f"  step {st['n']:02d} {st['name']:<42} {rec['status']:<12} {json.dumps({k: v for k, v in rec['state_after'].items() if v not in (None, '')})[:150]}")
        if j["outcome"] != E.HTTP_SUCCESS_AND_CONVERGED:
            stop = "journal write did not converge"
            break
        if st["n"] == 1:
            snaps["questions_at_failure"] = FP.answer_questions(L)
    for r in records:
        if r.get("status") in ("DEDUPLICATED", E.BLOCKED_BY_POLICY, "PENDING"):
            out(f"  step {r['step']:02d} {r['name']:<42} {r['status']}")
    L = E.load()
    d = L["dev"][S["device"]]
    js = wf.journals(d["id"])
    inv_after = E.invariants(L)
    ok = E.inv_ok(inv_before, inv_after)
    ok["ip_address_count_unchanged"] = inv_before["ip_address_count"] == inv_after["ip_address_count"]
    remaining = [st["n"] for st in steps() if st["n"] not in wf.done_steps(SC, js) and st.get("check") is None]
    q = FP.answer_questions(L)
    final = wf.device_state(d, ("health_state", "readiness_state", "tt_state", "incident_ticket", "replacement_state",
                                "replacement_authorized", "lifecycle_state", "commissioning_state"))
    exp = {"health_state": "healthy", "readiness_state": "ready", "tt_state": "closed", "incident_ticket": S["tt"],
           "replacement_state": "return_to_service", "lifecycle_state": "active"}
    final_ok = all(final.get(k) == v for k, v in exp.items())
    pa = FP.path_status(L, "A", FP.current_measurement_set(L))
    pb = FP.path_status(L, "B")
    items = {x["name"]: E.val(x.get("status")) for x in L["inventory_items"] if x["device"]["id"] == d["id"]}
    writes = [w for r in records for w in r.get("writes", []) if w["outcome"] != E.ALREADY_DESIRED_STATE] + \
             [r["journal"] for r in records if r.get("journal")]
    non_conv = [w for r in records for w in r.get("writes", []) if w["outcome"] in (E.HTTP_FAILURE, E.HTTP_SUCCESS_BUT_NOT_CONVERGED)]
    paths_ok = pa["ready"] and pb["ready"]
    if mode == "plan":
        result = "PLANNED"
    elif mode == "idempotency":
        result = "PASS" if (not remaining and not writes and final_ok and paths_ok and all(ok.values())) else "FAIL"
    elif mode == "verify":
        result = "PASS" if (not remaining and final_ok and paths_ok and all(ok.values())) else "FAIL"
    else:
        result = "PASS" if (not stop and not remaining and final_ok and paths_ok and all(ok.values()) and not non_conv and not blocked) else "FAIL"
    out(f"Steps total={len(steps())} already_done={len(done)} executed_writes={len(writes)} remaining={remaining} stop={stop}")
    out("Final state      :", json.dumps(final))
    out("Optics           :", json.dumps(items))
    out(f"Path A ready={pa['ready']} {pa['reasons']} (fixture '{pa['measurement_set']}') | Path B ready={pb['ready']} {pb['reasons']}")
    out("Invariant checks :", json.dumps(ok))
    for k, v in q.items():
        out(f"  Q {k:<30} {v}"[:400])
    out(f"RESULT: {result}")
    payload = {"stage": "18F-8", "scenario": SC, "mode": mode, "timestamp_utc": stamp, "result": result, "ticket": S["tt"],
               "replacement_ticket": S["rpl"], "change_reference": S["chg"], "device": S["device"],
               "events": {"failure": EVENTS[S["event"]], "duplicate": EVENTS[S["duplicate"]], "clear": EVENTS[S["clear"]]},
               "labels": {"monitoring": "SIMULATED_MONITORING", "remediation": "SIMULATED_REMEDIATION",
                          "measurements": "SIMULATED fixture values (config/stage18f-optical-fixtures.json), never live telemetry",
                          "ticketing": "simulated priority TT represented in the Source of Truth (no external ITSM)"},
               "state_machine": "64-stage18e-failure-workflows.steps() (18E transition table, reused unchanged)",
               "steps_already_done": sorted(done), "records": records, "policy_blocks": policy_blocks, "deduplication": dedupe,
               "blocked": blocked, "stop": stop, "remaining_steps": remaining, "final_state": final, "expected_final_state": exp,
               "final_state_ok": final_ok, "optics": items, "path_A": {k: pa[k] for k in ("ready", "reasons", "checks", "measurement_set")},
               "path_B": {k: pb[k] for k in ("ready", "reasons", "checks")}, "snapshots": snaps, "questions": q,
               "journal_transitions": [{"id": j["id"], "kind": E.val(j.get("kind")), "created": j.get("created"), "comments": j["comments"]}
                                       for j in sorted(js, key=lambda j: j["id"]) if j["comments"].startswith(f"[{S['tt']}]")],
               "invariants_before": inv_before, "invariants_after": inv_after, "invariant_checks": ok,
               "max_attempts_per_target_action": E.MAX_ATTEMPTS_PER_TARGET_ACTION}
    common.refuse_existing(E.EVID / f"{name}.json", E.LOGS / f"{name}.txt")
    common.write_json(E.EVID / f"{name}.json", payload)
    out(f"Evidence: 07-testing/raw/stage18f/{name}.json")
    E.LOGS.mkdir(parents=True, exist_ok=True)
    (E.LOGS / f"{name}.txt").write_text("\n".join(E.LOGBUF) + "\n", encoding="utf-8")
    sys.exit(0 if result in ("PASS", "PLANNED") else 1)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", required=True, choices=("plan", "apply", "verify", "idempotency"))
    run(ap.parse_args().mode)
