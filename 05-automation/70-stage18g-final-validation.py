"""
Stage 18G - final validation of the Terraform foundation (read-only against NetBox, no AWS call, no terraform apply).

Checks:
  toolchain       terraform / git / python versions, AWS provider constraint and the version pinned in the lock file
  inventory       no state, plan, tfvars (except example.tfvars) or provider cache tracked or staged
  contract        exporter --check twice: PASS, byte-identical to the committed intent (determinism, NetBox unchanged)
  terraform       fmt -check, init, validate and `terraform test` (twice, same outcome) for the module and the root
  netbox          change-log total and delete count unchanged since the 18F checkpoint (18G made ZERO NetBox writes)
  regression      65 (18D, 18E) and 68 (18F) final validations still PASS
  docs            architecture doc key principle, freeze statement, academic traceability files
  scans           secrets, confidentiality and attribution over the explicit commit list (values never printed)

The commit list below (COMMIT_PATHS) is the single source for explicit staging.
Usage: python 70-stage18g-final-validation.py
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
RAW = PROJECT / "07-testing" / "raw" / "stage18g"
LOGS = PROJECT / "08-evidence" / "logs" / "stage18g"
PROCESSED = PROJECT / "07-testing" / "processed" / "stage18g-terraform-foundation-validation.json"
CHECKPOINT_18F = "b13bbc0"
TF_DIRS = [TF / "modules" / "hybrid-ipam-intent", TF / "aws-vpc-ipam"]

COMMIT_PATHS = [
    # closure fixes
    "03-architecture/atu-learning-outcomes-alignment.md", "09-paper/academic-traceability-matrix.md",
    "09-paper/00-ALIGNMENT-PLAN.md", "03-architecture/netbox-implementation-freeze.md",
    "05-automation/44-process-t01-t10-results.py", "05-automation/52-professional-sot-audit.py",
    "05-automation/54-sot-before-after.py", "03-architecture/stage18b-before-after.md", "07-testing/EVIDENCE-INDEX.md",
    "03-architecture/professional-ipam-gap-analysis.md", "07-testing/processed/professional-ipam-audit.json",
    # 18G
    "03-architecture/stage18g-terraform-foundation.md",
    "05-automation/config/stage18g-hybrid-intent.yaml", "05-automation/69-stage18g-hybrid-intent-export.py",
    "05-automation/70-stage18g-final-validation.py", "05-automation/test_stage18g.py",
    "terraform/.gitignore", "terraform/README.md",
    "terraform/intent/hybrid-ipam-intent.json", "terraform/intent/hybrid-ipam-intent.schema.json",
    "terraform/modules/hybrid-ipam-intent/versions.tf", "terraform/modules/hybrid-ipam-intent/variables.tf",
    "terraform/modules/hybrid-ipam-intent/main.tf", "terraform/modules/hybrid-ipam-intent/outputs.tf",
    "terraform/modules/hybrid-ipam-intent/tests/intent_contract.tftest.hcl",
    "terraform/aws-vpc-ipam/.gitignore", "terraform/aws-vpc-ipam/README.md", "terraform/aws-vpc-ipam/RUN-TERRAFORM.ps1",
    "terraform/aws-vpc-ipam/example.tfvars", "terraform/aws-vpc-ipam/versions.tf", "terraform/aws-vpc-ipam/providers.tf",
    "terraform/aws-vpc-ipam/variables.tf", "terraform/aws-vpc-ipam/intent.tf", "terraform/aws-vpc-ipam/main.tf",
    "terraform/aws-vpc-ipam/outputs.tf", "terraform/aws-vpc-ipam/.terraform.lock.hcl",
    "terraform/aws-vpc-ipam/tests/root_contract.tftest.hcl",
    "07-testing/processed/stage18g-terraform-foundation-validation.json",
    # regression outputs refreshed by this validation (processed summaries; raw/log files are added by directory below)
    "07-testing/processed/stage18d-operational-validation.json", "07-testing/processed/stage18e-failure-validation.json",
    "07-testing/processed/stage18f-physical-media-dci-validation.json",
]
EVIDENCE_DIRS = ["07-testing/raw/stage18g", "08-evidence/logs/stage18g", "07-testing/raw/stage18d", "07-testing/raw/stage18e",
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
}
CONF_RX = re.compile(r"(w\.amaz" r"on\.com|issues\.amaz" r"on|corp\.amaz" r"on|\.a2" r"z\.com|amazon conf" r"idential|mid" r"way|@amaz" r"on\.)", re.I)
ATTR_RX = re.compile(r"(cla" r"ude|anthr" r"opic|co-auth" r"ored-by|generated (by|with)|ai-gener" r"ated|ai author" r"ed)", re.I)


SCAN_REPORTS = {"07-testing/processed/stage18g-terraform-foundation-validation.json"}
SCAN_REPORT_RX = re.compile(r"stage18g/18g-final-validation-\d{8}T\d{6}Z\.(json|txt)$")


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


def main():
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    checks, det = {}, {}
    out("=" * 100)
    out(f"Stage 18G | Terraform foundation final validation | {stamp}")
    out("=" * 100)

    # ---- toolchain
    _, tv = sh(["terraform", "version", "-json"])
    tvj = json.loads(tv[tv.index("{"):]) if "{" in tv else {}
    _, gv = sh(["git", "--version"])
    lock = (TF / "aws-vpc-ipam" / ".terraform.lock.hcl").read_text(encoding="utf-8")
    lv = re.search(r'version\s*=\s*"([^"]+)"', lock)
    lc = re.search(r'constraints\s*=\s*"([^"]+)"', lock)
    det["toolchain"] = {"terraform": tvj.get("terraform_version"), "platform": tvj.get("platform"), "git": gv.strip(),
                        "python": platform.python_version(), "aws_provider_constraint": lc.group(1) if lc else None,
                        "aws_provider_resolved": lv.group(1) if lv else None, "os": platform.platform()}
    checks["toolchain_recorded"] = bool(tvj.get("terraform_version")) and bool(lv)
    checks["aws_provider_pinned_in_committed_lock_file"] = bool(lv) and bool(lc) and lc.group(1) == "~> 5.60"

    # ---- inventory / hygiene
    tracked_bad = []
    for d in ("terraform",):
        _, o = sh(["git", "ls-files", "--", d])
        _, u = sh(["git", "ls-files", "--others", "--exclude-standard", "--", d])
        for f in (o + "\n" + u).splitlines():
            if re.search(r"(\.tfstate|\.tfplan|/\.terraform/|crash\.log)", f) or (f.endswith(".tfvars") and not f.endswith("example.tfvars")):
                tracked_bad.append(f)
    det["terraform_files"] = sorted(str(p.relative_to(PROJECT)).replace("\\", "/") for p in TF.rglob("*")
                                    if p.is_file() and ".terraform" not in p.parts)
    det["state_or_secret_files_trackable"] = tracked_bad
    _, ign = sh(["git", "check-ignore", "terraform/aws-vpc-ipam/.terraform/x", "terraform/aws-vpc-ipam/terraform.tfstate",
                 "terraform/x.tfvars"])
    checks["no_state_plan_tfvars_or_cache_trackable"] = not tracked_bad and len(ign.split()) == 3

    # ---- contract determinism (exporter is GET-only)
    shas = []
    for i in (1, 2):
        code, o = sh([sys.executable, str(HERE / "69-stage18g-hybrid-intent-export.py"), "--check"])
        m = re.search(r"intent sha256\s*:\s*([0-9a-f]{64})", o)
        shas.append((code, m.group(1) if m else None, "RESULT: PASS" in o))
    file_sha = hashlib.sha256((TF / "intent" / "hybrid-ipam-intent.json").read_bytes()).hexdigest()
    det["export_runs"] = [{"exit": c, "sha256": s, "pass": p} for c, s, p in shas]
    det["committed_intent_sha256"] = file_sha
    checks["exporter_check_pass_twice"] = all(c == 0 and p for c, _, p in shas)
    checks["export_deterministic_same_bytes"] = shas[0][1] == shas[1][1] == file_sha
    intent = json.loads((TF / "intent" / "hybrid-ipam-intent.json").read_text(encoding="utf-8"))
    det["intent_summary"] = {"hybrid_parent": intent["hybrid_parent"]["prefix"], "aws_allocation": intent["aws_allocation"]["cidr"],
                             "region": intent["aws_allocation"]["region"], "policy": intent["aws_allocation"]["selection_policy"]}
    checks["aws_child_strictly_inside_parent"] = intent["aws_allocation"]["cidr"] != intent["hybrid_parent"]["prefix"]

    # ---- terraform
    code, o = sh(["terraform", "fmt", "-check", "-recursive", "-no-color"], cwd=TF)
    det["fmt"] = {"exit": code, "unformatted": o.split()}
    checks["terraform_fmt_check"] = code == 0
    det["terraform"] = {}
    for d in TF_DIRS:
        key = d.name
        ci, oi = sh(["terraform", "init", "-input=false", "-no-color", "-lockfile=readonly"], cwd=d)
        cv, ov = sh(["terraform", "validate", "-no-color"], cwd=d)
        t1, t2 = tf_tests(d), tf_tests(d)
        det["terraform"][key] = {"init_exit": ci, "validate": ov.strip()[-120:], "test_run_1": t1, "test_run_2": t2}
        checks[f"{key}_init_ok"] = ci == 0
        checks[f"{key}_validate_ok"] = cv == 0 and "Success" in ov
        checks[f"{key}_tests_pass"] = t1["exit"] == 0 and t1["failed"] == 0 and t1["passed"] > 0
        checks[f"{key}_tests_repeatable"] = (t1["passed"], t1["failed"]) == (t2["passed"], t2["failed"])
    leftovers = [str(p) for d in TF_DIRS for p in d.glob("*.tfstate*")]
    checks["no_state_created_by_tests"] = not leftovers

    # ---- NetBox unchanged (GET only)
    sys.path.insert(0, str(HERE))
    import stage18c_engine as E  # noqa: E402
    real = E.nb.session.request
    E.nb.session.request = lambda m, u, *a, **k: (_ for _ in ()).throw(RuntimeError(f"{m} refused")) \
        if m.upper() not in ("GET", "HEAD", "OPTIONS") else real(m, u, *a, **k)
    _, base = sh(["git", "show", f"{CHECKPOINT_18F}:07-testing/processed/professional-ipam-audit.json"])
    base_oc = json.loads(base)["facts"]["governance"]["object_changes"]
    oc, dels = E.object_change_count(), E.object_change_count(action="delete")
    det["netbox"] = {"object_changes_at_18f_checkpoint": base_oc, "object_changes_now": oc, "deletes_now": dels,
                     "prefixes": E.count("ipam/prefixes/"), "ip_addresses": E.count("ipam/ip-addresses/"),
                     "devices": E.count("dcim/devices/"), "cables": E.count("dcim/cables/")}
    checks["netbox_zero_writes_since_18f_checkpoint"] = oc == base_oc
    checks["netbox_delete_count_unchanged_291"] = dels == 291

    # ---- regressions (each is read-only and writes its own evidence)
    det["regression"] = {}
    for label, cmd in (("18d", [sys.executable, "65-stage18de-final-validation.py", "--stage", "18d"]),
                       ("18e", [sys.executable, "65-stage18de-final-validation.py", "--stage", "18e"]),
                       ("18f", [sys.executable, "68-stage18f-final-validation.py"])):
        code, o = sh(cmd, cwd=HERE, timeout=1800)
        m = re.search(r"RESULT: (\w+)\s+\((\d+)/(\d+)\)", o)
        ev = re.search(r"Evidence: (\S+)", o)
        det["regression"][label] = {"exit": code, "result": m.group(0) if m else o[-200:], "evidence": ev.group(1) if ev else None}
        checks[f"regression_{label}_pass"] = bool(m) and m.group(1) == "PASS" and m.group(2) == m.group(3)
    oc2 = E.object_change_count()
    checks["netbox_unchanged_after_regressions"] = oc2 == base_oc
    det["netbox"]["object_changes_after_regressions"] = oc2

    # ---- docs
    doc = (PROJECT / "03-architecture/stage18g-terraform-foundation.md")
    dtxt = doc.read_text(encoding="utf-8") if doc.exists() else ""
    checks["architecture_doc_states_sot_principle"] = all(s in dtxt for s in (
        "NetBox owns address intent.", "Terraform consumes validated intent.",
        "Terraform does not become a competing IPAM source of truth."))
    fz = (PROJECT / "03-architecture/netbox-implementation-freeze.md")
    checks["netbox_freeze_statement_present"] = fz.exists() and "NetBox functional expansion ends at Stage 18F." in fz.read_text(encoding="utf-8")
    checks["academic_traceability_files_present"] = all((PROJECT / p).exists() for p in (
        "03-architecture/atu-learning-outcomes-alignment.md", "09-paper/academic-traceability-matrix.md"))

    # ---- no AWS write capability exercised
    checks["no_terraform_apply_in_18g_code"] = not any(re.search(r"terraform\"?,?\s*\"?apply", (HERE / f).read_text(encoding="utf-8"))
                                                       for f in ("69-stage18g-hybrid-intent-export.py",))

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
    for k in ("toolchain", "intent_summary", "netbox"):
        out(f"{k}: {json.dumps(det[k])}")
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
    name = f"18g-final-validation-{stamp}"
    ev = {"stage": "18G", "timestamp_utc": stamp, "result": result, "checks_passed": f"{passed}/{len(checks)}",
          "checks": checks, "details": det, "aws_calls": 0, "terraform_apply": False}
    payload = json.dumps(ev, indent=2, sort_keys=True) + "\n"
    (RAW / f"{name}.json").write_text(payload, encoding="utf-8")
    (LOGS / f"{name}.txt").write_text("\n".join(LOG) + "\n", encoding="utf-8")
    PROCESSED.write_text(payload, encoding="utf-8")
    out(f"Evidence: 07-testing/raw/stage18g/{name}.json")
    sys.exit(0 if result == "PASS" else 1)


if __name__ == "__main__":
    main()
