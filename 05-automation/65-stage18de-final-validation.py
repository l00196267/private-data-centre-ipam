"""
Stage 18D / 18E final validation and invariants (READ-ONLY: a session guard refuses every non-GET/HEAD/OPTIONS request).

  python 65-stage18de-final-validation.py --stage 18d   -> 07-testing/raw/stage18d/18d-final-validation-<UTC>.json
                                                          07-testing/processed/stage18d-operational-validation.json
     gate for 18E: P0 = 0; D0..D4 + readiness gate each with PASS apply, verify and idempotency evidence (new semantics);
     22/22 operational-scope devices evaluated; invariants vs baselines.
  python 65-stage18de-final-validation.py --stage 18e   -> 07-testing/raw/stage18e/18de-final-validation-<UTC>.json
                                                          07-testing/processed/stage18e-failure-validation.json
     4 scenarios (dimm, media, network, psu): verify + idempotency PASS, transitions complete, unauthorised replacement BLOCKED,
     the 13 operational questions answered per failed asset; all 18D checks re-run.

Baselines (recorded before the writes they protect):
  * first 18d0-P-precheck: T01-T10 canonical set, brownfield, change-log deletes, semantic prefixes, cooling topology
  * immutable 18D-r2 baseline artifact (18d-r2-baseline-*.json): protected set incl. power topology
  * Stage 18C final values: legacy component hashes recomputed with the device display suffix ' (SIM-AT-..)' reverted

Note: 07-testing/raw/stage18e/18de-final-validation-20261205T104354Z.json is a FAIL produced by the previous (single-stage)
version of this script, run before any 18E scenario existed (read-only; kept as historical evidence).
"""

import argparse
import importlib.util
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import stage18d_engine as D  # noqa: E402
import stage18d_ops as OPS  # noqa: E402

E = D.E
import ipam_experiment_common as common  # noqa: E402

_request = E.nb.session.request


def _guarded(method, url, *a, **k):
    if method.upper() not in ("GET", "HEAD", "OPTIONS"):
        raise RuntimeError(f"READ-ONLY GUARD: refused {method} {url}")
    return _request(method, url, *a, **k)


E.nb.session.request = _guarded
spec = importlib.util.spec_from_file_location("wf", Path(__file__).resolve().parent / "64-stage18e-failure-workflows.py")
WF = importlib.util.module_from_spec(spec)
spec.loader.exec_module(WF)
RAW_D = E.PROJECT / "07-testing/raw/stage18d"
RAW_E = E.PROJECT / "07-testing/raw/stage18e"
PROC = E.PROJECT / "07-testing/processed"
LEGACY_18C = {"fabric_cables": "d8b8f100ae573626", "underlay_and_loopback_ips": "6928b3033c6b3fba", "asns": "e86b1fd6bcfde136",
              "config_contexts": "8689e70c6a463020", "cisco_dell_device_types": "322a6b75d9b0fb00",
              "cisco_dell_templates": "a6cc464f33ce97d6", "oob_console_cables": "540d6867f616b6f2", "primary_ip4": "7ae6a815b95bcd8a",
              "brk_non_mgmt_interfaces": "9b3469a25a55c02c", "vlans": "d06f1b25d0a938b9", "ip_ranges": "7072950bc3af617e"}
# legacy oob_ips / prefixes / brk_devices_identity are not listed: the 18C definitions include the 2 SIMULATED BMC IPs, prefix
# last_updated (18D-0 metadata) and operational custom fields by design; their 18D-r2 equivalents are checked instead.
SUBSTAGES_18D = [("18d0", "D0"), ("18d", "D1"), ("18d", "D2"), ("18d", "D3"), ("18d", "D4"), ("18d5", "G")]


def first(glob, d=RAW_D):
    f = sorted(d.glob(glob))
    return json.loads(f[0].read_text(encoding="utf-8")) if f else None


def last(glob, d=RAW_D):
    f = sorted(d.glob(glob))
    return (json.loads(f[-1].read_text(encoding="utf-8")), f[-1].name) if f else (None, None)


