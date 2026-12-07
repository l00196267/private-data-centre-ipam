"""
Stage 18I - final validation of the READ-ONLY NetBox <-> Terraform <-> AWS VPC IPAM reconciliation (fail closed).

Proves: Terraform state protected (private backup outside the repository, hash equal to the live state, state not
tracked); drift allowlist tested and material drift still fails; the reconciler only uses read-only methods (guards,
self-test, static check); live reconciliation = MATCH; R01-R06 and boundary B01-B14 PASS offline; AWS, NetBox and the
Terraform-managed resources unchanged (fingerprints equal to the captured fixture, change log, state hash);
post-reconciliation plan 0 add / 0 change / 0 destroy; 18D / 18E / 18F regressions; 18H-B live read-back; offline tests;
docs; secret / confidentiality / attribution scans. No AWS or NetBox write happens in 18I.
Usage: IPAM_STATE_BACKUP_DIR=<private dir outside the repo> python 79-stage18i-hybrid-reconciliation-validation.py
       [--technical-gate]   every technical check, without the ATU / traceability-matrix checks; writes only
                            18i-technical-gate-* evidence (never the processed result). Academic traceability is updated
                            only after this gate passes, then the full validation is run.
"""

import importlib.util
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import hybrid_drift_policy as DP  # noqa: E402
import stage18i_reconcile as R  # noqa: E402

PROJECT = HERE.parent
TF = PROJECT / "terraform"
ROOT = TF / "aws-vpc-ipam"
RAW = PROJECT / "07-testing" / "raw" / "stage18i"
LOGS = PROJECT / "08-evidence" / "logs" / "stage18i"
PROCESSED = PROJECT / "07-testing" / "processed" / "stage18i-hybrid-reconciliation-validation.json"
AWS_PROFILE = "ipam-terraform-process"   # generic local credential_process profile (defined outside the repository)
TF_DIRS = [TF / "modules" / "hybrid-ipam-intent", ROOT]

_spec = importlib.util.spec_from_file_location("recon78", HERE / "78-stage18i-hybrid-reconcile.py")
RC = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(RC)

COMMIT_PATHS = [
    "05-automation/hybrid_drift_policy.py", "05-automation/73-stage18h-plan-analysis.py",
    "05-automation/stage18i_reconcile.py", "05-automation/78-stage18i-hybrid-reconcile.py",
    "05-automation/79-stage18i-hybrid-reconciliation-validation.py", "05-automation/test_stage18i.py",
    "05-automation/config/stage18i-reconciliation-fixture.json",
    "05-automation/52-professional-sot-audit.py", "03-architecture/professional-ipam-gap-analysis.md",
    "07-testing/processed/professional-ipam-audit.json",
    "03-architecture/hybrid-ipam-comparison.md", "03-architecture/stage18h-aws-vpc-ipam.md",
    "03-architecture/atu-learning-outcomes-alignment.md", "09-paper/academic-traceability-matrix.md",
    "terraform/README.md", "terraform/aws-vpc-ipam/README.md", "terraform/aws-vpc-ipam/RUN-TERRAFORM.ps1",
    "terraform/aws-vpc-ipam/outputs.tf",
    "07-testing/processed/stage18i-hybrid-reconciliation-validation.json",
    "07-testing/processed/stage18d-operational-validation.json", "07-testing/processed/stage18e-failure-validation.json",
    "07-testing/processed/stage18f-physical-media-dci-validation.json",
]
EVIDENCE_DIRS = ["07-testing/raw/stage18i", "08-evidence/logs/stage18i", "07-testing/raw/stage18h",
                 "08-evidence/logs/stage18h", "07-testing/raw/stage18d", "07-testing/raw/stage18e",
                 "07-testing/raw/stage18f", "08-evidence/logs/stage18d", "08-evidence/logs/stage18e",
                 "08-evidence/logs/stage18f"]

LOG = []


def out(s=""):
    LOG.append(s)
    print(s)


def sh(cmd, cwd=PROJECT, timeout=900):
    r = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)
    return r.returncode, (r.stdout or "") + (r.stderr or "")


def commit_files():
    """Explicit commit list + new (untracked) evidence files of this checkpoint."""
    files = [p for p in COMMIT_PATHS if (PROJECT / p).exists()]
    _, o = sh(["git", "ls-files", "--others", "--exclude-standard", "--", *EVIDENCE_DIRS])
    files += [x for x in o.splitlines() if x.strip()]
    return sorted(set(files))


