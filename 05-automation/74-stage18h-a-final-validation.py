"""
Stage 18H-A - final validation: AWS read-only preflight, authoritative NetBox reservation, real Terraform plan.
NO terraform apply and NO AWS write: AWS is only read (describe/get) and the saved plan is analysed locally.

Checks: provider unchanged; plan/state/tfvars/cache git-ignored; intent export --check twice (deterministic, represents
the NetBox reservation); fmt / init / validate / test twice; real plan policy (ADD-only, no destroy/modify/unexpected,
VPC <= 1); NetBox first apply 1 write, second apply 0, equal to the post-reservation baseline, deletes 291; 18D/18E/18F
regressions; AWS re-discovery equal to the first preflight (AWS writes = 0); docs, BFC classification; scans.
Usage: python 74-stage18h-a-final-validation.py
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
RAW = PROJECT / "07-testing" / "raw" / "stage18h"
LOGS = PROJECT / "08-evidence" / "logs" / "stage18h"
PROCESSED = PROJECT / "07-testing" / "processed" / "stage18h-a-preflight-plan-validation.json"
TF_DIRS = [TF / "modules" / "hybrid-ipam-intent", TF / "aws-vpc-ipam"]
AWS_PROFILE = "ipam-terraform-process"   # generic local credential_process profile (defined outside the repository)

COMMIT_PATHS = [
    # BFC classification (current interpretation; historical 18A evidence unchanged) + audit outputs
    "05-automation/52-professional-sot-audit.py", "03-architecture/professional-ipam-gap-analysis.md",
    "07-testing/processed/professional-ipam-audit.json",
    # 18H-A automation
    "05-automation/71-stage18h-aws-preflight.py", "05-automation/72-stage18h-netbox-reservation.py",
    "05-automation/73-stage18h-plan-analysis.py", "05-automation/74-stage18h-a-final-validation.py",
    "05-automation/test_stage18h.py", "05-automation/test_stage18g.py",
    "05-automation/69-stage18g-hybrid-intent-export.py", "05-automation/config/stage18g-hybrid-intent.yaml",
    "05-automation/config/authorised-baseline-changes.json", "05-automation/stage18d_engine.py",
    # Terraform
    "terraform/intent/hybrid-ipam-intent.json", "terraform/intent/hybrid-ipam-intent.schema.json",
    "terraform/modules/hybrid-ipam-intent/variables.tf", "terraform/modules/hybrid-ipam-intent/outputs.tf",
    "terraform/modules/hybrid-ipam-intent/tests/intent_contract.tftest.hcl",
    "terraform/aws-vpc-ipam/intent.tf", "terraform/aws-vpc-ipam/providers.tf", "terraform/aws-vpc-ipam/variables.tf",
    "terraform/aws-vpc-ipam/main.tf", "terraform/aws-vpc-ipam/example.tfvars", "terraform/aws-vpc-ipam/README.md",
    "terraform/aws-vpc-ipam/RUN-TERRAFORM.ps1", "terraform/aws-vpc-ipam/tests/root_contract.tftest.hcl", "terraform/README.md",
    # docs
    "03-architecture/stage18h-aws-vpc-ipam.md", "03-architecture/stage18g-terraform-foundation.md",
    "03-architecture/stage18b-before-after.md",
    "09-paper/academic-traceability-matrix.md", "03-architecture/atu-learning-outcomes-alignment.md",
    "07-testing/processed/stage18h-a-preflight-plan-validation.json",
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
                "07-testing/processed/stage18h-a-preflight-plan-validation.json"}
SCAN_REPORT_RX = re.compile(r"stage18[gh]/18[gh](-a)?-final-validation-\d{8}T\d{6}Z\.(json|txt)$")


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


def main():
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    checks, det = {}, {}
    out("=" * 100)
    out(f"Stage 18H-A | AWS VPC IPAM preflight + NetBox reservation + real plan | final validation | {stamp}")
    out("=" * 100)

    # ---- toolchain
    _, tv = sh(["terraform", "version", "-json"])
    tvj = json.loads(tv[tv.index("{"):]) if "{" in tv else {}
    _, av = sh(["aws", "--version"])
    lock = (TF / "aws-vpc-ipam" / ".terraform.lock.hcl").read_text(encoding="utf-8")
    lv = re.search(r'version\s*=\s*"([^"]+)"', lock)
    lc = re.search(r'constraints\s*=\s*"([^"]+)"', lock)
    det["toolchain"] = {"terraform": tvj.get("terraform_version"), "aws_provider_constraint": lc.group(1) if lc else None,
                        "aws_provider_resolved": lv.group(1) if lv else None, "aws_cli": av.split()[0] if av else None,
                        "python": platform.python_version()}
    checks["aws_provider_unchanged_5_100_0"] = bool(lv) and lv.group(1) == "5.100.0" and bool(lc) and lc.group(1) == "~> 5.60"

    # ---- hygiene: plan binary, state, tfvars, cache never trackable
    _, ign = sh(["git", "check-ignore", "terraform/aws-vpc-ipam/18h-a.tfplan", "terraform/aws-vpc-ipam/terraform.tfstate",
                 "terraform/aws-vpc-ipam/terraform.tfstate.backup", "terraform/aws-vpc-ipam/.terraform/x", "terraform/x.tfvars"])
    checks["plan_state_tfvars_cache_git_ignored"] = len(ign.split()) == 5
    checks["no_state_file_exists"] = not [p for d in TF_DIRS for p in d.glob("*.tfstate*")]

    # ---- intent (exporter --check twice, GET only)
    shas = []
    for _ in (1, 2):
        code, o = sh([sys.executable, str(HERE / "69-stage18g-hybrid-intent-export.py"), "--check", "--evidence-stage", "18h"])
        m = re.search(r"intent sha256\s*:\s*([0-9a-f]{64})", o)
        shas.append((code, m.group(1) if m else None, "RESULT: PASS" in o))
    file_sha = hashlib.sha256((TF / "intent" / "hybrid-ipam-intent.json").read_bytes()).hexdigest()
    intent = json.loads((TF / "intent" / "hybrid-ipam-intent.json").read_text(encoding="utf-8"))
    al = intent["aws_allocation"]
    det["intent"] = {"sha256": file_sha, "export_runs": [{"exit": c, "sha256": s, "pass": p} for c, s, p in shas],
                     "hybrid_parent": intent["hybrid_parent"]["prefix"], "aws_reserved_child": al["cidr"],
                     "netbox_id": al.get("netbox_id"), "netbox_state": al.get("netbox_state"), "aws_state": al.get("aws_state"),
                     "region": al["region"], "contract": intent["contract"], "checks": intent["validation"]["checks_total"]}
    checks["exporter_check_pass_twice"] = all(c == 0 and p for c, _, p in shas)
    checks["intent_deterministic_same_sha256"] = shas[0][1] == shas[1][1] == file_sha
    checks["intent_represents_netbox_reservation"] = (al.get("recorded_in_netbox") is True and al.get("netbox_state") == "reserved"
                                                      and al.get("aws_state") == "not_provisioned" and al["cidr"] == "10.100.0.0/20"
                                                      and intent["hybrid_parent"]["prefix"] == "10.100.0.0/16")
    checks["contract_version_unchanged_v1"] = intent["contract"] == "hybrid-ipam-intent/v1" and intent["schema_version"] == 1

    # ---- terraform
    code, o = sh(["terraform", "fmt", "-check", "-recursive", "-no-color"], cwd=TF)
    checks["terraform_fmt_check"] = code == 0
    det["terraform"] = {}
    for d in TF_DIRS:
        key = d.name
        ci, _ = sh(["terraform", "init", "-input=false", "-no-color", "-lockfile=readonly"], cwd=d)
        cv, ov = sh(["terraform", "validate", "-no-color"], cwd=d)
        t1, t2 = tf_tests(d), tf_tests(d)
        det["terraform"][key] = {"init_exit": ci, "validate": ov.strip()[-120:], "test_run_1": t1, "test_run_2": t2}
        checks[f"{key}_init_validate_ok"] = ci == 0 and cv == 0 and "Success" in ov
        checks[f"{key}_tests_pass_repeatable"] = (t1["exit"] == 0 and t1["failed"] == 0 and t1["passed"] > 0
                                                  and (t1["passed"], t1["failed"]) == (t2["passed"], t2["failed"]))

    # ---- real plan (re-analysed offline from the saved plan; no AWS call)
    code, o = sh([sys.executable, str(HERE / "73-stage18h-plan-analysis.py")])
    pa, pa_name = latest("18h-a-plan-analysis-*.json")
    det["plan"] = {"evidence": pa_name, **({k: pa[k] for k in ("summary", "resource_types", "planned_vpc_count",
                                                                "unexpected_resource_types", "checks")} if pa else {})}
    checks["real_plan_policy_pass"] = code == 0 and bool(pa) and pa["result"] == "PASS"

    # ---- NetBox: approved post-reservation baseline (GET only)
    sys.path.insert(0, str(HERE))
    import stage18c_engine as E  # noqa: E402
    real = E.nb.session.request
    E.nb.session.request = lambda m, u, *a, **k: (_ for _ in ()).throw(RuntimeError(f"{m} refused")) \
        if m.upper() not in ("GET", "HEAD", "OPTIONS") else real(m, u, *a, **k)
    base, base_name = latest("18h-a-post-reservation-baseline-*.json")
    apply_ev, apply_name = latest("18h-a-reservation-apply-*.json")
    idem_ev, idem_name = latest("18h-a-reservation-idempotency-*.json")
    oc, dels = E.object_change_count(), E.object_change_count(action="delete")
    child = E.get("ipam/prefixes/", prefix="10.100.0.0/20", vrf_id="null")["results"]
    c0 = child[0] if len(child) == 1 else {}
    det["netbox"] = {"post_reservation_baseline": base_name, "object_changes_now": oc, "object_changes_baseline": base and base["changelog_total"],
                     "deletes_now": dels, "prefixes_now": E.count("ipam/prefixes/"), "prefixes_baseline": base and base["prefix_count"],
                     "apply_evidence": apply_name, "apply_writes": apply_ev and apply_ev["writes"],
                     "idempotency_evidence": idem_name, "idempotency_writes": idem_ev and idem_ev["writes"],
                     "child": {k: c0.get(k) for k in ("id", "prefix")} if c0 else None}
    checks["first_apply_exactly_one_write"] = bool(apply_ev) and apply_ev["writes"] == 1 and apply_ev["result"] == "PASS"
    checks["second_apply_zero_writes"] = bool(idem_ev) and idem_ev["writes"] == 0 and idem_ev["result"] == "PASS"
    checks["netbox_child_reserved_hybrid_chg"] = bool(c0) and c0["status"]["value"] == "reserved" and \
        (c0.get("role") or {}).get("slug") == "hybrid" and c0.get("vrf") is None and \
        (c0.get("custom_fields") or {}).get("change_ticket") == "CHG-18H-A-AWS-IPAM-RESERVATION" and \
        ((c0.get("custom_fields") or {}).get("aws_sync_state") or {}).get("value") == "pending" and         ((c0.get("custom_fields") or {}).get("environment") or {}).get("value") == "simulated_lab" and         (c0.get("owner") or {}).get("name") == "Network Engineering" and len(child) == 1
    checks["netbox_equals_post_reservation_baseline"] = bool(base) and oc == base["changelog_total"] and \
        det["netbox"]["prefixes_now"] == base["prefix_count"]
    checks["netbox_delete_count_unchanged_291"] = dels == 291
    checks["post_reservation_baseline_consistent"] = bool(base) and base["changelog_deletes"] == 291 and         [a["id"] for a in base["authorised_additions"]] == [c0.get("id")] and base["approved_change"] == "CHG-18H-A-AWS-IPAM-RESERVATION"

    # ---- regressions
    det["regression"] = {}
    for label, cmd in (("18d", [sys.executable, "65-stage18de-final-validation.py", "--stage", "18d"]),
                       ("18e", [sys.executable, "65-stage18de-final-validation.py", "--stage", "18e"]),
                       ("18f", [sys.executable, "68-stage18f-final-validation.py"])):
        code, o = sh(cmd, cwd=HERE, timeout=1800)
        m = re.search(r"RESULT: (\w+)\s+\((\d+)/(\d+)\)", o)
        ev = re.search(r"Evidence: (\S+)", o)
        det["regression"][label] = {"exit": code, "result": m.group(0) if m else o[-200:], "evidence": ev.group(1) if ev else None}
        checks[f"regression_{label}_pass"] = bool(m) and m.group(1) == "PASS" and m.group(2) == m.group(3)
    checks["netbox_unchanged_after_regressions"] = E.object_change_count() == oc

    # ---- AWS writes = 0 (read-only re-discovery vs the first preflight)
    first = sorted(RAW.glob("18h-aws-preflight-*.json"))
    p0 = json.loads(first[0].read_text(encoding="utf-8")) if first else {}
    code, o = sh([sys.executable, str(HERE / "71-stage18h-aws-preflight.py"), "--profile", AWS_PROFILE,
                  "--label", "final-validation"], timeout=600)
    p1, p1_name = latest("18h-aws-preflight-*.json")
    labelled = {}
    for f in sorted(RAW.glob("18h-aws-preflight-*.json")):
        j = json.loads(f.read_text(encoding="utf-8"))
        if j.get("label") in ("pre-plan", "post-plan"):
            labelled[j["label"]] = (f.name, j)
    d0, d1 = p0.get("discovery", {}), (p1 or {}).get("discovery", {})
    keys = ("vpc_count", "subnet_count", "ipam_count", "ipam_pool_count", "vpc_cidrs", "elastic_ip_count")
    det["aws"] = {"first_preflight": first[0].name if first else None, "final_preflight": p1_name,
                  "first": {k: d0.get(k) for k in keys}, "final": {k: d1.get(k) for k in keys},
                  "cost": (p1 or {}).get("cost"), "checks": (p1 or {}).get("checks")}
    det["aws"]["pre_plan"] = labelled.get("pre-plan", (None,))[0]
    det["aws"]["post_plan"] = labelled.get("post-plan", (None,))[0]
    det["aws"]["authentication"] = (p1 or {}).get("authentication")
    plan_file = TF / "aws-vpc-ipam" / "18h-a.tfplan"
    pa_ts = datetime.fromtimestamp(plan_file.stat().st_mtime, timezone.utc).strftime("%Y%m%dT%H%M%SZ") if plan_file.exists() else ""
    det["plan"]["plan_file_written_utc"] = pa_ts
    checks["aws_preflight_fresh_pass_via_process_profile"] = code == 0 and bool(p1) and p1.get("result") == "PASS" and         p1.get("label") == "final-validation" and (p1.get("authentication") or {}).get("process_profile_valid") is True and         (p1.get("authentication") or {}).get("credentials_stored_in_repository") is False
    checks["aws_overlap_pass"] = bool(p1) and p1["checks"].get("aws_overlap_check") == "PASS" and not p1.get("aws_overlapping_cidrs")
    same = lambda a, b: all(a.get(k) == b.get(k) for k in keys)  # noqa: E731
    pre, post = labelled.get("pre-plan", (None, {}))[1], labelled.get("post-plan", (None, {}))[1]
    checks["aws_unchanged_pre_plan_vs_post_plan"] = bool(pre) and bool(post) and same(pre["discovery"], post["discovery"]) and         pre["timestamp_utc"] < pa_ts < post["timestamp_utc"]
    checks["aws_writes_zero"] = bool(d0) and bool(d1) and same(d0, d1) and d1.get("ipam_count") == 0 and         d1.get("ipam_pool_count") == 0

    # ---- docs / BFC
    doc = PROJECT / "03-architecture/stage18h-aws-vpc-ipam.md"
    dtxt = doc.read_text(encoding="utf-8") if doc.exists() else ""
    checks["stage18h_doc_present"] = "Stage 18H-A — Preflight and Plan" in dtxt and \
        "No application workloads or virtual machines are part of this artifact." in dtxt
    mtx = (PROJECT / "09-paper/academic-traceability-matrix.md").read_text(encoding="utf-8")
    checks["matrix_aws_ipam_plan_validated_not_implemented"] = "PLAN_VALIDATED / PLANNED" in mtx
    aud = json.loads((PROJECT / "07-testing/processed/professional-ipam-audit.json").read_text(encoding="utf-8"))
    checks["bfc_current_classification_partial"] = aud.get("bfc", {}).get("status") == "PARTIAL"
    checks["no_terraform_apply_in_18h_code"] = not any(
        re.search(r"[\"']apply[\"']", (HERE / f).read_text(encoding="utf-8")) and "terraform" in (HERE / f).read_text(encoding="utf-8")
        for f in ("71-stage18h-aws-preflight.py", "73-stage18h-plan-analysis.py"))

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
    for k in ("toolchain", "intent", "plan", "netbox", "aws"):
        out(f"{k}: {json.dumps(det[k], default=str)}")
    for k, v in det["terraform"].items():
        out(f"terraform {k}: test {v['test_run_1']['summary']} | repeat {v['test_run_2']['summary']}")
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
    name = f"18h-a-final-validation-{stamp}"
    ev = {"stage": "18H-A", "timestamp_utc": stamp, "result": result, "checks_passed": f"{passed}/{len(checks)}",
          "checks": checks, "details": det, "aws_writes": 0, "terraform_apply": False}
    payload = json.dumps(ev, indent=2, sort_keys=True, default=str) + "\n"
    (RAW / f"{name}.json").write_text(payload, encoding="utf-8")
    (LOGS / f"{name}.txt").write_text("\n".join(LOG) + "\n", encoding="utf-8")
    PROCESSED.write_text(payload, encoding="utf-8")
    out(f"Evidence: 07-testing/raw/stage18h/{name}.json")
    sys.exit(0 if result == "PASS" else 1)


if __name__ == "__main__":
    main()
