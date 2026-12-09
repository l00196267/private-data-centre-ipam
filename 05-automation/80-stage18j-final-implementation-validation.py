"""
Stage 18J-A - final implementation validation of the CURRENT, frozen state (fail closed).

The implementation phase ended at Stage 18I (03-architecture/FINAL-IMPLEMENTATION-FREEZE.md). This validator checks the
final state as it is now; it does not re-run historical stage validators (for example 77, which encodes the expectations
of the 18H-B checkpoint) - their immutable PASS evidence is the record and is verified by hash.

Checks
  freeze declaration, historical-validator note, P1 disposition, AWS lifecycle decision, submission-preparation documents
  private / superseded files absent from the working tree
  Terraform state protection (private byte-copy backup outside the repository and outside synchronised folders)
  immutable stage evidence: T01-T10 freeze hashes, accepted 18D / 18E / 18F / 18G / 18H-A / 18H-B / 18I PASS evidence,
    final evidence manifest hashes
  live READ-ONLY NetBox <-> Terraform <-> AWS reconciliation (MATCH, 0 writes; Stage 18I guards and collectors)
  no new infrastructure since the freeze (AWS counts and fingerprint, Terraform resources and state hash, NetBox change log)
  Stage 18J-B0 authorised metadata-only presentation correction (no architecture change, no new infrastructure): the
    since-freeze checks accept exactly that change - fingerprints equal to the Stage 18I fixture once the Name tag (and
    the create/modify-complete lifecycle word) is set aside, the authorised live Names, a state that differs from 18I only
    by the recorded apply of the reviewed plan, and only the listed 18J-B0 files changed with a metadata-only main.tf diff
  Terraform plan 0 add / 0 change / 0 destroy; T01-T10 canonical state; 18D / 18E / 18F regressions; offline tests
  P0 = 0 and audit scores unchanged
  hygiene: attribution, secrets, AWS identifiers, private paths, confidentiality, backup location; owner decisions on
    historical findings that cannot be corrected without rewriting immutable history, and their provenance records
  submission boundary: package manifest (allowed / excluded content, the historical raw files excluded by name), current
    IPAM screenshot privacy record bound to the file hash, no disposable or private files left in the working tree
    (the validator itself writes no bytecode cache and removes its validation-only saved plan after analysing it)
Writes the final technical baseline (07-testing/processed/final-technical-baseline.json) from validated values only, and
only when every check passes.

Usage: IPAM_STATE_BACKUP_DIR=<private dir outside the repo> python 80-stage18j-final-implementation-validation.py
"""

import hashlib
import importlib.util
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.dont_write_bytecode = True                  # no __pycache__ in the working tree
os.environ["PYTHONDONTWRITEBYTECODE"] = "1"     # inherited by the regression validators and offline tests

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import stage18i_reconcile as R  # noqa: E402

PROJECT = HERE.parent
TF = PROJECT / "terraform"
ROOT = TF / "aws-vpc-ipam"
RAW = PROJECT / "07-testing" / "raw" / "stage18j"
LOGS = PROJECT / "08-evidence" / "logs" / "stage18j"
PROCESSED = PROJECT / "07-testing" / "processed" / "stage18j-final-implementation-validation.json"
BASELINE = PROJECT / "07-testing" / "processed" / "final-technical-baseline.json"
AWS_PROFILE = "ipam-terraform-process"   # generic local credential_process profile (defined outside the repository)
FREEZE_COMMIT = "1063795784656a1d28a5c3a53ccf7848d2dbfd6b"   # Stage 18I: last implementation checkpoint
RULE_COMMIT = "b13bbc0"                                       # Stage 18F: commit-attribution rule in force from here on

DOCS = {"freeze": "03-architecture/FINAL-IMPLEMENTATION-FREEZE.md",
        "teardown": "terraform/aws-vpc-ipam/TEARDOWN-CHECKLIST.md",
        "screenshot_guide": "09-paper/SCREENSHOT-CAPTURE-GUIDE.md",
        "figure_manifest": "09-paper/FIGURE-MANIFEST.md",
        "evidence_manifest": "08-evidence/FINAL-EVIDENCE-MANIFEST.md",
        "submission_checklist": "09-paper/FINAL-SUBMISSION-AUDIT-CHECKLIST.md",
        "submission_manifest": "09-paper/SUBMISSION-PACKAGE-MANIFEST.md",
        "readme": "README.md"}
IPAM_SCREENSHOT = "08-evidence/screenshots/IPAM (1).png"
DISPOSABLE_DIRS = {"__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache", ".ipynb_checkpoints", "_local"}
DISPOSABLE_FILE_RX = re.compile(r"(?i)(\.(tmp|bak|old|orig|swp|pyc|tfplan)$|~$|^WORKLOG|^45-hybrid-ipam-reconcile)")
WALK_SKIP_DIRS = {".git", ".venv", ".terraform"}   # version control, virtual environment, Terraform provider cache
LINEAGE = [("17B", "T01-T10 evidence freeze and audit 52 origin", "7788ac2"),
           ("18B", "professional IPAM governance", "6cb07e2"),
           ("18C-2", "OOB management and console connectivity", "668997c"),
           ("18C", "physical DCIM, power, cooling and validation", "e07d401"),
           ("18D/18E", "operational break-fix, remediation and readiness workflows", "76d0e2b"),
           ("18F", "physical media, optical transport and DCI model", "b13bbc0"),
           ("18G", "Terraform source-of-truth integration foundation", "eb5e013"),
           ("18H-A", "AWS VPC IPAM preflight and allocation plan", "a98b57c"),
           ("18H-B", "AWS VPC IPAM deployment and validation", "c96867a"),
           ("18I", "hybrid reconciliation and drift detection (end of implementation)", "1063795")]
STAGE_RESULTS = {"18G": ("07-testing/processed/stage18g-terraform-foundation-validation.json", "29/29"),
                 "18H-A": ("07-testing/processed/stage18h-a-preflight-plan-validation.json", "34/34"),
                 "18H-B": ("07-testing/processed/stage18h-b-deployment-validation.json", "37/37"),
                 "18I": ("07-testing/processed/stage18i-hybrid-reconciliation-validation.json", "49/49")}
ACCEPTED_REGRESSION_EVIDENCE = {   # evidence of the accepted checkpoint (immutable) -> expected checks
    "18D": ("07-testing/raw/stage18d/18d-final-validation-20261205T111719Z.json", "76d0e2b"),
    "18E": ("07-testing/raw/stage18e/18de-final-validation-20261205T112153Z.json", "76d0e2b"),
    "18F": ("07-testing/raw/stage18f/18f-final-validation-20261205T223145Z.json", "b13bbc0")}
I18 = {"readonly_proof": "07-testing/raw/stage18i/18i-readonly-proof-20261207T073451Z.json",
       "final": "07-testing/raw/stage18i/18i-final-validation-20261207T073450Z.json",
       "state_protection": "07-testing/raw/stage18i/18i-state-protection-20261207T070014Z.json"}
EXPECTED_TF_RESOURCES = sorted(["aws_vpc_ipam.hybrid", "aws_vpc_ipam_pool.top_level", "aws_vpc_ipam_pool.regional",
                                "aws_vpc_ipam_pool_cidr.top_level", "aws_vpc_ipam_pool_cidr.regional"])
EXPECTED_MATURITY = {"IPAM": 4, "DCIM": 3, "Routing Source of Truth": 3, "Operations": 3, "Automation": 3,
                     "Governance": 3, "Cloud Integration": 2}