# ------------------------------------------------------------------ scans (patterns assembled so this file never matches itself)
SECRET_RX = {
    "aws_access_key_id_value": re.compile(r"\b(AK" r"IA|AS" r"IA)[0-9A-Z]{16}\b"),
    "aws_credential_keyword": re.compile(r"aws_(secret_access" r"_key|access_key" r"_id|session" r"_token)\s*[:=]", re.I),
    "netbox_token_assignment": re.compile(r"NETBOX_" r"TOKEN\s*=\s*\S+"),
    "bearer_token": re.compile(r"Bear" r"er\s+[A-Za-z0-9\-._~+/]{20,}"),
    "password_assignment": re.compile(r"pass" r"word\s*[:=]\s*['\"][^'\"]+['\"]", re.I),
    "private_key_block": re.compile(r"-----BEGIN [A-Z ]*PRIV" r"ATE KEY-----"),
    "aws_env_credential_assignment": re.compile(r"AWS_(ACCESS_KEY" r"_ID|SECRET_ACCESS" r"_KEY|SESSION" r"_TOKEN)\s*=\s*\S{8,}"),
    "client_secret_assignment": re.compile(r"client[_ ]sec" r"ret\s*[:=]\s*\S{8,}", re.I),
    "aws_arn_with_account_id": re.compile(r"arn:aws:[a-z0-9-]+:[a-z0-9-]*:\d{12}:"),
}
CONF_RX = re.compile(r"(w\.amaz" r"on\.com|issues\.amaz" r"on|corp\.amaz" r"on|\.a2" r"z\.com|amazon conf" r"idential|mid" r"way|@amaz" r"on\.)", re.I)
ATTR_RX = re.compile(r"(cla" r"ude|anthr" r"opic|co-auth" r"ored-by|generated (by|with)|ai-gener" r"ated|ai author" r"ed)", re.I)


SCAN_REPORTS = {"07-testing/processed/stage18g-terraform-foundation-validation.json",
                "07-testing/processed/stage18h-a-preflight-plan-validation.json",
                "07-testing/processed/stage18h-b-deployment-validation.json",
                "07-testing/processed/stage18i-hybrid-reconciliation-validation.json"}
SCAN_REPORT_RX = re.compile(r"stage18[ghi]/18[ghi](-[ab])?-(final-validation|technical-gate)-\d{8}T\d{6}Z\.(json|txt)$")


def scan(files):
    env_token = None
    envf = PROJECT / ".env"
    if envf.exists():
        for line in envf.read_text(encoding="utf-8", errors="replace").splitlines():
            if line.startswith("NETBOX_" "TOKEN="):
                env_token = line.split("=", 1)[1].strip() or None
    res = {"files_scanned": len(files), "secrets": [], "netbox_token_value_hits": 0, "confidentiality": [], "attribution": [],
           "content_scan_excluded_scan_reports": sorted(f for f in files if f in SCAN_REPORTS or SCAN_REPORT_RX.search(f))}
    for f in files:
        p = PROJECT / f
        if not p.is_file() or p.stat().st_size > 5_000_000:
            continue
        txt = p.read_text(encoding="utf-8", errors="replace")
        if env_token and env_token in txt:
            res["netbox_token_value_hits"] += 1
        for n, line in enumerate(txt.splitlines(), 1):
            for k, rx in SECRET_RX.items():
                if rx.search(line):
                    res["secrets"].append(f"{f}:{n} [{k}]")           # location only, never the value
            if f in SCAN_REPORTS or SCAN_REPORT_RX.search(f):
                continue                      # scan reports quote earlier findings; they are secret-scanned only
            if CONF_RX.search(line):
                res["confidentiality"].append(f"{f}:{n}")
            if ATTR_RX.search(line):
                res["attribution"].append(f"{f}:{n}")       # location only
    return res


def tf_tests(d):
    code, o = sh(["terraform", "test", "-no-color"], cwd=d)
    m = re.search(r"(Success|Failure)! (\d+) passed, (\d+) failed", o)
    return {"exit": code, "summary": m.group(0) if m else o[-300:], "passed": int(m.group(2)) if m else 0,
            "failed": int(m.group(3)) if m else -1}


