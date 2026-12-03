"""
T05 - Invalid subnet allocation: controlled failure injection (RUN).

Follows the precheck in 38-t05-invalid-subnet-precheck.py.

Manual flat file:
    10.20.31.10 is appended to an ISOLATED working copy of the CSV while
    declaring prefix 10.20.30.0/24. The flat file accepts the row; a
    post-write validation pass then identifies the membership mismatch.

Centralised workflow:
    The authoritative prefix (NetBox Prefix ID 14) is retrieved from the
    NetBox REST API, the candidate's membership is validated against it,
    and the allocation is BLOCKED BEFORE any POST. No NetBox write is
    attempted for the invalid candidate.

Scope note recorded in the evidence: the pre-POST block is enforced by
the centralised workflow using NetBox as the authoritative source. This
test does not claim that NetBox itself rejects standalone IP objects
outside a managed prefix.

Writes (new files only, refuses to overwrite):
    07-testing/raw/t05-invalid-subnet-result.json
    07-testing/raw/t05-manual-invalid-subnet-working-copy.csv
    07-testing/processed/t05-invalid-subnet-summary.json
Production CSV and NetBox remain unchanged (verified before/after).
"""

import csv
import hashlib
import ipaddress
import json
import os
import shutil
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import requests
from dotenv import load_dotenv


PROJECT = Path(__file__).resolve().parent.parent
CSV_FILE = PROJECT / "06-baseline" / "manual-ipam.csv"
RAW_DIR = PROJECT / "07-testing" / "raw"
PROCESSED_DIR = PROJECT / "07-testing" / "processed"

PRECHECK_FILE = RAW_DIR / "t05-invalid-subnet-precheck.json"
WORKING_COPY = RAW_DIR / "t05-manual-invalid-subnet-working-copy.csv"
RAW_FILE = RAW_DIR / "t05-invalid-subnet-result.json"
SUMMARY_FILE = PROCESSED_DIR / "t05-invalid-subnet-summary.json"

TARGET_PREFIX = ipaddress.ip_network("10.20.30.0/24")
NETBOX_PREFIX_ID = 14
INVALID_CANDIDATE = ipaddress.ip_address("10.20.31.10")
EXPECTED_ALLOCATIONS = 120
CSV_HEADERS = ["ip_address", "prefix", "status", "description",
               "test_id", "method"]


def abort(message):
    print()
    print(f"ERROR: {message}")
    sys.exit(1)


def utc_now():
    return datetime.now(timezone.utc).isoformat()


def elapsed_ms(start_ns, end_ns):
    return round((end_ns - start_ns) / 1_000_000, 4)