def stage18d_checks(L, inv):
    checks, facts = {}, {}
    base = first("18d0-P-precheck-*.json")["invariants"]
    b2, b2_sha, b2_name = D.baseline_r2()
    facts["baselines"] = {"18d0_precheck": sorted(RAW_D.glob("18d0-P-precheck-*.json"))[0].name, "r2_artifact": b2_name}
    checks["t01_t10_canonical_120_unchanged"] = E.t_ok(inv) and inv["canonical_address_set_sha256"] == base["canonical_address_set_sha256"] \
        and inv["canonical_count"] == 120
    checks["brownfield_unchanged"] = inv["brownfield_sha256"] == base["brownfield_sha256"]
    checks["protected_equals_r2_baseline"] = inv["protected_sha256"] == b2_sha
    checks["preexisting_ips_unchanged"] = inv["preexisting_ips_sha256"] == base["preexisting_ips_sha256"]
    checks["delete_count_unchanged_291"] = inv["changelog_deletes"] == base["changelog_deletes"] == 291
    leg = inv["legacy_18c_protected_component_sha256_display_reverted"]
    for k, v in LEGACY_18C.items():
        checks[f"18c_{k}_unchanged"] = leg.get(k) == v
    pc = inv["protected_component_sha256"]
    checks["prefixes_semantic_unchanged_since_18d0_precheck"] = pc["prefixes_semantic"] == base["protected_component_sha256"]["prefixes_semantic"]
    checks["cooling_topology_unchanged_since_18d0_precheck"] = pc["cooling_topology"] == base["protected_component_sha256"]["cooling_topology"]
    checks["power_topology_equals_r2_baseline"] = pc["power_topology"] == b2["power_topology"]
    v4, v4n = last("18c4-physical-validation-*.json", E.PROJECT / "07-testing/raw/stage18c")
    checks["18c4_physical_validation_pass_20_20"] = bool(v4) and v4.get("result") == "PASS" and v4["summary"]["devices_pass"] == "20/20"
    facts["physical_validation_evidence"] = v4n
    code = "\n".join((E.PROJECT / "05-automation" / f).read_text(encoding="utf-8") for f in
                     ("61-stage18d0-prefix-governance.py", "62-stage18d-operational-foundation.py", "63-stage18d-readiness-gate.py",
                      "64-stage18e-failure-workflows.py", "stage18d_engine.py", "stage18d_ops.py"))
    checks["no_device_config_push_code"] = not re.search(r"^\s*(import|from)\s+(netmiko|napalm|scrapli|paramiko|ncclient)", code, re.M)
    pf = L["prefixes"]
    audit = json.loads((PROC / "professional-ipam-audit.json").read_text(encoding="utf-8"))
    facts["p0"] = {"environment": f"{sum(1 for p in pf if E.cfv(p, 'environment') == 'simulated_lab')}/{len(pf)}",
                   "audit52_open_p0": [g["component"] for g in audit["gap_analysis"] if g["priority"] == "P0" and g["status"] != "IMPLEMENTED"]}
    checks["p0_open_zero"] = not facts["p0"]["audit52_open_p0"]
    ev = {}
    for prefix, sub in SUBSTAGES_18D:
        row = {}
        for mode in ("apply", "verify", "idempotency"):
            j, n = last(f"{prefix}-{sub}-{mode}-*.json")
            row[mode] = {"result": (j or {}).get("result"), "evidence": n, "validation_scope": (j or {}).get("validation_scope")}
        ev[f"{prefix}-{sub}"] = row
        checks[f"{prefix}_{sub}_apply_verify_idempotency_pass"] = all(row[m]["result"] == "PASS" for m in row) \
            and row["idempotency"]["validation_scope"] == "FULL_SCOPE+IDEMPOTENCY"
    facts["substage_evidence"] = ev
    ops = E.operational_devices(L)
    scope = ops + [L["dev"][n] for n in WF.SPEC["sim_assets"]]
    ident = [{"device": d["name"], "asset_tag": d.get("asset_tag"), "serial": d.get("serial") or None,
              "asset_identity_source": E.cfv(d, "asset_identity_source"), "rack": (d.get("rack") or {}).get("name"),
              "position": d.get("position"), "role": d["role"]["slug"], "owner": (d.get("owner") or {}).get("name"),
              "fabric_domain": E.cfv(d, "fabric_domain"), "lifecycle_state": E.cfv(d, "lifecycle_state"),
              "health_state": E.cfv(d, "health_state"), "readiness_state": E.cfv(d, "readiness_state"),
              "replacement_state": E.cfv(d, "replacement_state"), "replacement_authorized": E.cfv(d, "replacement_authorized"),
              "ticket": E.cfv(d, "incident_ticket"), "tt_state": E.cfv(d, "tt_state"),
              "simulated_test_asset": any(t["slug"] == "simulated-test-asset" for t in d["tags"])} for d in scope]
    checks["devices_evaluated_22"] = len(scope) == 22
    checks["asset_identity_22_synthetic_serial_empty"] = len(ident) == 22 and all(
        (r["asset_tag"] or "").startswith("SIM-AT-") and r["serial"] is None and r["asset_identity_source"] == "simulated" for r in ident)
    phys = OPS.physical_rows()
    gate = {d["name"]: OPS.readiness(L, d, baseline=b2, phys=phys) for d in scope}
    checks["readiness_22_ready_and_state_consistent"] = all(g["ready"] for g in gate.values()) and \
        all(E.cfv(L["dev"][n], "readiness_state") == "ready" for n in gate)
    checks["health_22_healthy"] = all(E.cfv(d, "health_state") == "healthy" for d in scope)
    checks["no_unresolved_tt"] = all(E.cfv(d, "tt_state") in (None, "closed") for d in scope)
    checks["replacement_not_pending"] = all(E.cfv(d, "replacement_state") in ("none", "return_to_service") for d in scope)
    facts["readiness_not_applicable"] = {n: [k for k, v in g["checks"].items() if v == OPS.NA] for n, g in gate.items()
                                         if any(v == OPS.NA for v in g["checks"].values())}
    return checks, facts, ident, gate