ALLOWED_CHANGED_CODE = {"05-automation/80-stage18j-final-implementation-validation.py",
                        "05-automation/73-stage18h-plan-analysis.py", "05-automation/ipam_experiment_common.py",
                        "terraform/aws-vpc-ipam/README.md", "terraform/aws-vpc-ipam/TEARDOWN-CHECKLIST.md"}
# Stage 18J-B0 (owner, 08 Dec 2026): authorised metadata-only presentation correction / no architecture change / no new
# infrastructure (FINAL-IMPLEMENTATION-FREEZE.md §11). Pinned evidence and the only code it may have changed.
B0 = {"plan_check": "07-testing/raw/stage18j/18jb0-plan-check-20261208T064947Z.json",
      "apply": "07-testing/raw/stage18j/18jb0-apply-20261208T065207Z.json",
      "verify": "07-testing/raw/stage18j/18jb0-verify-20261208T235335Z.json",
      "audit": "07-testing/raw/stage18j/18jb0-netbox-realism-audit-20261209T000312Z.json"}
B0_HOUSEKEEPING_CHECK = "terraform_backup_file_and_plans_removed_from_repository"   # recorded FAIL; see 18J-B0 doc §4
B0_CHANGED_CODE = {"05-automation/81-stage18jb0-aws-naming-polish.py", "05-automation/82-stage18jb0-netbox-realism-audit.py",
                   "05-automation/stage18i_reconcile.py", "05-automation/78-stage18i-hybrid-reconcile.py",
                   "05-automation/test_stage18i.py", "terraform/aws-vpc-ipam/tests/root_contract.tftest.hcl"}
B0_METADATA_TF = {"terraform/aws-vpc-ipam/main.tf"}
# every added / removed line of the main.tf diff must be one of these (comment, blank, description, Name tag, the
# region-code local that builds the Name); anything else fails the code-change check
B0_TF_LINE_RX = [re.compile(p) for p in (r"^\s*(#.*)?$", r'^\s*description\s*=\s*"[^"]*"$',
                                         r'^\s*tags\s*=\s*\{\s*Name\s*=\s*"[^"]*"\s*\}$', r"^\s*locals\s*\{$",
                                         r"^\s*region_code\s*=\s*lookup\(.*\)$", r"^\s*\}$")]
DECISIONS = {"HISTORICAL_GIT_HISTORY_DECISION": {"KEEP_HISTORY_UNCHANGED_DOCUMENTED", "REWRITE_IN_SEPARATE_AUTHORISED_STAGE"},
             "HISTORICAL_RAW_EVIDENCE_LOCAL_PATHS_DECISION": {"KEEP_IMMUTABLE_EXCLUDE_FROM_SUBMISSION",
                                                              "REDACTED_COPIES_FOR_SUBMISSION"}}
P1_CLASSES = ("LIMITATION", "FUTURE_WORK", "PRODUCTION_DEPENDENCY", "NOT REQUIRED FOR RQ")

# ---------------------------------------------------------------- hygiene patterns (assembled so this file never matches them)
ATTR_RX = re.compile(r"(\bcla" r"ude\b|anthr" r"opic|chat\s*-?\s*g" r"pt|\bopen\s?a" r"i\b|co-?\s*auth" r"ored-?\s*by|"
                     r"generated\s+(?:by|with|using)\s+(?:an?\s+)?(?:a" r"i\b|cla" r"ude|chat\s*g" r"pt|ll" r"m|lang" r"uage\s+mod)|"
                     r"\ba" r"i[-\s]+(?:gener" r"ated|auth" r"ored|writ" r"ten|assis" r"ted)\b|\blang" r"uage\s+mod" r"els?\b|"
                     r"\bll" r"m[-\s]+gener" r"ated)", re.I)
SECRET_RX = {
    "aws_access_key_id_value": re.compile(r"\b(AK" r"IA|AS" r"IA)[0-9A-Z]{16}\b"),
    "aws_credential_value": re.compile(r"aws_(secret_access" r"_key|access_key" r"_id|session" r"_token)\s*[:=]\s*['\"]?"
                                       r"[A-Za-z0-9/+=]{16,}", re.I),
    "netbox_token_literal": re.compile(r"(NETBOX_" r"TOKEN\s*=\s*['\"][A-Za-z0-9_]{20,}|Tok" r"en\s+[0-9a-f]{40}\b|\bnb" r"t_[A-Za-z0-9]{8,})"),
    "bearer_token": re.compile(r"Bear" r"er\s+[A-Za-z0-9\-._~+/]{20,}"),
    "password_literal": re.compile(r"pass" r"word\s*[:=]\s*['\"][^'\"\s]{4,}['\"]", re.I),
    "private_key_block": re.compile(r"-----BEGIN [A-Z ]*PRIV" r"ATE KEY-----"),
    "client_secret_literal": re.compile(r"client[_ ]sec" r"ret\s*[:=]\s*['\"]?[A-Za-z0-9._~-]{12,}", re.I),
}
AWS_ID_RX = {
    "aws_account_like_number": re.compile(r"(?<![0-9A-Za-z.])\d{12}(?![0-9A-Za-z])"),
    "aws_arn_with_account": re.compile(r"ar" r"n:aws[a-z-]*:[a-z0-9-]*:[a-z0-9-]*:\d{12}:"),
    "aws_resource_id": re.compile(r"\b(?:vp" r"c|sub" r"net|en" r"i|rt" r"b|s" r"g|ig" r"w|ac" r"l|dop" r"t|tg" r"w|na" r"t)-"
                                  r"[0-9a-f]{8}(?:[0-9a-f]{9})?\b|\bipa" r"m-(?:(?:pool|scope|res-disco)-)?[0-9a-f]{17}\b"),
}
CONF_RX = re.compile(r"(w\.amaz" r"on\.com|issues\.amaz" r"on|corp\.amaz" r"on|\.a2" r"z\.com|amazon conf" r"idential|"
                     r"\bmid" r"way\b|@amaz" r"on\.|amazon\.d" r"ev\b|internal use o" r"nly)", re.I)
HOME = Path.home()
_SYNC = "One" "Drive"
PATH_TOKENS = sorted({str(HOME), str(HOME).replace("\\", "/"), "/c/" + "Users/" + HOME.name, "\\Users\\" + HOME.name + "\\",
                      "/" + "Users/" + HOME.name + "/", _SYNC + "\\", _SYNC + "/"} |
                     {t for t in (os.environ.get("IPAM_PRIVATE_ARCHIVE_DIR", ""),) if len(t) > 4}, key=len, reverse=True)
SCAN_SKIP_SUFFIX = (".png", ".pdf", ".jpg", ".jpeg", ".gif", ".ico", ".xlsx", ".docx", ".zip")

LOG = []


def out(s=""):
    LOG.append(s)
    print(s)


def sh(cmd, cwd=PROJECT, timeout=900):
    r = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)
    return r.returncode, (r.stdout or "") + (r.stderr or "")


def git_cmd(args):
    """Git with stdout only: warnings on stderr (for example line-ending notices) must not be parsed as file names."""
    r = subprocess.run(["git", *args], cwd=PROJECT, capture_output=True, text=True, encoding="utf-8", errors="replace")
    return r.returncode, r.stdout or ""


