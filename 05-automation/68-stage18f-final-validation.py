"""
Stage 18F final validation (STRICTLY READ-ONLY: the session guard of 65-stage18de-final-validation.py refuses every request that
is not GET / HEAD / OPTIONS).

Proves: Stage 18F objects present (F1-F5, G with PASS apply / verify / idempotency evidence); physical media model valid (media
audit of BRK-B01 + 18F, every referenced NetBox enumeration exists in the live API choices); console/OOB refinement documented;
patching canary valid (native trace interface -> front -> rear -> rear -> front -> interface); DCI primary and secondary paths
valid and independently traceable; provider / circuit / demarcation traceability; optical model (DWDM channel front ports mapped
to line rear-port positions; transport trace passes channel and circuit); synthetic measurements labelled SIMULATED; expected
neighbour validation represented; high-speed optic scenario closed (verify + idempotency PASS, unauthorised replacement BLOCKED
with 0 HTTP calls, duplicate de-duplicated, original optic retained); readiness restored; 18D and 18E checks still PASS (run
in-process from 65); protected invariants unchanged; delete count unchanged (291); the 16 Source-of-Truth questions answered.

  python 68-stage18f-final-validation.py -> 07-testing/raw/stage18f/18f-final-validation-<UTC>.json
                                            07-testing/processed/stage18f-physical-media-dci-validation.json
"""

import importlib.util
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))


def _load(name, file):
    s = importlib.util.spec_from_file_location(name, HERE / file)
    m = importlib.util.module_from_spec(s)
    s.loader.exec_module(m)
    return m


V = _load("v65", "65-stage18de-final-validation.py")           # installs the GET/HEAD/OPTIONS-only guard
S66 = _load("s66", "66-stage18f-physical-media-dci.py")
W = _load("w67", "67-stage18f-optic-failure-workflow.py")
FP, D, E, SPEC = S66.FP, S66.D, S66.E, S66.SPEC
D.configure("stage18f")
import ipam_experiment_common as common  # noqa: E402

RAW = E.PROJECT / "07-testing/raw/stage18f"
PROC = E.PROJECT / "07-testing/processed"
DOC = E.PROJECT / "03-architecture/stage18f-physical-media-optical-dci.md"


def last(glob):
    f = sorted(p for p in RAW.glob(glob) if re.search(r"-\d{8}T\d{6}Z\.json$", p.name))
    return (json.loads(f[-1].read_text(encoding="utf-8")), f[-1].name) if f else (None, None)