def latest(glob, raw=RAW):
    f = sorted(raw.glob(glob))
    return (json.loads(f[-1].read_text(encoding="utf-8")), f[-1].name) if f else (None, None)


def run_py(args, timeout=1800):
    return sh([sys.executable, *args], cwd=HERE, timeout=timeout)


def main():
    gate = "--technical-gate" in sys.argv[1:]
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    checks, det = {}, {}
    out("=" * 100)
    out(f"Stage 18I | hybrid reconciliation and drift detection | final validation | {stamp}")
    out("=" * 100)
    fixture = json.loads((HERE / "config" / "stage18i-reconciliation-fixture.json").read_text(encoding="utf-8"))
    fx = fixture["snapshot"]

    # ---- 18I-0A state protection
    sp = RC.state_protection(stamp, write_evidence=False)
    det["state_protection"] = {k: v for k, v in sp.items() if k != "note"}
    checks["state_backup_outside_repo_hash_match_untracked"] = sp["result"] == "PASS"

    # ---- 18I-0C current audit metadata (the regenerated audit must not present itself as Stage 18A)
    aud = json.loads((PROJECT / "07-testing/processed/professional-ipam-audit.json").read_text(encoding="utf-8"))
    gap_md = (PROJECT / "03-architecture/professional-ipam-gap-analysis.md").read_text(encoding="utf-8")
    base18a = json.loads((PROJECT / "07-testing/processed/professional-ipam-audit-18a-baseline.json").read_text(encoding="utf-8"))
    _, base_dirty = sh(["git", "status", "--porcelain", "--", "07-testing/processed/professional-ipam-audit-18a-baseline.json"])
    det["audit_metadata"] = {k: aud.get(k) for k in ("stage", "current_checkpoint", "audit_origin_stage",
                                                     "current_checkpoint_evidence")}
    checks["audit_current_metadata_not_18a"] = aud.get("audit_origin_stage") == "18A" and \
        aud.get("current_checkpoint") not in (None, "18A") and aud.get("stage") == aud.get("current_checkpoint") and \
        gap_md.splitlines()[0].strip() == "# Professional IPAM / DCIM Source-of-Truth Gap Analysis" and \
        "Audit originated at Stage 18A; current checkpoint:" in gap_md
    checks["audit_18a_baseline_untouched"] = base18a.get("stage") == "18A" and not base_dirty.strip()
    checks["audit_bfc_still_partial"] = (aud.get("bfc") or {}).get("status") == "PARTIAL"

    # ---- 18I-0B drift allowlist
    checks["drift_allowlist_exactly_observed_attributes"] = DP.SEMANTIC_EMPTY_MAP_ATTRIBUTES == {"tags", "allocation_resource_tags"}
    probes = {"null_to_empty_allowlisted": DP.classify_attribute("tags", None, {}, ["no-op"]),
              "empty_to_null_allowlisted": DP.classify_attribute("allocation_resource_tags", {}, None, ["no-op"]),
              "value_removed": DP.classify_attribute("tags", {"Environment": "simulated-lab"}, {}, ["no-op"]),
              "value_added": DP.classify_attribute("tags", {}, {"Unexpected": "value"}, ["no-op"]),
              "cidr": DP.classify_attribute("cidr", "10.100.0.0/20", "10.100.16.0/20", ["no-op"]),
              "region": DP.classify_attribute("locale", "eu-west-1", "eu-west-2", ["no-op"]),
              "tier": DP.classify_attribute("tier", "advanced", "free", ["no-op"]),
              "pool_relationship": DP.classify_attribute("source_ipam_pool_id", "a", "b", ["no-op"]),
              "tag_value": DP.classify_attribute("tags", {"Environment": "simulated-lab"}, {"Environment": "production"}, ["no-op"]),
              "non_allowlisted_null_to_empty": DP.classify_attribute("tags_all", None, {}, ["no-op"]),
              "allowlisted_with_planned_update": DP.classify_attribute("tags", None, {}, ["update"])}
    det["drift_probes"] = probes
    checks["drift_benign_only_for_allowlisted_empty_maps"] = probes["null_to_empty_allowlisted"] == DP.BENIGN and \
        probes["empty_to_null_allowlisted"] == DP.BENIGN and \
        all(v == DP.MATERIAL for k, v in probes.items() if not k.endswith("_allowlisted"))
    hist = [PROJECT / "07-testing/raw/stage18h" / n for n in ("18h-b-postapply-plan-analysis-20261206T093322Z.json",
                                                             "18h-b-postapply-plan-analysis-20261206T093353Z.json")]
    _, tracked_hist = sh(["git", "ls-files", "--", *[str(h.relative_to(PROJECT)).replace("\\", "/") for h in hist]])
    _, dirty_hist = sh(["git", "status", "--porcelain", "--", *[str(h.relative_to(PROJECT)).replace("\\", "/") for h in hist]])
    hj = [json.loads(h.read_text(encoding="utf-8")) for h in hist]
    checks["historical_18h_b_stop_and_pass_preserved"] = len(tracked_hist.split()) == 2 and not dirty_hist.strip() and \
        hj[0]["result"] == "STOP" and hj[1]["result"] == "PASS"

    # ---- 18I-3 read-only: static + guard self-test (fresh live run below records the live guard results)
    src78 = (HERE / "78-stage18i-hybrid-reconcile.py").read_text(encoding="utf-8")
    srcR = (HERE / "stage18i_reconcile.py").read_text(encoding="utf-8")
    checks["static_single_guarded_aws_and_terraform_call_sites"] = src78.count('subprocess.run(["aws"') == 1 and \
        src78.count('subprocess.run(["terraform"') == 1 and "import subprocess" not in srcR and "import requests" not in srcR \
        and not re.search(r"\.(post|patch|put|delete)\(", src78)

    # ---- live reconciliation (fresh)
    code, o = run_py(["78-stage18i-hybrid-reconcile.py", "live", "--profile", AWS_PROFILE], timeout=1200)
    lv, lv_name = latest("18i-live-reconciliation-*.json")
    lp = (lv or {}).get("read_only_proof", {})
    rop, rop_name = latest("18i-readonly-proof-*.json")
    det["live"] = {"evidence": lv_name, "classification": lv and lv["classification"], "fingerprints": lv and lv["fingerprints"],
                   "read_only": lp.get("read_only"), "netbox_methods": lp.get("netbox_methods"),
                   "aws_calls": lp.get("aws_calls"), "terraform_calls": lp.get("terraform_calls"),
                   "out_of_scope_observations": lv and lv["result"]["out_of_scope_observations"]}
    checks["live_reconciliation_fresh_match"] = code == 0 and bool(lv) and lv["timestamp_utc"] >= stamp and \
        lv["classification"] == "MATCH" and lv["result"]["safe_to_continue"] is True and not lv["result"]["differences"]
    checks["live_read_only_proof"] = bool(lp) and lp["read_only"] is True and lp["netbox_write_requests"] == 0 and \
        lp["aws_write_calls"] == 0 and lp["guard_self_test_all_blocked"] and len(lp["guard_self_test"]) >= 20 and \
        lp["aws_observed_sha256_before"] == lp["aws_observed_sha256_after"] and bool(rop) and rop["read_only"] is True
    det["read_only_proof"] = {"evidence": rop_name, "aws_counts_before": lp.get("aws_counts_before"),
                              "aws_counts_after": lp.get("aws_counts_after"), "aws_write_calls": lp.get("aws_write_calls"),
                              "netbox_write_requests": lp.get("netbox_write_requests"),
                              "netbox_changelog": [lp.get("netbox_changelog_before"), lp.get("netbox_changelog_after")]}
    snap = (lv or {}).get("snapshot", {})
    nbs, tfs, aws = snap.get("netbox", {}), snap.get("terraform", {}), snap.get("aws", {})
    ch = (nbs.get("governed_children") or [{}])[0]
    reg = next((p for p in aws.get("pools", []) if p.get("locale")), {})
    top = next((p for p in aws.get("pools", []) if not p.get("source_fp")), {})
    ipam = next((i for i in aws.get("ipams", []) if i.get("project")), {})
    det["live_three_way"] = {
        "netbox": {"parent": (nbs.get("parent") or {}).get("prefix"), "child": ch.get("prefix"), "child_id": ch.get("netbox_id"),
                   "status": ch.get("status"), "aws_sync_state": ch.get("aws_sync_state"),
                   "terraform_managed": ch.get("terraform_managed"), "change_ticket": ch.get("change_ticket")},
        "terraform": sorted(tfs.get("managed", {})),
        "aws": {"tier": ipam.get("tier"), "home_region": ipam.get("home_region"), "top_pool": top.get("provisioned_cidrs"),
                "regional_pool": reg.get("provisioned_cidrs"), "regional_locale": reg.get("locale"),
                "allocation_default_netmask": reg.get("allocation_default_netmask"),
                "project_allocations": [a for p in aws.get("pools", []) for a in p.get("allocations", [])
                                        if a.get("resource_type") != "ipam-pool"],
                "project_vpcs": sum(1 for v in aws.get("vpcs", []) if v.get("project_tagged")),
                "non_project_ipams": aws.get("non_project_ipam_count")}}
    lt = det["live_three_way"]
    checks["live_netbox_parent_and_child"] = lt["netbox"]["parent"] == "10.100.0.0/16" and lt["netbox"]["child"] == "10.100.0.0/20"
    checks["live_terraform_expected_structure"] = lt["terraform"] == sorted(
        ["aws_vpc_ipam.hybrid", "aws_vpc_ipam_pool.top_level", "aws_vpc_ipam_pool.regional",
         "aws_vpc_ipam_pool_cidr.top_level", "aws_vpc_ipam_pool_cidr.regional"])
    checks["live_aws_advanced_eu_west_1_pools_child"] = lt["aws"]["tier"] == "advanced" and \
        lt["aws"]["home_region"] == "eu-west-1" and lt["aws"]["top_pool"] == ["10.100.0.0/20"] and \
        lt["aws"]["regional_pool"] == ["10.100.0.0/20"] and lt["aws"]["regional_locale"] == "eu-west-1"
    checks["live_no_unexpected_project_allocation"] = lt["aws"]["project_allocations"] == [] and lt["aws"]["project_vpcs"] == 0

    # ---- offline fixtures (fresh)
    code, o = run_py(["78-stage18i-hybrid-reconcile.py", "fixtures"])
    fxr, fx_name = latest("18i-fixture-reconciliation-*.json")
    rows = {r["id"]: r for r in (fxr or {}).get("scenarios", []) + (fxr or {}).get("boundary_tests", [])}
    det["fixtures"] = {"evidence": fx_name, "matrix": [{k: r[k] for k in ("id", "expected", "actual", "result")}
                                                       for r in rows.values()]}
    for cid, exp in (("R01", "MATCH"), ("R02", "MISSING_IN_AWS"), ("R03", "MISSING_IN_NETBOX"), ("R04", "OVERLAP"),
                     ("R05", "METADATA_DRIFT"), ("R06", "UNAUTHORIZED_ALLOCATION")):
        checks[f"fixture_{cid}_{exp}"] = code == 0 and rows.get(cid, {}).get("actual") == exp and rows[cid]["result"] == "PASS"
    checks["boundary_tests_all_pass"] = bool(fxr) and len(fxr["boundary_tests"]) == len(R.BOUNDARY) and \
        all(r["result"] == "PASS" for r in fxr["boundary_tests"])
    checks["no_auto_remediation"] = bool(fxr) and all(r["auto_remediation"] is False for r in rows.values())

    # ---- unchanged: AWS, NetBox, Terraform-managed (vs captured fixture + 18H-B baseline + state backup)
    fpx = RC.fingerprints(fx)
    det["unchanged"] = {"fixture_captured_utc": fixture["provenance"]["captured_utc"], "fixture": fpx,
                        "live": lv and lv["fingerprints"]}
    checks["aws_resources_unchanged_since_capture"] = bool(lv) and lv["fingerprints"]["aws_observed_sha256"] == fpx["aws_observed_sha256"]
    checks["netbox_unchanged_since_capture"] = bool(lv) and lv["fingerprints"]["netbox_intent_sha256"] == fpx["netbox_intent_sha256"]
    checks["terraform_managed_unchanged_since_capture"] = bool(lv) and \
        lv["fingerprints"]["terraform_managed_state_sha256"] == fpx["terraform_managed_state_sha256"]
    base_b, base_b_name = latest("18h-b-post-provisioning-baseline-*.json", PROJECT / "07-testing/raw/stage18h")
    sys.path.insert(0, str(HERE))
    import stage18c_engine as E  # noqa: E402
    real = E.nb.session.request
    E.nb.session.request = lambda m, u, *a, **k: (_ for _ in ()).throw(R.PolicyBlocked("netbox", m)) \
        if m.upper() not in R.NETBOX_ALLOWED_METHODS else real(m, u, *a, **k)
    oc0, dels = E.object_change_count(), E.object_change_count(action="delete")
    det["netbox"] = {"changelog_now": oc0, "changelog_18h_b_baseline": base_b and base_b["changelog_total"],
                     "baseline": base_b_name, "deletes": dels}
    checks["netbox_changelog_equals_18h_b_baseline"] = bool(base_b) and oc0 == base_b["changelog_total"]
    checks["netbox_delete_count_unchanged_291"] = dels == 291

    # ---- post-reconciliation Terraform plan (read-only refresh + diff) and drift policy on it
    plan_args = ["plan", "-input=false", "-no-color", "-detailed-exitcode", "-var-file=example.tfvars",
                 f"-var=aws_profile={AWS_PROFILE}", "-out=18i-postreconcile.tfplan"]
    R.terraform_guard(plan_args)
    cp, op = sh(["terraform", *plan_args], cwd=ROOT, timeout=900)
    code, o = run_py(["73-stage18h-plan-analysis.py", "--plan", "18i-postreconcile.tfplan", "--expect", "noop",
                      "--label", "18i-postreconcile-plan-analysis"])
    pn, pn_name = latest("18i-postreconcile-plan-analysis-*.json")
    det["post_reconciliation_plan"] = {"detailed_exitcode": cp, "no_changes_text": "No changes." in op, "evidence": pn_name,
                                       "summary": pn and pn["summary"], "drift": pn and pn["drift"]}
    checks["post_reconciliation_plan_no_changes"] = cp == 0 and "No changes." in op and code == 0 and bool(pn) and \
        pn["result"] == "PASS" and pn["summary"]["adds"] == pn["summary"]["changes"] == pn["summary"]["destroys"] == 0
    checks["post_plan_drift_only_allowlisted_benign"] = bool(pn) and not pn["drift"]["material"] and all(
        set(e["attributes"]) <= DP.SEMANTIC_EMPTY_MAP_ATTRIBUTES for e in pn["drift"]["entries"])
    sp2 = RC.state_protection(stamp, write_evidence=False)
    checks["terraform_state_unchanged_equals_backup"] = sp2["state_sha256"] == sp["state_sha256"] and sp2["hash_match"]

    # ---- 18H-B live read-back still PASS
    code, o = run_py(["75-stage18h-b-aws-readback.py", "--profile", AWS_PROFILE], timeout=900)
    rb, rb_name = latest("18h-b-aws-readback-*.json", PROJECT / "07-testing/raw/stage18h")
    det["aws_readback_18h_b"] = {"evidence": rb_name, "result": rb and rb["result"], "netbox_aws": rb and rb["netbox_aws"]}
    checks["stage18h_b_live_readback_still_pass"] = code == 0 and bool(rb) and rb["result"] == "PASS" and \
        rb["netbox_aws"] == "MATCH" and rb["timestamp_utc"] >= stamp

    # ---- regressions + offline tests
    det["regression"] = {}
    for label, args in (("18d", ["65-stage18de-final-validation.py", "--stage", "18d"]),
                        ("18e", ["65-stage18de-final-validation.py", "--stage", "18e"]),
                        ("18f", ["68-stage18f-final-validation.py"])):
        code, o = run_py(args)
        m = re.search(r"RESULT: (\w+)\s+\((\d+)/(\d+)\)", o)
        det["regression"][label] = {"exit": code, "result": m.group(0) if m else o[-200:]}
        checks[f"regression_{label}_pass"] = bool(m) and m.group(1) == "PASS" and m.group(2) == m.group(3)
    det["offline_tests"] = {}
    for t in ("test_stage18i.py", "test_stage18h.py", "test_stage18g.py", "test_stage18d_semantics.py"):
        code, o = run_py([t])
        det["offline_tests"][t] = o.strip().splitlines()[-1] if o.strip() else ""
        checks[f"offline_{t[:-3]}_pass"] = code == 0 and "PASS" in (o.strip().splitlines() or [""])[-1]
    code, _ = sh(["terraform", "fmt", "-check", "-recursive", "-no-color"], cwd=TF)
    checks["terraform_fmt_check"] = code == 0
    det["terraform"] = {}
    for d in TF_DIRS:
        cv, ov = sh(["terraform", "validate", "-no-color"], cwd=d)
        t1 = tf_tests(d)
        det["terraform"][d.name] = {"validate": ov.strip()[-80:], "test": t1}
        checks[f"{d.name}_validate_and_tests_pass"] = cv == 0 and t1["exit"] == 0 and t1["failed"] == 0 and t1["passed"] > 0
    oc1 = E.object_change_count()
    checks["netbox_unchanged_after_full_validation"] = oc1 == oc0

    # ---- docs
    cmp_doc = (PROJECT / "03-architecture/hybrid-ipam-comparison.md").read_text(encoding="utf-8")
    checks["comparison_doc_matrix_classes_canary"] = all(c in cmp_doc for c in R.CLASSES) and \
        "| Attribute | NetBox intent | Terraform declared | AWS live | Result |" in cmp_doc and \
        "EXTRA_LIVE_VPC_CANARY_RECOMMENDED: NO" in cmp_doc
    if not gate:
        mtx = (PROJECT / "09-paper/academic-traceability-matrix.md").read_text(encoding="utf-8")
        rec = next((l for l in mtx.splitlines() if "| Reconciliation |" in l), "")
        checks["matrix_reconciliation_implemented"] = rec.rstrip().endswith("IMPLEMENTED |")
        atu = (PROJECT / "03-architecture/atu-learning-outcomes-alignment.md").read_text(encoding="utf-8")
        checks["atu_alignment_reconciliation_implemented"] = "Stage 18I" in atu and "drift" in atu.lower()

    # ---- scans
    files = commit_files()
    sc = scan(files)
    det["scans"] = sc
    bdir = os.environ.get("IPAM_STATE_BACKUP_DIR") or ""
    tokens = [t for t in {str(Path(bdir).resolve()), Path(bdir).name, bdir} if bdir and len(t) > 4]
    leak = [f for f in files if (PROJECT / f).is_file() and any(t.lower() in (PROJECT / f).read_text(
        encoding="utf-8", errors="replace").lower() for t in tokens)]   # backup location must never be published
    det["backup_location_leaks"] = len(leak)
    checks["secret_scan_clean"] = not sc["secrets"] and sc["netbox_token_value_hits"] == 0
    checks["confidentiality_scan_clean"] = not sc["confidentiality"]
    checks["attribution_scan_clean"] = not sc["attribution"]
    checks["no_state_or_plan_or_backup_in_commit_list"] = not [f for f in files if re.search(
        r"(\.tfstate|\.tfplan|/\.terraform/|\.env$)", f)] and not leak
    det["commit_files"] = files

    for k, v in checks.items():
        out(f"  {'PASS' if v else 'FAIL'}  {k}")
    for k in ("audit_metadata", "state_protection", "live", "live_three_way", "fixtures", "unchanged", "netbox", "post_reconciliation_plan",
              "aws_readback_18h_b"):
        out(f"{k}: {json.dumps(det[k], default=str)[:1500]}")
    for k, v in det["regression"].items():
        out(f"regression {k}: {v['result']}")
    out(f"scans: files={sc['files_scanned']} secrets={len(sc['secrets'])} token_value_hits={sc['netbox_token_value_hits']} "
        f"confidentiality={len(sc['confidentiality'])} attribution={len(sc['attribution'])}")
    for x in sc["secrets"] + sc["confidentiality"] + sc["attribution"]:
        out(f"    {x}")
    passed = sum(1 for v in checks.values() if v)
    result = "PASS" if passed == len(checks) else "FAIL"
    out(f"RESULT: {result}  ({passed}/{len(checks)})")
    RAW.mkdir(parents=True, exist_ok=True)
    LOGS.mkdir(parents=True, exist_ok=True)
    name = f"18i-{'technical-gate' if gate else 'final-validation'}-{stamp}"
    ev = {"stage": "18I", "mode": "technical-gate" if gate else "final", "timestamp_utc": stamp, "result": result,
          "checks_passed": f"{passed}/{len(checks)}", "checks": checks, "details": det}
    payload = json.dumps(ev, indent=2, sort_keys=True, default=str) + "\n"
    (RAW / f"{name}.json").write_text(payload, encoding="utf-8")
    (LOGS / f"{name}.txt").write_text("\n".join(LOG) + "\n", encoding="utf-8")
    if not gate:
        PROCESSED.write_text(payload, encoding="utf-8")
    out(f"Evidence: 07-testing/raw/stage18i/{name}.json")
    sys.exit(0 if result == "PASS" else 1)


if __name__ == "__main__":
    main()
