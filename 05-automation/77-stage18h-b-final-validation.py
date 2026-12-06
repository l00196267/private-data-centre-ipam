"""
Stage 18H-B - final validation of the AWS VPC IPAM deployment (fail closed). Read-only against AWS (get/describe, plan
refresh) and NetBox (GET); the post-apply `terraform plan` is a read-only refresh + diff, never an apply.

Proves: 18H-A closed (commit + PASS evidence); apply evidence; live AWS read-back (IPAM advanced, eu-west-1, private scope,
top pool = 10.100.0.0/20, regional pool eu-west-1 sourced from it, academic tags, 0 VPC); NetBox <-> AWS bounded MATCH;
post-apply plan no-op (0 add / change / destroy) - fresh; NetBox lifecycle metadata (synced, terraform_managed, CHG-18H-B),
first metadata apply 1 write, second 0, equal to the post-provisioning baseline, deletes 291; intent deterministic
(aws_state provisioned); Terraform fmt / validate / test; cost re-check; 18D/18E/18F regressions; 18G/18H offline tests;
audit BFC PARTIAL; docs; secret / confidentiality / attribution scans.
Usage: python 77-stage18h-b-final-validation.py
"""

import hashlib
import json
import platform
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parent
TF = PROJECT / "terraform"
ROOT = TF / "aws-vpc-ipam"
RAW = PROJECT / "07-testing" / "raw" / "stage18h"
LOGS = PROJECT / "08-evidence" / "logs" / "stage18h"
PROCESSED = PROJECT / "07-testing" / "processed" / "stage18h-b-deployment-validation.json"
TF_DIRS = [TF / "modules" / "hybrid-ipam-intent", ROOT]
AWS_PROFILE = "ipam-terraform-process"   # generic local credential_process profile (defined outside the repository)
CHILD, PARENT = "10.100.0.0/20", "10.100.0.0/16"

COMMIT_PATHS = [
    "05-automation/52-professional-sot-audit.py", "03-architecture/professional-ipam-gap-analysis.md",
    "07-testing/processed/professional-ipam-audit.json",
    "05-automation/69-stage18g-hybrid-intent-export.py", "05-automation/config/stage18g-hybrid-intent.yaml",
    "05-automation/config/authorised-baseline-changes.json",
    "05-automation/71-stage18h-aws-preflight.py", "05-automation/73-stage18h-plan-analysis.py",
    "05-automation/75-stage18h-b-aws-readback.py", "05-automation/76-stage18h-b-netbox-provisioned.py",
    "05-automation/77-stage18h-b-final-validation.py", "05-automation/test_stage18h.py",
    "terraform/intent/hybrid-ipam-intent.json", "terraform/aws-vpc-ipam/README.md", "terraform/README.md",
    "terraform/aws-vpc-ipam/main.tf", "terraform/aws-vpc-ipam/RUN-TERRAFORM.ps1",
    "03-architecture/stage18h-aws-vpc-ipam.md", "09-paper/academic-traceability-matrix.md",
    "03-architecture/atu-learning-outcomes-alignment.md",
    "07-testing/processed/stage18h-b-deployment-validation.json",
    "07-testing/processed/stage18d-operational-validation.json", "07-testing/processed/stage18e-failure-validation.json",
    "07-testing/processed/stage18f-physical-media-dci-validation.json",
]
EVIDENCE_DIRS = ["07-testing/raw/stage18h", "08-evidence/logs/stage18h", "07-testing/raw/stage18d", "07-testing/raw/stage18e",
                 "07-testing/raw/stage18f", "08-evidence/logs/stage18d", "08-evidence/logs/stage18e", "08-evidence/logs/stage18f"]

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
                "07-testing/processed/stage18h-b-deployment-validation.json"}
SCAN_REPORT_RX = re.compile(r"stage18[gh]/18[gh](-[ab])?-final-validation-\d{8}T\d{6}Z\.(json|txt)$")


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


def latest(glob):
    f = sorted(RAW.glob(glob))
    return (json.loads(f[-1].read_text(encoding="utf-8")), f[-1].name) if f else (None, None)


def run_py(args, timeout=1800):
    return sh([sys.executable, *args], cwd=HERE, timeout=timeout)