def main():
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    name = f"18f-final-validation-{stamp}"
    out = E.out
    out("=" * 100)
    out(f"Stage 18F final validation (READ-ONLY) | {stamp}")
    out("=" * 100)
    cl_before = E.object_change_count()
    L = E.load()
    inv = E.invariants(L)
    checks, facts = {}, {}
    # ---------------- 18F substages
    ev = {}
    for sub in ("F1", "F2", "F3", "F4", "F5", "G"):
        row = {m: (last(f"18f-{sub}-{m}-*.json")[0] or {}).get("result") for m in ("apply", "verify", "idempotency")}
        ev[sub] = row
        checks[f"{sub}_apply_verify_idempotency_pass"] = all(v == "PASS" for v in row.values())
        checks[f"{sub}_live_validation_pass"] = bool(S66.validate(sub, L)["pass"])
    facts["substage_evidence"] = ev
    # ---------------- physical media model
    scope = {d["id"] for d in L["devices"] if E.cfv(d, "brick_id") in ("BRK-B01", SPEC["brick"])}
    audit = FP.media_audit(L, scope)
    facts["media_audit"] = audit
    checks["media_audit_no_findings_brk_b01_and_18f"] = not audit["findings"]
    if_ch = {c["value"] for c in E.options("dcim/interfaces/")["type"]["choices"]}
    cab_ch = {c["value"] for c in E.options("dcim/cables/")["type"]["choices"]}
    port_ch = {c["value"] for c in E.options("dcim/front-ports/")["type"]["choices"]}
    cp_ch = {c["value"] for c in E.options("dcim/console-ports/")["type"]["choices"]}
    refs = []
    for k, m in SPEC["media_classes"].items():
        refs += [("interface", x, x in if_ch) for x in m.get("interface_types", [])]
        refs += [("cable", x, x in cab_ch) for x in m.get("cable_types", [])]
        refs += [("port", x, x in port_ch) for x in m.get("connector_types", [])]
        refs += [("console", x, x in cp_ch) for x in m.get("console_port_types", [])]
    facts["media_enumerations_missing"] = [r for r in refs if not r[2]]
    checks["media_model_maps_to_native_netbox_enumerations"] = not facts["media_enumerations_missing"]
    f_cables = [c for c in L["cables"] if str(c.get("label") or "").startswith("SIM-DCI-")]
    checks["dci_cables_all_single_mode_fibre"] = len(f_cables) == len(SPEC["cables"]) and all(c.get("type") == "smf-os2" for c in f_cables)
    checks["dci_separated_from_oob_console_and_fabric"] = all(
        (t.get("object") or {}).get("name", "") and not str((t.get("object") or {}).get("name", "")).startswith(("Ethernet", "mgmt0", "bmc0", "Gi"))
        for c in f_cables for t in c["a_terminations"] + c["b_terminations"] if t["object_type"] == "dcim.interface") \
        and not any(FP.is_18f(L["dev"].get((p.get("device") or {}).get("name"), {})) for p in L["power_ports"] + L["console_ports"])
    # ---------------- console / OOB refinement (documentation only)
    doc = DOC.read_text(encoding="utf-8") if DOC.exists() else ""
    checks["console_oob_refinement_documented"] = "Dedicated Redundant Console/OOB Infrastructure Pod" in doc and "Fusion Rack" not in doc
    # ---------------- paths
    ms = FP.current_measurement_set(L)
    pa, pb = FP.path_status(L, "A", ms), FP.path_status(L, "B")
    facts["path_A"], facts["path_B"] = pa, pb
    checks["patch_canary_trace_end_to_end"] = bool(S66.validate("F3", L)["patch_trace_end_to_end"])
    checks["dci_primary_path_valid"] = pa["ready"]
    checks["dci_secondary_path_valid"] = pb["ready"]
    checks["paths_independent_no_shared_device_or_circuit"] = not (set(FP.path_devices("A")) & set(FP.path_devices("B"))) \
        and SPEC["paths"]["A"]["circuit"] != SPEC["paths"]["B"]["circuit"]
    circ_ok = []
    for cid in SPEC["circuits"]:
        c = L["circuit"].get(cid) or {}
        ta, tz = FP.term(L, cid, "A") or {}, FP.term(L, cid, "Z") or {}
        circ_ok.append(bool(c) and c["provider"]["name"] == SPEC["provider"]["name"] and E.val(c.get("status")) == "active"
                       and ta.get("termination_type") == "dcim.site" and tz.get("termination_type") == "dcim.site"
                       and ta.get("xconnect_id") and tz.get("xconnect_id") and ta.get("cable") and tz.get("cable"))
    checks["provider_circuit_demarcation_traceability"] = all(circ_ok)
    mux_ok = []
    for n in ("sim-dwdm-a", "sim-dwdm-b", "sim-remote-dwdm-a", "sim-remote-dwdm-b"):
        fps, rp = E.comp(L, "front_ports", n), E.comp(L, "rear_ports", n).get("LINE") or {}
        mux_ok.append(rp.get("positions") == 4 and all(
            [(E.oid(m["rear_port"]), m["rear_port_position"]) for m in (fps.get(f"SIM-CH-0{k}") or {}).get("rear_ports") or []] == [(rp.get("id"), k)]
            for k in range(1, 5)))
    checks["dwdm_channels_mapped_to_line_positions"] = all(mux_ok)
    checks["optical_transport_traces_pass_channel_and_circuit"] = pa["checks"]["transport_passes_channel_and_circuit"] and \
        pb["checks"]["transport_passes_channel_and_circuit"]
    # ---------------- synthetic measurements
    fx = FP.FIX
    checks["synthetic_measurements_labelled_simulated"] = fx["label"] == "SIMULATED" and fx["expected_range"]["label"] == "SIMULATED" \
        and all(m["label"] == "SIMULATED" for m in fx["measurement_sets"].values()) and all(e["source"] == "SIMULATED_MONITORING" for e in fx["events"])
    checks["expected_neighbour_validation_represented"] = fx["measurement_sets"]["after_remediation"]["lldp_observed"] == FP.expected_neighbour("A") \
        and fx["measurement_sets"]["failure"]["lldp_observed"] != FP.expected_neighbour("A")
    # ---------------- optic scenario
    ver, vn = last("18f-optic-verify-*.json")
    idem, idn = last("18f-optic-idempotency-*.json")
    applies = sorted(p for p in RAW.glob("18f-optic-apply-*.json"))
    first = json.loads(applies[0].read_text(encoding="utf-8")) if applies else {}
    d = L["dev"]["sim-dci-rtr-a"]
    js = W.wf.journals(d["id"])
    trans = [j for j in js if j["comments"].startswith(f"[{W.S['tt']}]")]
    items = {x["name"]: E.val(x.get("status")) for x in L["inventory_items"] if x["device"]["id"] == d["id"]}
    checks["optic_scenario_verify_pass"] = (ver or {}).get("result") == "PASS"
    checks["optic_scenario_idempotency_pass"] = (idem or {}).get("result") == "PASS"
    checks["optic_scenario_transitions_complete"] = len(trans) == sum(1 for s in W.steps() if s.get("check") is None)
    checks["optic_unauthorised_replacement_blocked_0_http"] = any(b.get("status") == E.BLOCKED_BY_POLICY and b.get("http_calls") == 0
                                                                 for b in first.get("policy_blocks", []))
    checks["optic_duplicate_event_deduplicated"] = any(x.get("status") == "DEDUPLICATED" for x in first.get("deduplication", []))
    checks["optic_dci_serviceable_via_path_b_at_failure"] = any(r.get("step") == 1 and r.get("serviceable_via_path_b") is True
                                                               for r in first.get("records", []))
    checks["optic_original_retained_replacement_active"] = items.get(W.S["component"]) == "decommissioning" and items.get(W.S["replacement"]) == "active"
    checks["optic_scenario_closed"] = E.cfv(d, "tt_state") == "closed" and E.cfv(d, "replacement_state") == "return_to_service"
    checks["readiness_restored_all_18f_devices"] = all(E.cfv(L["dev"][n], "readiness_state") == "ready" and E.cfv(L["dev"][n], "health_state") == "healthy"
                                                       for n in SPEC["devices"])
    facts["optic_scenario"] = {"verify": vn, "idempotency": idn, "apply": [p.name for p in applies], "journal_transitions": len(trans),
                               "optics_on_device": items, "policy_blocks": first.get("policy_blocks"), "deduplication": first.get("deduplication"),
                               "questions_at_failure": (first.get("snapshots") or {}).get("questions_at_failure")}
    # ---------------- 18D / 18E still valid (65 checks, in-process, read-only)
    c18d, f18d, _, _ = V.stage18d_checks(L, inv)
    c18e, _ = V.stage18e_checks(L)
    facts["18d_checks_failed"] = [k for k, v in c18d.items() if not v]
    facts["18e_checks_failed"] = [k for k, v in c18e.items() if not v]
    checks[f"18d_checks_still_pass_{sum(c18d.values())}_{len(c18d)}"] = all(c18d.values())
    checks[f"18e_checks_still_pass_{sum(c18e.values())}_{len(c18e)}"] = all(c18e.values())
    # ---------------- invariants
    base = json.loads(sorted((E.PROJECT / "07-testing/raw/stage18d").glob("18d0-P-precheck-*.json"))[0].read_text(encoding="utf-8"))["invariants"]
    pre = json.loads(sorted(RAW.glob("18f-P-precheck-*.json"))[0].read_text(encoding="utf-8"))["invariants"]
    _, b2_sha, b2_name = D.baseline_r2()
    checks["t01_t10_canonical_120_unchanged"] = E.t_ok(inv) and inv["canonical_address_set_sha256"] == base["canonical_address_set_sha256"] and inv["canonical_count"] == 120
    checks["brownfield_unchanged"] = inv["brownfield_sha256"] == base["brownfield_sha256"]
    checks["protected_equals_r2_baseline"] = inv["protected_sha256"] == b2_sha
    checks["preexisting_ips_unchanged_since_18f_precheck"] = inv["preexisting_ips_sha256"] == pre["preexisting_ips_sha256"]
    checks["ip_address_count_unchanged_since_18f_precheck"] = inv["ip_address_count"] == pre["ip_address_count"]
    checks["delete_count_unchanged_291"] = inv["changelog_deletes"] == pre["changelog_deletes"] == 291
    for k in ("fabric_cables", "asns", "underlay_and_loopback_ips", "config_contexts", "oob_console_cables", "power_topology",
              "cooling_topology", "brk_non_mgmt_interfaces", "cisco_dell_device_types", "cisco_dell_templates", "prefixes_semantic"):
        checks[f"protected_{k}_unchanged_since_18f_precheck"] = inv["protected_component_sha256"][k] == pre["protected_component_sha256"][k]
    code = "\n".join((HERE / f).read_text(encoding="utf-8") for f in ("66-stage18f-physical-media-dci.py", "67-stage18f-optic-failure-workflow.py",
                                                                         "stage18f_paths.py"))
    checks["no_device_config_push_code"] = not re.search(r"^\s*(import|from)\s+(netmiko|napalm|scrapli|paramiko|ncclient)", code, re.M)
    # ---------------- Source-of-Truth questions
    q = FP.answer_questions(L)
    facts["questions"] = q
    checks["sot_questions_answered_16"] = len(q) == 16 and all(v and "None" not in v.split(" ")[0] for v in q.values())
    cl_after = E.object_change_count()
    checks["read_only_changelog_unchanged"] = cl_before == cl_after
    ok = all(checks.values())
    for k, v in checks.items():
        out(f"  {'PASS' if v else 'FAIL'}  {k}")
    for k, v in q.items():
        out(f"    Q {k:<30} {v}"[:330])
    result = "PASS" if ok else "FAIL"
    out(f"RESULT: {result}  ({sum(checks.values())}/{len(checks)})")
    payload = {"stage": "18F", "timestamp_utc": stamp, "result": result, "checks": checks, "facts": facts, "invariants": inv,
               "baselines": {"18d0_precheck": "first 18d0-P-precheck", "18f_precheck": sorted(RAW.glob("18f-P-precheck-*.json"))[0].name, "r2": b2_name},
               "changelog": {"object_changes_total_count_before": cl_before, "object_changes_total_count_after": cl_after,
                             "object_changes_delete_count": inv["changelog_deletes"],
                             "change_log_serializer_exclusions_for_detail_only": E.object_type_ids(E.DETAIL_SERIALIZER_EXCLUSIONS)},
               "labels": {"model": "SIMULATED academic Source-of-Truth model, not a production carrier or hyperscale optical design",
                          "monitoring": "SIMULATED_MONITORING", "remediation": "SIMULATED_REMEDIATION",
                          "measurements": "SIMULATED fixture values, never live telemetry"},
               "read_only": True}
    common.write_json(PROC / "stage18f-physical-media-dci-validation.json", {k: payload[k] for k in ("stage", "timestamp_utc", "result", "checks", "facts", "labels")}
                      | {"validated_by": name})
    common.refuse_existing(RAW / f"{name}.json", E.LOGS / f"{name}.txt")
    common.write_json(RAW / f"{name}.json", payload)
    E.LOGS.mkdir(parents=True, exist_ok=True)
    (E.LOGS / f"{name}.txt").write_text("\n".join(E.LOGBUF) + "\n", encoding="utf-8")
    out(f"Evidence: 07-testing/raw/stage18f/{name}.json")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