def stage18e_checks(L):
    checks, scen = {}, {}
    for sc, s in WF.SCENARIOS.items():
        ver, vn = last(f"18e-{sc}-verify-*.json", RAW_E)
        idem, idn = last(f"18e-{sc}-idempotency-*.json", RAW_E)
        d = L["dev"][s["device"]]
        js = WF.journals(d["id"])
        trans = [j for j in sorted(js, key=lambda j: j["id"]) if j["comments"].startswith(f"[{s['tt']}]")]
        applies = sorted(RAW_E.glob(f"18e-{sc}-apply-*.json"))
        first_apply = json.loads(applies[0].read_text(encoding="utf-8")) if applies else {}
        recs = {r["step"]: r for r in first_apply.get("records", [])}
        scen[sc] = {
            "device": s["device"], "component": s["component"], "ticket": s["tt"], "replacement_ticket": s["rpl"],
            "verify": {"result": (ver or {}).get("result"), "evidence": vn},
            "idempotency": {"result": (idem or {}).get("result"), "evidence": idn},
            "apply_evidence": [f.name for f in applies],
            "journal_transitions": len(trans),
            "transitions": [t["comments"].split(" [")[0] for t in trans],
            "policy_blocks": first_apply.get("policy_blocks", []), "deduplication": first_apply.get("deduplication", []),
            "serviceable_via_psu_b": (recs.get(1) or {}).get("serviceable_via_psu_b"),
            "health_checks": (recs.get(12) or {}).get("health_checks"),
            "readiness_at_return_to_service": (recs.get(13) or {}).get("readiness"),
            "questions_at_failure": (first_apply.get("snapshots") or {}).get("questions_at_failure"),
            "questions_now": WF.answer_questions(sc, L, d, js),
            "inventory_items": {x["name"]: E.val(x.get("status")) for x in L["inventory_items"] if x["device"]["id"] == d["id"]},
            "final_state": {f: E.cfv(d, f) for f in ("health_state", "readiness_state", "tt_state", "replacement_state", "replacement_authorized")},
        }
        checks[f"scenario_{sc}_verify_pass"] = (ver or {}).get("result") == "PASS"
        checks[f"scenario_{sc}_idempotency_pass"] = (idem or {}).get("result") == "PASS"
        checks[f"scenario_{sc}_transitions_complete"] = len(trans) == sum(1 for st in WF.steps(sc) if st.get("check") is None)
        if s["replace"]:
            checks[f"scenario_{sc}_unauthorised_replacement_blocked"] = any(
                b.get("status") == E.BLOCKED_BY_POLICY and b.get("http_calls") == 0 for b in scen[sc]["policy_blocks"])
            checks[f"scenario_{sc}_original_component_retained"] = scen[sc]["inventory_items"].get(s["component"]) == "decommissioning" \
                and scen[sc]["inventory_items"].get(s["replacement"]) == "active"
    checks["scenario_dimm_duplicate_event_deduplicated"] = any(x.get("status") == "DEDUPLICATED" for x in scen["dimm"]["deduplication"])
    checks["scenario_psu_serviceable_via_psu_b"] = scen["psu"]["serviceable_via_psu_b"] is True
    return checks, scen