def main():
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    checks, det = {}, {}
    out("=" * 100)
    out(f"Stage 18H-B | AWS VPC IPAM deployment and validation | final validation | {stamp}")
    out("=" * 100)

    # ---- 18H-A closed
    _, lg = sh(["git", "log", "--format=%H %s", "-n", "30"])
    a_commit = next((l.split()[0] for l in lg.splitlines() if "IPAM checkpoint 18H-A - AWS VPC IPAM preflight and allocation plan" in l), None)
    a_val, a_name = latest("18h-a-final-validation-*.json")
    det["stage18h_a"] = {"commit": a_commit, "final_validation": a_name, "result": a_val and a_val["checks_passed"]}
    checks["stage18h_a_closed_commit_and_pass"] = bool(a_commit) and bool(a_val) and a_val["result"] == "PASS"

    # ---- toolchain / hygiene
    _, tv = sh(["terraform", "version", "-json"])
    tvj = json.loads(tv[tv.index("{"):]) if "{" in tv else {}
    lock = (ROOT / ".terraform.lock.hcl").read_text(encoding="utf-8")
    lv = re.search(r'version\s*=\s*"([^"]+)"', lock)
    det["toolchain"] = {"terraform": tvj.get("terraform_version"), "aws_provider_resolved": lv.group(1) if lv else None,
                        "python": platform.python_version()}
    checks["aws_provider_unchanged_5_100_0"] = bool(lv) and lv.group(1) == "5.100.0"
    _, ign = sh(["git", "check-ignore", "terraform/aws-vpc-ipam/terraform.tfstate", "terraform/aws-vpc-ipam/terraform.tfstate.backup",
                 "terraform/aws-vpc-ipam/18h-b-preapply.tfplan", "terraform/aws-vpc-ipam/18h-b-postapply.tfplan",
                 "terraform/aws-vpc-ipam/.terraform/x"])
    _, tracked = sh(["git", "ls-files", "--", "terraform"])
    checks["state_plans_cache_ignored_and_untracked"] = len(ign.split()) == 5 and not re.search(r"(tfstate|tfplan|/\.terraform/)", tracked)

    # ---- apply evidence
    ap, ap_name = latest("18h-b-apply-*.json")
    pre, pre_name = latest("18h-b-preapply-plan-analysis-*.json")
    det["apply"] = {"evidence": ap_name, "summary": ap and ap.get("summary"), "preapply_plan": pre_name,
                    "preapply_plan_summary": pre and pre.get("summary")}
    checks["preapply_plan_pass_matches_approved"] = bool(pre) and pre["result"] == "PASS" and \
        pre["checks"].get("matches_approved_18h_a_plan") is True and pre["summary"]["adds"] == 5 and pre["planned_vpc_count"] == 0
    checks["apply_exact_saved_plan_5_added"] = bool(ap) and ap.get("result") == "PASS" and ap.get("summary") == \
        {"added": 5, "changed": 0, "destroyed": 0} and ap.get("applied_plan") == "18h-b-preapply.tfplan"

    # ---- live AWS read-back + NetBox <-> AWS bounded comparison (fresh)
    code, o = run_py(["75-stage18h-b-aws-readback.py", "--profile", AWS_PROFILE], timeout=900)
    rb, rb_name = latest("18h-b-aws-readback-*.json")
    det["aws_readback"] = {"evidence": rb_name, "netbox_aws": rb and rb["netbox_aws"], "live": rb and rb["live"]}
    checks["aws_readback_fresh_pass"] = code == 0 and bool(rb) and rb["result"] == "PASS" and rb["timestamp_utc"] >= stamp
    checks["netbox_aws_bounded_match"] = bool(rb) and rb["netbox_aws"] == "MATCH"
    lv_ = (rb or {}).get("live", {})
    checks["live_ipam_advanced_eu_west_1"] = lv_.get("ipam", {}).get("tier") == "advanced" and \
        lv_.get("ipam", {}).get("home_region") == "eu-west-1"
    checks["live_top_pool_is_child_regional_eu_west_1"] = lv_.get("top_level_pool", {}).get("provisioned_cidrs") == [CHILD] and \
        lv_.get("regional_pool", {}).get("locale") == "eu-west-1" and PARENT not in json.dumps(lv_.get("top_level_pool", {}))
    checks["live_zero_vpc"] = lv_.get("project_vpcs") == 0

    # ---- Terraform idempotency (fresh post-apply plan, read-only refresh)
    cp, op = sh(["terraform", "plan", "-input=false", "-no-color", "-detailed-exitcode", "-var-file=example.tfvars",
                 f"-var=aws_profile={AWS_PROFILE}", "-out=18h-b-postapply.tfplan"], cwd=ROOT, timeout=900)
    code, o = run_py(["73-stage18h-plan-analysis.py", "--plan", "18h-b-postapply.tfplan", "--expect", "noop",
                      "--label", "18h-b-postapply-plan-analysis"])
    pn, pn_name = latest("18h-b-postapply-plan-analysis-*.json")
    det["post_apply_plan"] = {"detailed_exitcode": cp, "no_changes_text": "No changes." in op, "evidence": pn_name,
                              "summary": pn and pn["summary"]}
    checks["post_apply_plan_no_changes"] = cp == 0 and "No changes." in op and code == 0 and bool(pn) and \
        pn["result"] == "PASS" and pn["summary"]["adds"] == pn["summary"]["changes"] == pn["summary"]["destroys"] == 0

    # ---- NetBox lifecycle metadata (GET only)
    sys.path.insert(0, str(HERE))
    import stage18c_engine as E  # noqa: E402
    real = E.nb.session.request
    E.nb.session.request = lambda m, u, *a, **k: (_ for _ in ()).throw(RuntimeError(f"{m} refused")) \
        if m.upper() not in ("GET", "HEAD", "OPTIONS") else real(m, u, *a, **k)
    nap, nap_name = latest("18h-b-netbox-provisioned-apply-*.json")
    nid, nid_name = latest("18h-b-netbox-provisioned-idempotency-*.json")
    base, base_name = latest("18h-b-post-provisioning-baseline-*.json")
    child = E.get("ipam/prefixes/", prefix=CHILD, vrf_id="null")["results"]
    c0 = child[0] if len(child) == 1 else {}
    cf = c0.get("custom_fields") or {}
    oc, dels = E.object_change_count(), E.object_change_count(action="delete")
    det["netbox"] = {"child_id": c0.get("id"), "status": (c0.get("status") or {}).get("value"),
                     "aws_sync_state": (cf.get("aws_sync_state") or {}).get("value"), "terraform_managed": cf.get("terraform_managed"),
                     "change_ticket": cf.get("change_ticket"), "metadata_apply": nap_name, "metadata_apply_writes": nap and nap["writes"],
                     "idempotency": nid_name, "idempotency_writes": nid and nid["writes"], "baseline": base_name,
                     "object_changes_now": oc, "object_changes_baseline": base and base["changelog_total"], "deletes": dels}
    checks["netbox_child_unique_reserved_id_90"] = len(child) == 1 and c0.get("id") == 90 and \
        (c0.get("status") or {}).get("value") == "reserved" and c0.get("prefix") == CHILD
    checks["netbox_lifecycle_provisioned"] = (cf.get("aws_sync_state") or {}).get("value") == "synced" and \
        cf.get("terraform_managed") is True and cf.get("change_ticket") == "CHG-18H-B-AWS-IPAM-PROVISIONED"
    checks["netbox_metadata_first_apply_one_write"] = bool(nap) and nap["result"] == "PASS" and nap["writes"] == 1
    checks["netbox_metadata_second_apply_zero_writes"] = bool(nid) and nid["result"] == "PASS" and nid["writes"] == 0
    checks["netbox_equals_post_provisioning_baseline"] = bool(base) and oc == base["changelog_total"]
    checks["netbox_delete_count_unchanged_291"] = dels == 291

    # ---- intent (deterministic, provisioned)
    shas = []
    for _ in (1, 2):
        code, o = run_py(["69-stage18g-hybrid-intent-export.py", "--check", "--evidence-stage", "18h"])
        m = re.search(r"intent sha256\s*:\s*([0-9a-f]{64})", o)
        shas.append((code, m.group(1) if m else None, "RESULT: PASS" in o))
    file_sha = hashlib.sha256((TF / "intent" / "hybrid-ipam-intent.json").read_bytes()).hexdigest()
    intent = json.loads((TF / "intent" / "hybrid-ipam-intent.json").read_text(encoding="utf-8"))
    al = intent["aws_allocation"]
    det["intent"] = {"sha256": file_sha, "runs": [s for _, s, _ in shas], "aws_state": al.get("aws_state"),
                     "netbox_state": al.get("netbox_state"), "child": al["cidr"], "parent": intent["hybrid_parent"]["prefix"],
                     "previous_18h_a_sha256": "a3a55ebd9a93fad2ec85f11fc31ddca73f2aaad9e6638febe24d6af738e53541"}
    checks["intent_deterministic"] = all(c == 0 and p for c, _, p in shas) and shas[0][1] == shas[1][1] == file_sha
    checks["intent_reserved_and_provisioned"] = al.get("netbox_state") == "reserved" and al.get("aws_state") == "provisioned" \
        and al["cidr"] == CHILD and intent["hybrid_parent"]["prefix"] == PARENT

    # ---- terraform static checks
    code, _ = sh(["terraform", "fmt", "-check", "-recursive", "-no-color"], cwd=TF)
    checks["terraform_fmt_check"] = code == 0
    det["terraform"] = {}
    for d in TF_DIRS:
        cv, ov = sh(["terraform", "validate", "-no-color"], cwd=d)
        t1 = tf_tests(d)
        det["terraform"][d.name] = {"validate": ov.strip()[-80:], "test": t1}
        checks[f"{d.name}_validate_and_tests_pass"] = cv == 0 and t1["exit"] == 0 and t1["failed"] == 0 and t1["passed"] > 0

    # ---- cost re-check (post-apply, read-only)
    code, o = run_py(["71-stage18h-aws-preflight.py", "--profile", AWS_PROFILE, "--label", "18h-b-final-validation",
                      "--phase", "post-apply"], timeout=900)
    pa, pa_name = latest("18h-aws-preflight-*.json")
    prea = next((json.loads(f.read_text(encoding="utf-8")) for f in sorted(RAW.glob("18h-aws-preflight-*.json"))
                 if json.loads(f.read_text(encoding="utf-8")).get("label") == "18h-b-pre-apply"), {})
    det["cost"] = {"pre_apply_basis": (prea.get("cost") or {}).get("billable_active_ip_basis"),
                   "post_apply": pa and pa["cost"], "evidence": pa_name,
                   "discovery": pa and {k: pa["discovery"].get(k) for k in ("vpc_count", "project_ipam_count", "non_project_ipam_count",
                                                                            "project_ipam_pool_cidrs", "active_private_ipv4_count")}}
    checks["post_apply_preflight_pass"] = code == 0 and bool(pa) and pa["result"] == "PASS" and pa.get("phase") == "post-apply"
    checks["no_extra_aws_vpc"] = bool(pa) and bool(prea) and pa["discovery"]["vpc_count"] == prea["discovery"]["vpc_count"]

    # ---- regressions + offline tests
    det["regression"] = {}
    for label, args in (("18d", ["65-stage18de-final-validation.py", "--stage", "18d"]),
                        ("18e", ["65-stage18de-final-validation.py", "--stage", "18e"]),
                        ("18f", ["68-stage18f-final-validation.py"])):
        code, o = run_py(args)
        m = re.search(r"RESULT: (\w+)\s+\((\d+)/(\d+)\)", o)
        det["regression"][label] = {"exit": code, "result": m.group(0) if m else o[-200:]}
        checks[f"regression_{label}_pass"] = bool(m) and m.group(1) == "PASS" and m.group(2) == m.group(3)
    for t in ("test_stage18g.py", "test_stage18h.py", "test_stage18d_semantics.py"):
        code, o = run_py([t])
        checks[f"offline_{t[:-3]}_pass"] = code == 0 and "PASS" in o.strip().splitlines()[-1]
    checks["netbox_unchanged_after_regressions"] = E.object_change_count() == oc

    # ---- audit / docs
    aud = json.loads((PROJECT / "07-testing/processed/professional-ipam-audit.json").read_text(encoding="utf-8"))
    checks["bfc_current_classification_partial"] = aud.get("bfc", {}).get("status") == "PARTIAL" and \
        "brick-based Clos" in aud.get("bfc", {}).get("public_project_abstraction", "")
    doc = (PROJECT / "03-architecture/stage18h-aws-vpc-ipam.md").read_text(encoding="utf-8")
    checks["stage18h_doc_b_section"] = "Stage 18H-B" in doc and \
        "No application workloads or virtual machines are part of this artifact." in doc
    mtx = (PROJECT / "09-paper/academic-traceability-matrix.md").read_text(encoding="utf-8")
    row = next((l for l in mtx.splitlines() if "Central cloud IP governance" in l), "")
    rec = next((l for l in mtx.splitlines() if "| Reconciliation |" in l), "")
    checks["matrix_aws_ipam_implemented_reconciliation_planned"] = row.rstrip().endswith("IMPLEMENTED |") and \
        rec.rstrip().endswith("PLANNED |")

    # ---- scans
    files = commit_files()
    sc = scan(files)
    det["scans"] = sc
    checks["secret_scan_clean"] = not sc["secrets"] and sc["netbox_token_value_hits"] == 0
    checks["confidentiality_scan_clean"] = not sc["confidentiality"]
    checks["attribution_scan_clean"] = not sc["attribution"]
    det["commit_files"] = files

    for k, v in checks.items():
        out(f"  {'PASS' if v else 'FAIL'}  {k}")
    for k in ("stage18h_a", "apply", "post_apply_plan", "netbox", "intent", "cost"):
        out(f"{k}: {json.dumps(det[k], default=str)}")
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
    name = f"18h-b-final-validation-{stamp}"
    ev = {"stage": "18H-B", "timestamp_utc": stamp, "result": result, "checks_passed": f"{passed}/{len(checks)}",
          "checks": checks, "details": det}
    payload = json.dumps(ev, indent=2, sort_keys=True, default=str) + "\n"
    (RAW / f"{name}.json").write_text(payload, encoding="utf-8")
    (LOGS / f"{name}.txt").write_text("\n".join(LOG) + "\n", encoding="utf-8")
    PROCESSED.write_text(payload, encoding="utf-8")
    out(f"Evidence: 07-testing/raw/stage18h/{name}.json")
    sys.exit(0 if result == "PASS" else 1)


if __name__ == "__main__":
    main()