def sha256_file(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


load_dotenv(PROJECT / ".env", override=True)
NETBOX_URL = os.getenv("NETBOX_URL", "").strip().rstrip("/")
NETBOX_TOKEN = os.getenv("NETBOX_TOKEN", "").strip()

if not NETBOX_URL:
    abort("NETBOX_URL missing.")
if not NETBOX_TOKEN:
    abort("NETBOX_TOKEN missing.")
if not CSV_FILE.exists():
    abort(f"CSV baseline missing: {CSV_FILE}")
if not PRECHECK_FILE.exists():
    abort("T05 precheck evidence missing - run 38-t05-invalid-subnet-precheck.py first.")
for existing in (RAW_FILE, SUMMARY_FILE, WORKING_COPY):
    if existing.exists():
        abort(f"Evidence already exists, refusing to overwrite: {existing}")

session = requests.Session()
session.headers.update({"Authorization": f"Bearer {NETBOX_TOKEN}",
                        "Accept": "application/json"})


def csv_rows(path):
    with Path(path).open("r", encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def csv_prefix_count(path):
    count = 0
    for row in csv_rows(path):
        try:
            if ipaddress.ip_address(row.get("ip_address", "").strip()) in TARGET_PREFIX:
                count += 1
        except ValueError:
            pass
    return count


def netbox_prefix_count():
    response = session.get(f"{NETBOX_URL}/api/ipam/ip-addresses/",
                           params={"parent": str(TARGET_PREFIX), "limit": 1},
                           timeout=30)
    if response.status_code != 200:
        abort(f"NetBox count failed: HTTP {response.status_code}")
    return int(response.json()["count"])


def netbox_candidate_count():
    response = session.get(f"{NETBOX_URL}/api/ipam/ip-addresses/",
                           params={"address": str(INVALID_CANDIDATE), "limit": 1},
                           timeout=30)
    if response.status_code != 200:
        abort(f"NetBox candidate lookup failed: HTTP {response.status_code}")
    return int(response.json()["count"])


print("=" * 104)
print("T05 INVALID SUBNET ALLOCATION - CONTROLLED FAILURE INJECTION")
print("=" * 104)
print()
print("Production CSV write : DISABLED (isolated working copy only)")
print("NetBox GET           : ENABLED")
print("NetBox POST          : DISABLED for invalid candidate")
print("NetBox DELETE        : DISABLED")

# ------------------------------------------------------------------
# [1] Baseline
# ------------------------------------------------------------------
print()
print("[1] BASELINE")
csv_sha_before = sha256_file(CSV_FILE)
csv_count_before = csv_prefix_count(CSV_FILE)
nb_count_before = netbox_prefix_count()
nb_candidate_before = netbox_candidate_count()
print(f"Production CSV SHA256      : {csv_sha_before}")
print(f"CSV allocations in prefix  : {csv_count_before}")
print(f"NetBox allocations         : {nb_count_before}")
print(f"NetBox objects for {INVALID_CANDIDATE}: {nb_candidate_before}")
if csv_count_before != EXPECTED_ALLOCATIONS or nb_count_before != EXPECTED_ALLOCATIONS:
    abort("Baseline is not the expected 120-address dataset.")
if nb_candidate_before != 0:
    abort("Invalid candidate already exists in NetBox - stopping.")
print("PASS: baseline matches the precheck")

# ------------------------------------------------------------------
# [2] Manual flat file - isolated working copy
# ------------------------------------------------------------------
print()
print("[2] MANUAL CSV - ISOLATED WORKING COPY")
shutil.copyfile(CSV_FILE, WORKING_COPY)

injected = {"ip_address": str(INVALID_CANDIDATE), "prefix": str(TARGET_PREFIX),
            "status": "allocated",
            "description": "T05 invalid-subnet injection (isolated copy)",
            "test_id": "T05", "method": "manual-csv"}

write_start = utc_now()
w0 = time.perf_counter_ns()
with WORKING_COPY.open("a", encoding="utf-8", newline="") as handle:
    csv.DictWriter(handle, fieldnames=CSV_HEADERS).writerow(injected)
w1 = time.perf_counter_ns()
write_end = utc_now()

rows_after_write = csv_rows(WORKING_COPY)
write_accepted = any(r.get("ip_address") == str(INVALID_CANDIDATE) for r in rows_after_write)

# Post-write validation: every row's address must be inside its declared prefix.
detect_start = utc_now()
d0 = time.perf_counter_ns()
mismatches = []
for line_number, row in enumerate(rows_after_write, start=2):
    try:
        address = ipaddress.ip_address(row["ip_address"].strip())
        declared = ipaddress.ip_network(row["prefix"].strip(), strict=True)
    except ValueError as exc:
        mismatches.append({"line": line_number, "row": row, "reason": f"parse error: {exc}"})
        continue
    if address not in declared:
        mismatches.append({"line": line_number, "ip_address": str(address),
                           "declared_prefix": str(declared),
                           "reason": "address outside declared prefix"})
d1 = time.perf_counter_ns()
detect_end = utc_now()
detected = any(m.get("ip_address") == str(INVALID_CANDIDATE) for m in mismatches)

print(f"Invalid row written        : {write_accepted}")
print(f"Write elapsed              : {elapsed_ms(w0, w1)} ms")
print(f"Post-write mismatches      : {len(mismatches)}")
print(f"Candidate detected         : {detected}")
print(f"Detection elapsed          : {elapsed_ms(d0, d1)} ms")
print(f"Working copy               : {WORKING_COPY.name}")

# ------------------------------------------------------------------
# [3] Centralised workflow - validate against authoritative prefix
# ------------------------------------------------------------------
print()
print("[3] CENTRALISED WORKFLOW - AUTHORITATIVE PREFIX VALIDATION")
nb_start = utc_now()
n0 = time.perf_counter_ns()
response = session.get(f"{NETBOX_URL}/api/ipam/prefixes/{NETBOX_PREFIX_ID}/", timeout=30)
n1 = time.perf_counter_ns()
if response.status_code != 200:
    abort(f"Authoritative prefix lookup failed: HTTP {response.status_code}")
prefix_record = response.json()
authoritative = ipaddress.ip_network(prefix_record["prefix"])
if authoritative != TARGET_PREFIX:
    abort(f"Prefix ID {NETBOX_PREFIX_ID} is {authoritative}, expected {TARGET_PREFIX}.")
is_member = INVALID_CANDIDATE in authoritative
blocked = not is_member
post_attempted = False          # the workflow never POSTs a non-member
n2 = time.perf_counter_ns()
nb_end = utc_now()

print(f"Authoritative prefix       : {authoritative} (ID {prefix_record['id']})")
print(f"Prefix status / VRF        : {(prefix_record.get('status') or {}).get('value')} / "
      f"{(prefix_record.get('vrf') or {}).get('name', 'Global')}")
print(f"Candidate is member        : {is_member}")
print(f"Allocation blocked pre-POST: {blocked}")
print(f"NetBox POST attempted      : {post_attempted}")
print(f"Prefix lookup elapsed      : {elapsed_ms(n0, n1)} ms")
print(f"Lookup + validation elapsed: {elapsed_ms(n0, n2)} ms")

# ------------------------------------------------------------------
# [4] Integrity
# ------------------------------------------------------------------
print()
print("[4] INTEGRITY")
csv_sha_after = sha256_file(CSV_FILE)
nb_count_after = netbox_prefix_count()
nb_candidate_after = netbox_candidate_count()
production_unchanged = csv_sha_after == csv_sha_before
netbox_unchanged = nb_count_after == nb_count_before and nb_candidate_after == 0
print(f"Production CSV unchanged   : {production_unchanged}")
print(f"NetBox allocations after   : {nb_count_after}")
print(f"NetBox objects for {INVALID_CANDIDATE}: {nb_candidate_after}")
print(f"NetBox unchanged           : {netbox_unchanged}")

passed = (write_accepted and detected and blocked and not post_attempted
          and production_unchanged and netbox_unchanged)

# ------------------------------------------------------------------
# [5] Evidence
# ------------------------------------------------------------------
result = {
    "test_id": "T05",
    "test_name": "Invalid subnet allocation",
    "authoritative_prefix": str(TARGET_PREFIX),
    "netbox_prefix_id": NETBOX_PREFIX_ID,
    "invalid_candidate": str(INVALID_CANDIDATE),
    "baseline_count": EXPECTED_ALLOCATIONS,
    "manual_csv": {
        "working_copy": WORKING_COPY.name,
        "invalid_write_accepted": write_accepted,
        "prevented": not write_accepted,
        "detected": detected,
        "detection_stage": "post-write",
        "mismatches_found": mismatches,
        "write_start_timestamp": write_start,
        "write_end_timestamp": write_end,
        "write_elapsed_ms": elapsed_ms(w0, w1),
        "detection_start_timestamp": detect_start,
        "detection_end_timestamp": detect_end,
        "detection_elapsed_ms": elapsed_ms(d0, d1),
    },
    "centralised_workflow": {
        "authoritative_prefix_retrieved": str(authoritative),
        "prefix_status": (prefix_record.get("status") or {}).get("value"),
        "prefix_vrf": (prefix_record.get("vrf") or {}).get("name"),
        "candidate_is_member": is_member,
        "prevented": blocked,
        "detected": blocked,
        "detection_stage": "pre-POST validation",
        "netbox_post_attempted": post_attempted,
        "start_timestamp": nb_start,
        "end_timestamp": nb_end,
        "prefix_lookup_elapsed_ms": elapsed_ms(n0, n1),
        "lookup_and_validation_elapsed_ms": elapsed_ms(n0, n2),
        "scope_note": ("Blocking is enforced by the centralised workflow using NetBox as "
                       "the authoritative source. This test does not claim that NetBox "
                       "itself rejects standalone IP objects outside a managed prefix."),
    },
    "integrity": {
        "production_csv_sha256_before": csv_sha_before,
        "production_csv_sha256_after": csv_sha_after,
        "production_csv_unchanged": production_unchanged,
        "netbox_allocation_count_before": nb_count_before,
        "netbox_allocation_count_after": nb_count_after,
        "netbox_candidate_objects_after": nb_candidate_after,
        "netbox_unchanged": netbox_unchanged,
    },
    "result": "PASS" if passed else "FAIL",
}
RAW_FILE.write_text(json.dumps(result, indent=2), encoding="utf-8")

summary = {
    "test_id": "T05",
    "manual_csv": {"prevention": not write_accepted, "detection": detected,
                   "stage": "post-write"},
    "netbox": {"prevention": blocked, "detection": blocked,
               "stage": "pre-POST validation against authoritative prefix",
               "post_attempted": post_attempted},
    "result": result["result"],
    "conclusion": (
        "The flat CSV accepted an address outside its declared subnet and the error was "
        "only found by post-write validation, whereas the centralised workflow validated "
        "the candidate against the authoritative NetBox prefix and blocked it before any "
        "API write." if passed else
        "One or more expected outcomes were not observed - see raw evidence."),
}
PROCESSED_DIR.mkdir(parents=True, exist_ok=True)
SUMMARY_FILE.write_text(json.dumps(summary, indent=2), encoding="utf-8")

print()
print("[5] EVIDENCE")
print(f"Raw      : {RAW_FILE}")
print(f"Summary  : {SUMMARY_FILE}")
print()
print("=" * 104)
print(f"T05 INVALID SUBNET EXPERIMENT: {result['result']}")
print("=" * 104)
if not passed:
    sys.exit(2)