def main(stage):
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    raw = RAW_D if stage == "18d" else RAW_E
    D.configure("stage18d" if stage == "18d" else "stage18e")
    name = f"18d-final-validation-{stamp}" if stage == "18d" else f"18de-final-validation-{stamp}"
    E.out("=" * 100)
    E.out(f"Stage {stage.upper()} final validation (READ-ONLY) | {stamp}")
    E.out("=" * 100)
    cl_before = E.count("core/object-changes/")
    L = E.load()
    inv = E.invariants(L)
    checks, facts, ident, gate = stage18d_checks(L, inv)
    scen = {}
    if stage == "18e":
        c2, scen = stage18e_checks(L)
        checks.update(c2)
    cl_after = E.count("core/object-changes/")
    checks["read_only_changelog_unchanged"] = cl_before == cl_after
    ok = all(checks.values())
    for k, v in checks.items():
        E.out(f"  {'PASS' if v else 'FAIL'}  {k}")
    E.out("Readiness not-applicable checks:", json.dumps(facts["readiness_not_applicable"]))
    for sc, r in scen.items():
        E.out(f"--- {sc}: {r['device']} {r['ticket']} transitions={r['journal_transitions']} verify={r['verify']['result']} "
              f"idempotency={r['idempotency']['result']}")
        for q, a in r["questions_now"].items():
            E.out(f"    {q:<36} {a}"[:320])
    result = "PASS" if ok else "FAIL"
    E.out(f"RESULT: {result}  ({sum(checks.values())}/{len(checks)})")
    d_checks = {k: v for k, v in checks.items() if not k.startswith("scenario_")}
    d_out = {"stage": "18D", "timestamp_utc": stamp, "result": "PASS" if all(d_checks.values()) else "FAIL",
             "validated_by": name, "p0": facts["p0"], "asset_identity": ident,
             "readiness": {n: {"ready": g["ready"], "reasons": g["reasons"], "checks": g["checks"]} for n, g in gate.items()},
             "readiness_not_applicable": facts["readiness_not_applicable"],
             "substage_evidence": facts["substage_evidence"], "baselines": facts["baselines"],
             "schema": {"custom_fields": sorted(WF.SPEC["custom_fields"]), "choice_sets": WF.SPEC["choice_sets"],
                        "concept_separation": {"lifecycle_state": "asset lifecycle (unchanged by workflows)",
                                               "commissioning_state": "deployment readiness (unchanged by workflows)",
                                               "health_state": "operational condition",
                                               "readiness_state": "readiness gate result (gate is the only writer)"}},
             "monitoring_event_model": {"fixture": "05-automation/config/stage18e-monitoring-events.json", "source": "SIMULATED_MONITORING",
                                        "fields": ["event_id", "timestamp", "device", "component", "event_type", "severity",
                                                   "observed_state", "source", "correlation_key"], "events": len(WF.EVENTS)},
             "priority_matrix": WF.SPEC["priority_matrix"], "checks": d_checks}
    common.write_json(PROC / "stage18d-operational-validation.json", d_out)
    if stage == "18e":
        common.write_json(PROC / "stage18e-failure-validation.json", {
            "stage": "18E", "timestamp_utc": stamp, "result": result, "validated_by": name, "scenarios": scen,
            "checks": {k: v for k, v in checks.items() if k.startswith("scenario_")},
            "labels": {"monitoring": "SIMULATED_MONITORING", "remediation": "SIMULATED_REMEDIATION",
                       "ticketing": "simulated J5-style priority TT represented in the Source of Truth; no external ITSM",
                       "readiness": "generic Morpheus-style readiness concept (project-defined), not a model of any proprietary system"}})
    common.refuse_existing(raw / f"{name}.json", E.LOGS / f"{name}.txt")
    common.write_json(raw / f"{name}.json", {"stage": stage, "result": result, "checks": checks, "facts": facts, "invariants": inv,
                                             "legacy_18c_expected": LEGACY_18C, "changelog_before": cl_before, "changelog_after": cl_after,
                                             "readiness": d_out["readiness"], "scenarios": scen, "read_only": True})
    E.LOGS.mkdir(parents=True, exist_ok=True)
    (E.LOGS / f"{name}.txt").write_text("\n".join(E.LOGBUF) + "\n", encoding="utf-8")
    E.out(f"Evidence: {raw.relative_to(E.PROJECT)}/{name}.json")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--stage", required=True, choices=("18d", "18e"))
    main(ap.parse_args().stage)