def metadata_only_tf_diff(rel):
    """Stage 18J-B0: True when every line added or removed in `rel` since the freeze is metadata (B0_TF_LINE_RX)."""
    _, d = git_cmd(["diff", "-U0", FREEZE_COMMIT, "--", rel])
    changed = [ln[1:].rstrip("\r") for ln in d.splitlines() if ln[:1] in "+-" and not ln.startswith(("+++", "---"))]
    bad = [ln for ln in changed if not any(rx.match(ln) for rx in B0_TF_LINE_RX)]
    return bool(changed) and not bad, bad


def sha256_file(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def load_module(name, file):
    spec = importlib.util.spec_from_file_location(name, HERE / file)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


RC = load_module("recon78", "78-stage18i-hybrid-reconcile.py")


def rjson(rel):
    return json.loads((PROJECT / rel).read_text(encoding="utf-8"))


def read_text(p):
    b = Path(p).read_bytes()
    if b[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return b.decode("utf-16", errors="replace")
    return b.decode("utf-8", errors="replace")


def doc(key):
    p = PROJECT / DOCS[key]
    return p.read_text(encoding="utf-8") if p.exists() else ""


def latest(glob, raw=RAW):
    f = sorted(raw.glob(glob))
    return (json.loads(f[-1].read_text(encoding="utf-8")), f[-1].name) if f else (None, None)


def run_py(args, timeout=1800):
    return sh([sys.executable, *args], cwd=HERE, timeout=timeout)


def scope_files():
    """Every file that is, or is about to become, repository content: tracked + untracked-not-ignored."""
    _, t = git_cmd(["ls-files"])
    _, u = git_cmd(["ls-files", "--others", "--exclude-standard"])
    return sorted({x for x in (t + "\n" + u).splitlines() if x.strip()})


def historical_raw_evidence():
    """Raw / log evidence that already existed at the freeze commit and is byte-identical to it (immutable record)."""
    _, at = git_cmd(["ls-tree", "-r", "--name-only", FREEZE_COMMIT, "--", "07-testing/raw", "08-evidence/logs"])
    _, changed = git_cmd(["diff", "--name-only", FREEZE_COMMIT, "--", "07-testing/raw", "08-evidence/logs"])
    return set(at.split()) - set(changed.split())


def decision(text, key):
    m = re.search(rf"^{key}:\s*([A-Z_]+)\s*$", text, re.M)
    return m.group(1) if m else None


def manifest_rows(text):
    """Rows of the final evidence manifest: | stage | purpose | `path` | result | `sha256` | chapter |"""
    rows = []
    for line in text.splitlines():
        m = re.match(r"^\|\s*([^|]+?)\s*\|\s*([^|]+?)\s*\|\s*`([^`]+)`\s*\|\s*([^|]+?)\s*\|\s*`([0-9a-f]{64})`\s*\|\s*([^|]+?)\s*\|", line)
        if m:
            rows.append({"stage": m.group(1), "purpose": m.group(2), "path": m.group(3), "result": m.group(4),
                         "sha256": m.group(5), "chapter": m.group(6)})
    return rows


def tf_tests(d):
    code, o = sh(["terraform", "test", "-no-color"], cwd=d)
    m = re.search(r"(Success|Failure)! (\d+) passed, (\d+) failed", o)
    return {"exit": code, "summary": m.group(0) if m else o[-300:], "passed": int(m.group(2)) if m else 0,
            "failed": int(m.group(3)) if m else -1}


# ---------------------------------------------------------------- live (read-only, Stage 18I guards and collectors)
def live_recheck():
    c = RC.Clients(AWS_PROFILE)
    self_test = RC.guard_self_test(c)
    snap, meta = RC.collect(c)
    result = R.classify(snap)
    aws_after = RC.collect_aws(c)
    E = c.netbox()
    oc_after = E.object_change_count()
    state_after = sha256_file(RC.STATE) if RC.STATE.exists() else None
    proof = {"netbox_methods": dict(c.nb_methods),
             "netbox_write_requests": sum(v for k, v in c.nb_methods.items() if k not in R.NETBOX_ALLOWED_METHODS),
             "netbox_changelog_before": meta["netbox_changelog_before"], "netbox_changelog_after": oc_after,
             "aws_calls": dict(sorted(c.aws_calls.items())),
             "aws_write_calls": sum(v for k, v in c.aws_calls.items() if not k.startswith(R.AWS_ALLOWED_VERB_PREFIXES)),
             "terraform_calls": dict(c.tf_calls), "terraform_state_sha256_before": meta["terraform_state_sha256_before"],
             "terraform_state_sha256_after": state_after, "blocked_during_run": c.blocked,
             "guard_self_test_blocked": f"{sum(1 for x in self_test if x['outcome'] == R.BLOCKED_BY_POLICY)}/{len(self_test)}",
             "guard_self_test_all_blocked": all(x["outcome"] == R.BLOCKED_BY_POLICY for x in self_test),
             "aws_observed_sha256_before": R.snapshot_fingerprint(snap["aws"]),
             "aws_observed_sha256_after": R.snapshot_fingerprint(aws_after),
             "aws_counts_before": RC.aws_counts(snap["aws"]), "aws_counts_after": RC.aws_counts(aws_after)}
    proof["read_only"] = proof["netbox_write_requests"] == 0 and proof["aws_write_calls"] == 0 and \
        oc_after == meta["netbox_changelog_before"] and state_after == meta["terraform_state_sha256_before"] and \
        proof["guard_self_test_all_blocked"] and not c.blocked and \
        proof["aws_observed_sha256_before"] == proof["aws_observed_sha256_after"]
    return c, E, snap, meta, result, proof


def main():
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    checks, det = {}, {}
    out("=" * 100)
    out(f"Stage 18J-A | final implementation validation (current state) | {stamp}")
    out("=" * 100)
    fixture = json.loads((HERE / "config" / "stage18i-reconciliation-fixture.json").read_text(encoding="utf-8"))
    fpx = RC.fingerprints(fixture["snapshot"])
    aud = rjson("07-testing/processed/professional-ipam-audit.json")

    # ---- 18J-A0 / A4 / A16 / A17 freeze declaration
    fz = doc("freeze")
    allowed = ("bug correction", "documentation correction", "evidence correction", "privacy/security correction",
               "citation correction", "submission formatting", "screenshot/redaction correction", "academic writing")
    not_allowed = ("new NetBox domains", "new AWS resources", "new VPCs", "new networking architecture",
                   "new monitoring platforms", "new operational workflows", "new cloud providers",
                   "new Terraform infrastructure", "new physical infrastructure features")
    checks["freeze_declared_end_of_implementation_18i"] = "The implementation phase ends at Stage 18I." in fz and \
        all(a in fz for a in allowed) and all(n in fz for n in not_allowed)
    checks["historical_validators_documented"] = "77-stage18h-b-final-validation.py" in fz and \
        "historical validator" in fz.lower() and "valid for its original checkpoint" in fz
    checks["freeze_records_18jb0_authorised_metadata_exception"] = all(s in fz for s in (
        "Stage 18J-B0 metadata-only presentation correction", "authorised metadata-only presentation correction",
        "no architecture change", "no new infrastructure", "pdc-ipam-euw1", "pdc-ipam-top-private", "pdc-ipam-euw1-private"))
    open_p1 = sorted(r["component"] for r in aud["gap_analysis"] if r["priority"] == "P1" and r["status"] in ("PARTIAL", "MISSING"))
    p1_rows = {name: next((l for l in fz.splitlines() if l.startswith("|") and name in l), "") for name in open_p1}
    det["p1_disposition"] = {k: [c for c in P1_CLASSES if c in v] for k, v in p1_rows.items()}
    checks["p1_every_open_item_classified"] = bool(open_p1) and all(det["p1_disposition"][k] for k in open_p1)
    checks["aws_lifecycle_keep_temporarily_recorded"] = \
        "AWS_LIFECYCLE_DECISION = KEEP_TEMPORARILY_FOR_FINAL_EVIDENCE_CAPTURE" in fz and \
        "NOT EXECUTED" in doc("teardown") and "terraform plan -destroy" in doc("teardown")
    det["owner_decisions"] = {k: decision(fz, k) for k in DECISIONS}

    # ---- 18J-A10..A14, A19, A20 submission-preparation documents
    sg, fm = doc("screenshot_guide"), doc("figure_manifest")
    figs = [f"fig{n:02d}-" for n in range(1, 13)]
    checks["screenshot_guide_complete"] = all(f in sg for f in figs) and all(s in sg for s in (
        "Insert → Pictures", "References → Insert Caption", "Do not compress images in file", "MUST NOT be visible"))
    fm_rows = [l for l in fm.splitlines() if re.match(r"^\|\s*Fig\.\s*\d{1,2}\s*\|", l)]
    det["figure_manifest"] = {"rows": len(fm_rows), "captured_no": sum(1 for l in fm_rows if re.search(r"\|\s*NO\s*\|", l)),
                              "approved_yes": sum(1 for l in fm_rows if l.rstrip().rstrip("|").rstrip().endswith("YES"))}
    checks["figure_manifest_12_figures_none_approved_before_review"] = len(fm_rows) == 12 and \
        det["figure_manifest"]["approved_yes"] == 0
    em = manifest_rows(doc("evidence_manifest"))
    em_check = []
    for r in em:
        p = PROJECT / r["path"]
        em_check.append({"path": r["path"], "exists": p.is_file(), "sha256_match": p.is_file() and sha256_file(p) == r["sha256"]})
    _, tracked = git_cmd(["ls-files", "--", *[r["path"] for r in em]])
    det["evidence_manifest"] = {"rows": len(em), "mismatch": [x["path"] for x in em_check if not x["sha256_match"]],
                                "untracked": sorted({r["path"] for r in em} - set(tracked.split()))}
    checks["final_evidence_manifest_hashes_match"] = len(em) >= 15 and not det["evidence_manifest"]["mismatch"] and \
        not det["evidence_manifest"]["untracked"]
    sc_text = doc("submission_checklist").lower()
    checks["submission_audit_checklist_complete"] = all(s in sc_text for s in (
        "docx", "pdf", "image metadata", "document properties", "comments", "tracked changes", "hidden text",
        "headers/footers", "captions", "bibliography", "hyperlinks", "appendices", "filenames", "zip", "git history"))
    rd = doc("readme").lower()
    readme_topics = ("problem", "research artifact", "architecture", "netbox", "python automation", "private data centre",
                     "controlled validation", "terraform", "aws vpc ipam", "reconciliation", "experiments", "results",
                     "limitations", "security", "reproduc")
    det["readme_missing_topics"] = [t for t in readme_topics if t not in rd]
    checks["readme_covers_final_technical_scope"] = not det["readme_missing_topics"]

    # ---- 18J-A1 private / superseded files
    absent = not (HERE / "45-hybrid-ipam-reconcile.py").exists() and not (PROJECT / "WORKLOG-2026-12-03.md").exists()
    _, untracked = git_cmd(["ls-files", "--others", "--exclude-standard"])
    stray = [u for u in untracked.splitlines() if re.search(r"(WORKLOG|45-hybrid-ipam-reconcile)", u, re.I)]
    checks["superseded_and_private_files_out_of_working_tree"] = absent and not stray

    # ---- 18J-A2 Terraform state protection
    sp = RC.state_protection(stamp, write_evidence=False)
    det["state_protection"] = {k: v for k, v in sp.items() if k != "note"}
    checks["terraform_state_protected"] = sp["result"] == "PASS" and sp.get("backup_outside_synced_folder") is True and \
        sp["live_state_git_ignored"] and not sp["terraform_state_git_tracked"]

    # ---- immutable stage evidence
    fr = rjson("07-testing/evidence-freeze-manifest.json")
    t_files = [f for t in fr["tests"].values() for f in t["files"]]
    t_bad = [f["path"] for f in t_files if not (PROJECT / f["path"]).is_file() or sha256_file(PROJECT / f["path"]) != f["sha256"]]
    det["t01_t10_freeze"] = {"tests": sorted(fr["tests"]), "files": len(t_files), "mismatch": t_bad}
    checks["t01_t10_evidence_freeze_hashes_intact"] = len(fr["tests"]) == 10 and not t_bad
    st = rjson("07-testing/processed/t01-t10-statistical-summary.json")
    cc = st.get("consistency_checks", [])
    det["t01_t10_statistics"] = f"{sum(1 for x in cc if x.get('match'))}/{len(cc)}"
    checks["t01_t10_statistics_recomputed_match"] = bool(cc) and all(x.get("match") for x in cc)
    det["stage_results"] = {}
    for stg, (rel, exp) in STAGE_RESULTS.items():
        d = rjson(rel)
        det["stage_results"][stg] = f"{d.get('result')} {d.get('checks_passed')}"
        checks[f"stage_{stg.lower().replace('-', '_')}_evidence_pass_{exp.split('/')[0]}"] = \
            d.get("result") == "PASS" and d.get("checks_passed") == exp
    for stg, (rel, commit) in ACCEPTED_REGRESSION_EVIDENCE.items():
        d = rjson(rel)
        _, diff = git_cmd(["diff", "--name-only", commit, "--", rel])
        cs = d.get("checks", {})
        det["stage_results"][stg] = f"{d.get('result')} {sum(1 for v in cs.values() if v is True)}/{len(cs)} (accepted at {commit})"
        checks[f"stage_{stg.lower()}_accepted_evidence_pass_unchanged"] = d.get("result") == "PASS" and not diff.strip()
    i18_final = rjson(I18["final"])
    checks["stage_18i_final_evidence_pass_49"] = i18_final["result"] == "PASS" and i18_final["checks_passed"] == "49/49"

    # ---- live read-only reconciliation (in-process; no Stage 18I evidence written)
    c, E, snap, meta, result, proof = live_recheck()
    fps = RC.fingerprints(snap)
    nbs, tfs, aws = snap["netbox"], snap["terraform"], snap["aws"]
    ch = (nbs.get("governed_children") or [{}])[0]
    reg = next((p for p in aws.get("pools", []) if p.get("locale")), {})
    top = next((p for p in aws.get("pools", []) if not p.get("source_fp")), {})
    ipam = next((i for i in aws.get("ipams", []) if i.get("project")), {})
    det["live"] = {"classification": result["classification"], "differences": len(result["differences"]),
                   "auto_remediation": result["auto_remediation"], "fingerprints": fps, "read_only_proof": proof,
                   "matrix": [{k: r[k] for k in ("attribute", "netbox", "terraform", "aws", "result")} for r in result["matrix"]],
                   "out_of_scope_observations": len(result["out_of_scope_observations"])}
    checks["live_three_way_match"] = result["classification"] == R.MATCH and not result["differences"] and \
        result["safe_to_continue"] is True and result["auto_remediation"] is False
    checks["live_read_only_proof"] = proof["read_only"] and proof["aws_write_calls"] == 0 and proof["netbox_write_requests"] == 0
    det["live_three_way"] = {
        "netbox": {"parent": (nbs.get("parent") or {}).get("prefix"), "child": ch.get("prefix"), "status": ch.get("status"),
                   "aws_sync_state": ch.get("aws_sync_state"), "terraform_managed": ch.get("terraform_managed"),
                   "change_ticket": ch.get("change_ticket")},
        "terraform": sorted(tfs.get("managed", {})),
        "aws": {"tier": ipam.get("tier"), "home_region": ipam.get("home_region"), "top_pool": top.get("provisioned_cidrs"),
                "regional_pool": reg.get("provisioned_cidrs"), "regional_locale": reg.get("locale"),
                "project_allocations": [a for p in aws.get("pools", []) for a in p.get("allocations", [])
                                        if a.get("resource_type") != "ipam-pool"],
                "project_vpcs": sum(1 for v in aws.get("vpcs", []) if v.get("project_tagged"))}}
    lt = det["live_three_way"]
    checks["live_netbox_hybrid_reservation_governed"] = lt["netbox"]["parent"] == "10.100.0.0/16" and \
        lt["netbox"]["child"] == "10.100.0.0/20" and lt["netbox"]["status"] == "reserved" and \
        lt["netbox"]["aws_sync_state"] == "synced" and lt["netbox"]["terraform_managed"] is True
    checks["live_aws_ipam_advanced_eu_west_1_child_pools"] = lt["aws"]["tier"] == "advanced" and \
        lt["aws"]["home_region"] == "eu-west-1" and lt["aws"]["top_pool"] == ["10.100.0.0/20"] and \
        lt["aws"]["regional_pool"] == ["10.100.0.0/20"] and lt["aws"]["regional_locale"] == "eu-west-1" and \
        lt["aws"]["project_allocations"] == [] and lt["aws"]["project_vpcs"] == 0

    # ---- Stage 18J-B0 authorised metadata-only presentation correction (pinned evidence)
    B0M = load_module("b0_81", "81-stage18jb0-aws-naming-polish.py")
    pc0, ap0, vf0, au0 = (rjson(B0[k]) for k in ("plan_check", "apply", "verify", "audit"))
    b0_apply_failed = sorted(k for k, v in ap0["checks"].items() if not v)
    nf_live, nf_fix = B0M.normalised_fingerprints(snap), B0M.fixture_normalised_fingerprints()
    live_names = {"ipam": (ipam.get("tags") or {}).get("Name"), "top_level_pool": (top.get("tags") or {}).get("Name"),
                  "regional_pool": (reg.get("tags") or {}).get("Name")}
    det["stage_18jb0"] = {"evidence": B0, "plan_counts": pc0["plan"]["counts"], "plan_sha256": pc0["plan"]["sha256"],
                          "applied_plan_sha256": ap0["applied_plan_sha256"], "apply_failed_checks": b0_apply_failed,
                          "verify": vf0["result"], "netbox_audit": au0["result"],
                          "cooling_model_inconsistent": au0["cooling"]["COOLING_MODEL_INCONSISTENT"],
                          "live_names": live_names, "normalised_fingerprints_live": nf_live,
                          "normalised_fingerprints_18i_fixture": nf_fix, "state_sha256_after_apply": ap0["state"]["sha256_after"]}
    b0_ok = pc0["result"] == "PASS" and pc0["plan"]["counts"]["add"] == pc0["plan"]["counts"]["destroy"] == \
        pc0["plan"]["counts"]["replace"] == 0 and pc0["plan"]["counts"]["change"] == 3 and \
        ap0["applied_plan_sha256"] == pc0["plan"]["sha256"] and b0_apply_failed == [B0_HOUSEKEEPING_CHECK] and \
        vf0["result"] == "PASS" and au0["result"] == "PASS" and au0["cooling"]["COOLING_MODEL_INCONSISTENT"] is False and \
        au0["read_only_proof"]["netbox_write_requests"] == 0
    checks["stage_18jb0_authorised_metadata_correction_evidence_pass"] = b0_ok and live_names == RC.EXPECTED_NAMES
    b0_aws_only_names = live_names == RC.EXPECTED_NAMES and \
        nf_live["aws_observed_excluding_name_sha256"] == nf_fix["aws_observed_excluding_name_sha256"]
    b0_tf_only_names = b0_ok and \
        nf_live["terraform_managed_excluding_name_sha256"] == nf_fix["terraform_managed_excluding_name_sha256"]

    # ---- no new infrastructure since the freeze (the only accepted difference is the authorised 18J-B0 correction)
    rop = rjson(I18["readonly_proof"])
    i18_state = rjson(I18["state_protection"])
    det["since_freeze"] = {"aws_counts_freeze": rop["aws_counts_after"], "aws_counts_now": proof["aws_counts_after"],
                           "state_sha256_freeze": i18_state["state_sha256"], "state_sha256_now": sp["state_sha256"],
                           "netbox_changelog_freeze": rop["netbox_changelog_after"],
                           "netbox_changelog_now": proof["netbox_changelog_after"],
                           "terraform_state_list": meta["terraform_state_list"]}
    checks["no_new_aws_infrastructure_since_freeze"] = proof["aws_counts_after"] == rop["aws_counts_after"] and (
        fps["aws_observed_sha256"] == fpx["aws_observed_sha256"] or b0_aws_only_names)
    checks["no_new_terraform_resources_since_freeze"] = lt["terraform"] == EXPECTED_TF_RESOURCES and (
        (fps["terraform_managed_state_sha256"] == fpx["terraform_managed_state_sha256"] and
         sp["state_sha256"] == i18_state["state_sha256"]) or
        (b0_tf_only_names and sp["state_sha256"] == ap0["state"]["sha256_after"]))
    dels = E.object_change_count(action="delete")
    det["since_freeze"]["netbox_deletes"] = dels
    checks["no_netbox_change_since_freeze"] = proof["netbox_changelog_after"] == rop["netbox_changelog_after"] and \
        dels == 291 and fps["netbox_intent_sha256"] == fpx["netbox_intent_sha256"]
    _, chg = git_cmd(["diff", "--name-only", FREEZE_COMMIT, "--", "05-automation", "terraform"])
    _, new = git_cmd(["ls-files", "--others", "--exclude-standard", "--", "05-automation", "terraform"])
    code_changes = sorted(set(chg.split()) | set(new.split()))
    det["code_changes_since_freeze"] = code_changes
    tf_meta_ok, tf_meta_bad = metadata_only_tf_diff("terraform/aws-vpc-ipam/main.tf")
    det["stage_18jb0"]["main_tf_metadata_only"] = {"ok": tf_meta_ok, "non_metadata_lines": tf_meta_bad}
    b0_tf_changed = set(code_changes) & B0_METADATA_TF
    checks["no_new_infrastructure_or_netbox_code_after_freeze"] = \
        set(code_changes) <= (ALLOWED_CHANGED_CODE | B0_CHANGED_CODE | B0_METADATA_TF) and \
        not [f for f in code_changes if f.endswith((".tf", ".tfvars", ".yaml", ".yml")) and f not in B0_METADATA_TF] and \
        (not b0_tf_changed or (tf_meta_ok and b0_ok))

    # ---- T01-T10 canonical state (live, guarded)
    inv = E.invariants(E.load())
    det["t01_t10_live"] = {k: inv[k] for k in ("canonical_address_set_sha256", "canonical_matches_baseline", "canonical_count",
                                               "canonical_csv_sha256_ok", "prefix14_utilisation", "ip_address_count",
                                               "cable_count", "changelog_total", "changelog_deletes")}
    checks["t01_t10_canonical_state_intact"] = E.t_ok(inv) and inv["canonical_count"] == 120

    # ---- Terraform plan (read-only refresh + diff) and policy analysis
    plan_args = ["plan", "-input=false", "-no-color", "-detailed-exitcode", "-var-file=example.tfvars",
                 f"-var=aws_profile={AWS_PROFILE}", "-out=18j-final.tfplan"]
    R.terraform_guard(plan_args)
    cp, op = sh(["terraform", *plan_args], cwd=ROOT, timeout=900)
    code, o = run_py(["73-stage18h-plan-analysis.py", "--plan", "18j-final.tfplan", "--expect", "noop",
                      "--label", "18j-final-plan-analysis"])
    pn, pn_name = latest("18j-final-plan-analysis-*.json")
    det["terraform_plan"] = {"detailed_exitcode": cp, "no_changes_text": "No changes." in op, "evidence": pn_name,
                             "summary": pn and pn["summary"], "drift_material": pn and pn["drift"]["material"],
                             "drift_benign": pn and pn["drift"]["benign_provider_normalisation"]}
    plan_bin = ROOT / "18j-final.tfplan"
    det["terraform_plan"]["validation_plan_sha256"] = sha256_file(plan_bin) if plan_bin.exists() else None
    if plan_bin.exists():
        plan_bin.unlink()   # validation-only no-op plan; it can hold provider identifiers. Hash and summary are kept.
    det["terraform_plan"]["validation_plan_removed"] = not plan_bin.exists()
    checks["terraform_plan_0_add_0_change_0_destroy"] = cp == 0 and "No changes." in op and code == 0 and bool(pn) and \
        pn["result"] == "PASS" and pn["summary"]["adds"] == pn["summary"]["changes"] == pn["summary"]["destroys"] == 0 and \
        not pn["drift"]["material"]
    sp2 = RC.state_protection(stamp, write_evidence=False)
    checks["terraform_state_unchanged_by_validation"] = sp2["state_sha256"] == sp["state_sha256"] and sp2["hash_match"]
    _, tv = sh(["terraform", "version", "-json"], cwd=ROOT)
    tvj = json.loads(tv) if tv.strip().startswith("{") else {}
    det["terraform"] = {"version": tvj.get("terraform_version"),
                        "aws_provider": (tvj.get("provider_selections") or {}).get("registry.terraform.io/hashicorp/aws")}
    code, _ = sh(["terraform", "fmt", "-check", "-recursive", "-no-color"], cwd=TF)
    checks["terraform_fmt_check"] = code == 0
    for d in (TF / "modules" / "hybrid-ipam-intent", ROOT):
        cv, ov = sh(["terraform", "validate", "-no-color"], cwd=d)
        t1 = tf_tests(d)
        det["terraform"][d.name] = {"validate": ov.strip()[-80:], "test": t1}
        checks[f"terraform_{d.name.replace('-', '_')}_validate_and_tests_pass"] = cv == 0 and t1["exit"] == 0 and \
            t1["failed"] == 0 and t1["passed"] > 0

    # ---- regressions and offline tests
    det["regression"] = {}
    for label, args in (("18d", ["65-stage18de-final-validation.py", "--stage", "18d"]),
                        ("18e", ["65-stage18de-final-validation.py", "--stage", "18e"]),
                        ("18f", ["68-stage18f-final-validation.py"])):
        code, o = run_py(args)
        m = re.search(r"RESULT: (\w+)\s+\((\d+)/(\d+)\)", o)
        det["regression"][label] = m.group(0) if m else o[-200:]
        checks[f"regression_{label}_pass"] = code == 0 and bool(m) and m.group(1) == "PASS" and m.group(2) == m.group(3)
    det["offline_tests"] = {}
    for t in ("test_stage18i.py", "test_stage18h.py", "test_stage18g.py", "test_stage18d_semantics.py"):
        code, o = run_py([t])
        last = (o.strip().splitlines() or [""])[-1]
        det["offline_tests"][t] = last
        checks[f"offline_{t[:-3]}_pass"] = code == 0 and "PASS" in last
    oc_end = E.object_change_count()
    det["netbox_changelog_end"] = oc_end
    checks["netbox_unchanged_after_full_validation"] = oc_end == rop["netbox_changelog_after"]

    # ---- P0 / audit scores
    open_p0 = [r["component"] for r in aud["gap_analysis"] if r["priority"] == "P0" and r["status"] not in ("IMPLEMENTED", "NOT REQUIRED")]
    levels = {m["domain"]: m["level"] for m in aud["maturity_scorecard"]}
    _, aud_diff = git_cmd(["diff", "--name-only", FREEZE_COMMIT, "--", "07-testing/processed/professional-ipam-audit.json",
                      "03-architecture/professional-ipam-gap-analysis.md"])
    det["audit"] = {"open_p0": open_p0, "open_p1": open_p1, "levels": {k: levels.get(k) for k in EXPECTED_MATURITY},
                    "status_summary": aud["status_summary"], "bfc": aud["bfc"]["status"]}
    checks["p0_zero"] = not open_p0
    checks["audit_scores_unchanged_since_freeze"] = all(levels.get(k) == v for k, v in EXPECTED_MATURITY.items()) and \
        not aud_diff.strip()

    # ---- hygiene scans over every current / to-be-committed file
    files = scope_files()
    hist_raw = historical_raw_evidence()
    env_token = None
    envf = PROJECT / ".env"
    if envf.exists():
        for line in envf.read_text(encoding="utf-8", errors="replace").splitlines():
            if line.startswith("NETBOX_" "TOKEN="):
                env_token = line.split("=", 1)[1].strip() or None
    bdir = os.environ.get("IPAM_STATE_BACKUP_DIR") or ""
    btokens = [t for t in {str(Path(bdir).resolve()), Path(bdir).name, bdir} if bdir and len(t) > 4]
    hy = {"files_scanned": 0, "attribution": [], "secrets": [], "netbox_token_value_hits": 0, "aws_identifiers": [],
          "confidentiality": [], "private_paths_current": [], "private_paths_historical_raw_files": set(),
          "backup_location_leaks": []}
    for f in files:
        p = PROJECT / f
        if not p.is_file() or f.lower().endswith(SCAN_SKIP_SUFFIX) or p.stat().st_size > 8_000_000:
            continue
        hy["files_scanned"] += 1
        txt = read_text(p)
        if env_token and env_token in txt:
            hy["netbox_token_value_hits"] += 1
        low = txt.lower()
        if any(t.lower() in low for t in btokens):
            hy["backup_location_leaks"].append(f)
        for n, line in enumerate(txt.splitlines(), 1):
            if ATTR_RX.search(line):
                hy["attribution"].append(f"{f}:{n}")
            for k, rx in SECRET_RX.items():
                if rx.search(line):
                    hy["secrets"].append(f"{f}:{n} [{k}]")
            for k, rx in AWS_ID_RX.items():
                if rx.search(line):
                    hy["aws_identifiers"].append(f"{f}:{n} [{k}]")
            if CONF_RX.search(line):
                hy["confidentiality"].append(f"{f}:{n}")
            if any(t in line for t in PATH_TOKENS):
                if f in hist_raw:
                    hy["private_paths_historical_raw_files"].add(f)
                else:
                    hy["private_paths_current"].append(f"{f}:{n}")
    hy["private_paths_historical_raw_files"] = sorted(hy["private_paths_historical_raw_files"])
    det["hygiene"] = {k: (v if not isinstance(v, list) or len(v) <= 60 else v[:60] + [f"... {len(v) - 60} more"])
                      for k, v in hy.items()}
    checks["attribution_current_material_clean"] = not hy["attribution"]
    checks["secret_scan_clean"] = not hy["secrets"] and hy["netbox_token_value_hits"] == 0
    checks["aws_identifier_scan_clean"] = not hy["aws_identifiers"]
    checks["internal_confidentiality_scan_clean"] = not hy["confidentiality"]
    checks["private_path_scan_current_material_clean"] = not hy["private_paths_current"]
    checks["backup_location_never_published"] = not hy["backup_location_leaks"]

    # commit metadata: subjects, bodies, trailers of every reachable commit
    _, lg = git_cmd(["log", "--all", "--format=%H%x00%B%x01"])
    _, since_rule = git_cmd(["rev-list", "--all", f"^{RULE_COMMIT}~1"])
    since = set(since_rule.split())
    hits = []
    for rec in lg.split("\x01"):
        rec = rec.strip("\n")
        if rec:
            sha, _, body = rec.partition("\x00")
            if ATTR_RX.search(body):
                hits.append(sha)
    det["git_commit_attribution"] = {"commits_scanned": len([r for r in lg.split("\x01") if r.strip()]),
                                     "commits_with_findings": len(hits),
                                     "findings_since_rule": [h[:7] for h in hits if h in since],
                                     "historical_findings_before_rule": [h[:7] for h in hits if h not in since]}
    checks["git_commit_attribution_clean_since_rule"] = not det["git_commit_attribution"]["findings_since_rule"]
    hist_findings = bool(det["git_commit_attribution"]["historical_findings_before_rule"])
    checks["git_history_historical_findings_owner_decision_recorded"] = (not hist_findings) or \
        det["owner_decisions"]["HISTORICAL_GIT_HISTORY_DECISION"] in DECISIONS["HISTORICAL_GIT_HISTORY_DECISION"]
    checks["historical_raw_evidence_local_paths_owner_decision_recorded"] = \
        (not hy["private_paths_historical_raw_files"]) or det["owner_decisions"]["HISTORICAL_RAW_EVIDENCE_LOCAL_PATHS_DECISION"] \
        in DECISIONS["HISTORICAL_RAW_EVIDENCE_LOCAL_PATHS_DECISION"]

    # external private audits (pattern lists and live identifier values are held outside the repository)
    ea, ea_name = latest("18j-attribution-audit-*.json")
    pa, pa_name = latest("18j-privacy-audit-*.json")
    det["external_audits"] = {"attribution": ea_name, "privacy": pa_name,
                              "attribution_counts": ea and {k: v for k, v in ea.items() if k.endswith("_hits")},
                              "privacy_counts": pa and {k: v for k, v in pa.items() if k.endswith("_hits")}}
    checks["external_attribution_audit_current_material_clean"] = bool(ea) and ea["generated_utc"][:10] >= "2026-12-07" and \
        all(ea[k] == 0 for k in ("tracked_current_tree_hits", "staged_file_hits", "filename_hits", "identity_hits",
                                 "submission_artifact_hits"))
    checks["external_privacy_audit_clean"] = bool(pa) and pa["generated_utc"][:10] >= "2026-12-07" and \
        pa.get("live_inventory_available") is True and \
        all(pa[k] == 0 for k in ("aws_secret_hits", "aws_account_identifier_hits", "aws_resource_identifier_hits",
                                 "private_path_hits", "internal_material_hits", "email_address_hits"))

    # ---- provenance records, submission boundary, screenshot record, disposable files
    legacy = det["git_commit_attribution"]["historical_findings_before_rule"]
    legacy_in_history = all(git_cmd(["merge-base", "--is-ancestor", c, "HEAD"])[0] == 0 for c in legacy)
    sm = doc("submission_manifest")
    records = ["GIT_HISTORY_DECISION = KEEP_HISTORY_UNCHANGED_DOCUMENTED",
               f"historical_legacy_commits_with_findings = {len(legacy)}", "history_rewritten = false",
               f"historical_raw_private_path_files = {len(hy['private_paths_historical_raw_files'])}",
               "historical_raw_preserved = true", "included_in_submission_package = false"]
    det["provenance_records"] = {"legacy_commits": legacy, "legacy_commits_still_in_history": legacy_in_history,
                                 "missing_in_freeze_document": [r for r in records if r not in fz],
                                 "missing_in_submission_manifest": [r for r in records if r not in sm]}
    checks["historical_provenance_records_consistent"] = legacy_in_history and \
        not det["provenance_records"]["missing_in_freeze_document"] and \
        not det["provenance_records"]["missing_in_submission_manifest"]
    sm_excluded = set(re.findall(r"^\|\s*`([^`]+)`\s*\|\s*$", sm, re.M))
    hist_set = set(hy["private_paths_historical_raw_files"])
    sm_terms = ("final DOCX", "final PDF", "approved figures", "processed evidence", "final evidence manifest", ".git/",
                "Git history", "private archive", "state backup", "terraform.tfstate", "terraform.tfstate.backup", "*.tfplan",
                ".terraform/", ".env", "AWS CLI configuration", "worklogs", "superseded drafts", "scratchpads", "prompts",
                "chat transcripts", "tool transcripts", "unapproved screenshots", "temporary files", "__pycache__")
    det["submission_manifest"] = {"excluded_files_listed": len(sm_excluded), "historical_raw_files_detected": len(hist_set),
                                  "listed_not_detected": sorted(sm_excluded - hist_set),
                                  "detected_not_listed": sorted(hist_set - sm_excluded),
                                  "missing_terms": [s for s in sm_terms if s not in sm]}
    checks["submission_package_manifest_complete"] = sm_excluded == hist_set and \
        not det["submission_manifest"]["missing_terms"]
    png = PROJECT / IPAM_SCREENSHOT
    pb = png.read_bytes() if png.exists() else b""
    meta, i = [], 8
    while pb and i + 8 <= len(pb):
        n, ctype = int.from_bytes(pb[i:i + 4], "big"), pb[i + 4:i + 8].decode("latin-1")
        if ctype in ("tEXt", "iTXt", "zTXt", "eXIf"):
            meta.append(ctype)
        i += 12 + n
    rec = re.search(r"^IPAM_SCREENSHOT_SHA256 = ([0-9a-f]{64})\s*$", sm, re.M)
    det["ipam_screenshot"] = {"file": IPAM_SCREENSHOT, "sha256": sha256_file(png) if pb else None,
                              "recorded_sha256": rec and rec.group(1), "metadata_chunks": meta,
                              "privacy_record": "CURRENT_IPAM_SCREENSHOT_PRIVACY = PASS" in sm}
    checks["ipam_screenshot_privacy_recorded_for_current_file"] = bool(pb) and bool(rec) and \
        rec.group(1) == det["ipam_screenshot"]["sha256"] and not meta and det["ipam_screenshot"]["privacy_record"]
    disposable = []
    for dp, dns, fns in os.walk(PROJECT):
        rel = Path(dp).relative_to(PROJECT)
        dns[:] = [d for d in dns if d not in WALK_SKIP_DIRS]
        for d in [d for d in dns if d in DISPOSABLE_DIRS]:
            disposable.append((rel / d).as_posix() + "/")
            dns.remove(d)
        disposable += [(rel / f).as_posix() for f in fns if DISPOSABLE_FILE_RX.search(f)]
    det["disposable_files_in_working_tree"] = disposable
    checks["working_tree_free_of_disposable_and_private_files"] = not disposable and \
        det["terraform_plan"]["validation_plan_removed"]

    # ---- final technical baseline (validated values only)
    ok_lineage = {}
    for stg, what, commit in LINEAGE:
        r0, _ = git_cmd(["merge-base", "--is-ancestor", commit, "HEAD"])
        ok_lineage[stg] = r0 == 0
    nbv = E.nb.get("status/").json().get("netbox-version")
    t_status = {}
    for t in sorted(fr["tests"]):
        summ = next((PROJECT / f["path"] for f in fr["tests"][t]["files"] if f["path"].startswith("07-testing/processed/")), None)
        sj = json.loads(summ.read_text(encoding="utf-8")) if summ else {}
        t_status[t] = {"status": "COMPLETED", "result": sj.get("result", "RECORDED"),
                       "evidence_frozen": not [f for f in fr["tests"][t]["files"] if f["path"] in t_bad]}
    baseline = {
        "schema": "final-technical-baseline/v1", "generated_utc": stamp, "generated_by": "05-automation/80-stage18j-final-implementation-validation.py",
        "implementation_end": "Stage 18I", "freeze_document": DOCS["freeze"],
        "commit_lineage": [{"stage": s, "checkpoint": w, "commit": c0, "ancestor_of_head": ok_lineage[s]} for s, w, c0 in LINEAGE],
        "platform": {"netbox_version": nbv, "terraform_version": det["terraform"]["version"],
                     "aws_provider_version": det["terraform"]["aws_provider"], "aws_region": "eu-west-1"},
        "t01_t10": {"tests": t_status, "evidence_freeze_files": len(t_files), "evidence_freeze_hashes_intact": not t_bad,
                    "statistics_recomputed_match": det["t01_t10_statistics"],
                    "canonical_address_set_sha256": inv["canonical_address_set_sha256"],
                    "canonical_matches_baseline": inv["canonical_matches_baseline"]},
        "stage_status": {"18D": det["regression"].get("18d"), "18E": det["regression"].get("18e"),
                         "18F": det["regression"].get("18f"), "18G": f"CLOSED ({det['stage_results']['18G']})",
                         "18H-A": det["stage_results"]["18H-A"], "18H-B": det["stage_results"]["18H-B"],
                         "18I": det["stage_results"]["18I"]},
        "netbox_counts": {"canonical_ip_count": inv["canonical_count"], "ip_address_count": inv["ip_address_count"],
                          "prefix_count": E.count("ipam/prefixes/"), "device_count": E.count("dcim/devices/"),
                          "cable_count": inv["cable_count"], "changelog_total": oc_end, "changelog_deletes": dels},
        "hybrid": {"netbox_parent": lt["netbox"]["parent"], "netbox_child": lt["netbox"]["child"],
                   "netbox_child_status": lt["netbox"]["status"], "aws_sync_state": lt["netbox"]["aws_sync_state"],
                   "aws_region": lt["aws"]["home_region"], "aws_ipam_tier": lt["aws"]["tier"],
                   "aws_pools": {"top_level": lt["aws"]["top_pool"], "regional": lt["aws"]["regional_pool"],
                                 "regional_locale": lt["aws"]["regional_locale"]},
                   "project_vpc_count": lt["aws"]["project_vpcs"], "terraform_resources": lt["terraform"],
                   "reconciliation_result": result["classification"],
                   "reconciliation_read_only": proof["read_only"], "aws_write_calls": proof["aws_write_calls"],
                   "netbox_write_requests": proof["netbox_write_requests"],
                   "terraform_plan": det["terraform_plan"]["summary"],
                   "aws_lifecycle_decision": "KEEP_TEMPORARILY_FOR_FINAL_EVIDENCE_CAPTURE"},
        "snapshot_fingerprints_sha256": fps,
        "audit_52": {"p0_open": len(open_p0), "p1_open": len(open_p1), "p1_open_items": open_p1,
                     "maturity": det["audit"]["levels"], "status_summary": aud["status_summary"]},
        "key_evidence_sha256": {r["path"]: r["sha256"] for r in em},
        "redaction": "no account ID, ARN, AWS resource ID, credential, token, local username or absolute path",
    }
    btxt = json.dumps(baseline, indent=2, sort_keys=True)
    bad = [k for k, rx in {**AWS_ID_RX, "arn": re.compile(r"\bar" r"n:")}.items() if rx.search(btxt)]
    bad += ["private_path" for t in PATH_TOKENS if t in btxt][:1]
    bad += ["absolute_path"] if re.search(r"[A-Za-z]:[\\/]{1,2}[A-Za-z]", btxt) else []
    det["baseline_forbidden_content"] = bad
    checks["final_technical_baseline_safe_and_complete"] = not bad and all(ok_lineage.values()) and nbv == "4.7.1" and \
        baseline["hybrid"]["reconciliation_result"] == "MATCH" and baseline["audit_52"]["p0_open"] == 0

    # ---- result
    for k, v in checks.items():
        out(f"  {'PASS' if v else 'FAIL'}  {k}")
    for k in ("stage_results", "state_protection", "live_three_way", "since_freeze", "t01_t10_live", "terraform_plan",
              "regression", "offline_tests", "audit", "owner_decisions", "git_commit_attribution", "external_audits"):
        out(f"{k}: {json.dumps(det[k], default=str)[:1200]}")
    h = det["hygiene"]
    out(f"hygiene: files={h['files_scanned']} attribution={len(hy['attribution'])} secrets={len(hy['secrets'])} "
        f"token_value_hits={h['netbox_token_value_hits']} aws_identifiers={len(hy['aws_identifiers'])} "
        f"confidentiality={len(hy['confidentiality'])} private_paths_current={len(hy['private_paths_current'])} "
        f"historical_raw_files_with_local_paths={len(hy['private_paths_historical_raw_files'])} "
        f"backup_location_leaks={len(hy['backup_location_leaks'])}")
    for x in hy["attribution"] + hy["secrets"] + hy["aws_identifiers"] + hy["confidentiality"] + hy["private_paths_current"]:
        out(f"    {x}")
    passed = sum(1 for v in checks.values() if v)
    res = "PASS" if passed == len(checks) else "FAIL"
    out(f"RESULT: {res}  ({passed}/{len(checks)})")
    RAW.mkdir(parents=True, exist_ok=True)
    LOGS.mkdir(parents=True, exist_ok=True)
    name = f"18j-final-validation-{stamp}"
    ev = {"stage": "18J-A", "timestamp_utc": stamp, "result": res, "checks_passed": f"{passed}/{len(checks)}",
          "checks": checks, "details": det, "baseline": baseline if res == "PASS" else None}
    payload = json.dumps(ev, indent=2, sort_keys=True, default=str) + "\n"
    (RAW / f"{name}.json").write_text(payload, encoding="utf-8")
    (LOGS / f"{name}.txt").write_text("\n".join(LOG) + "\n", encoding="utf-8")
    if res == "PASS":
        PROCESSED.write_text(payload, encoding="utf-8")
        BASELINE.write_text(btxt + "\n", encoding="utf-8")
        out(f"Baseline: {BASELINE.relative_to(PROJECT).as_posix()}")
    out(f"Evidence: {(RAW / (name + '.json')).relative_to(PROJECT).as_posix()}")
    sys.exit(0 if res == "PASS" else 1)


if __name__ == "__main__":
    main()
