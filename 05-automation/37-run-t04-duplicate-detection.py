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

SETTING_FILE = (
    PROJECT
    / "08-evidence"
    / "logs"
    / "t04-global-unique-setting.txt"
)

PREFIX = ipaddress.ip_network("10.20.30.0/24")
DUPLICATE = ipaddress.ip_address("10.20.30.150")
EXPECTED_COUNT = 120

DESCRIPTION = (
    "T04 deliberate duplicate IP "
    "failure-injection experiment"
)

load_dotenv(PROJECT / ".env", override=True)

NETBOX_URL = os.getenv(
    "NETBOX_URL", ""
).strip().rstrip("/")

NETBOX_TOKEN = os.getenv(
    "NETBOX_TOKEN", ""
).strip()


def abort(message):
    print()
    print(f"ERROR: {message}")
    sys.exit(1)


def utc_now():
    return datetime.now(
        timezone.utc
    ).isoformat()


def sha256_file(path):
    return hashlib.sha256(
        path.read_bytes()
    ).hexdigest()


if not NETBOX_URL:
    abort("NETBOX_URL missing.")

if not NETBOX_TOKEN:
    abort("NETBOX_TOKEN missing.")

if not CSV_FILE.exists():
    abort("manual-ipam.csv missing.")

if not SETTING_FILE.exists():
    abort(
        "t04-global-unique-setting.txt missing."
    )


setting_text = SETTING_FILE.read_text(
    encoding="utf-8",
    errors="replace",
)

if "ENFORCE_GLOBAL_UNIQUE=True" not in setting_text:
    abort(
        "ENFORCE_GLOBAL_UNIQUE=True "
        "has not been verified."
    )


RAW_DIR.mkdir(
    parents=True,
    exist_ok=True,
)

PROCESSED_DIR.mkdir(
    parents=True,
    exist_ok=True,
)


session = requests.Session()

session.headers.update({
    "Authorization": f"Bearer {NETBOX_TOKEN}",
    "Accept": "application/json",
    "Content-Type": "application/json",
})


def get_netbox_records():
    response = session.get(
        f"{NETBOX_URL}/api/ipam/ip-addresses/",
        params={
            "parent": str(PREFIX),
        },
        timeout=30,
    )

    if response.status_code != 200:
        abort(
            "NetBox lookup failed: "
            f"HTTP {response.status_code}"
        )

    payload = response.json()
    records = list(
        payload.get("results", [])
    )

    next_url = payload.get("next")

    while next_url:
        response = session.get(
            next_url,
            timeout=30,
        )

        if response.status_code != 200:
            abort(
                "NetBox pagination failed."
            )

        payload = response.json()

        records.extend(
            payload.get("results", [])
        )

        next_url = payload.get("next")

    return records


def netbox_addresses():
    result = []

    for item in get_netbox_records():
        raw = item.get("address")

        if not raw:
            continue

        address = (
            ipaddress.ip_interface(raw).ip
        )

        if address in PREFIX:
            result.append(address)

    return result


print("=" * 104)
print(
    "T04 DUPLICATE IP DETECTION "
    "FAILURE-INJECTION EXPERIMENT"
)
print("=" * 104)

print()
print("Global uniqueness      : VERIFIED TRUE")
print("Production CSV write   : DISABLED")
print("Isolated CSV write     : ENABLED")
print("NetBox duplicate POST  : ENABLED")
print("NetBox PATCH           : DISABLED")
print("NetBox DELETE          : DISABLED")


# ------------------------------------------------------------
# 1. Baseline
# ------------------------------------------------------------

print()
print("[1] BASELINE VALIDATION")

with CSV_FILE.open(
    "r",
    encoding="utf-8-sig",
    newline="",
) as handle:

    reader = csv.DictReader(handle)

    headers = reader.fieldnames or []
    rows = list(reader)


csv_addresses = []

for row in rows:
    raw = str(
        row.get("ip_address", "")
    ).strip()

    if not raw:
        continue

    address = ipaddress.ip_address(raw)

    if address in PREFIX:
        csv_addresses.append(address)


if len(csv_addresses) != EXPECTED_COUNT:
    abort(
        "CSV does not contain exactly "
        "120 target-prefix allocations."
    )


if len(set(csv_addresses)) != EXPECTED_COUNT:
    abort(
        "CSV baseline already contains "
        "duplicates."
    )


if csv_addresses.count(DUPLICATE) != 1:
    abort(
        f"{DUPLICATE} must exist "
        "exactly once in CSV."
    )


nb_before = netbox_addresses()


if len(nb_before) != EXPECTED_COUNT:
    abort(
        "NetBox does not contain exactly "
        "120 target-prefix allocations."
    )


if len(set(nb_before)) != EXPECTED_COUNT:
    abort(
        "NetBox baseline already "
        "contains duplicates."
    )


if nb_before.count(DUPLICATE) != 1:
    abort(
        f"{DUPLICATE} must exist "
        "exactly once in NetBox."
    )


if set(csv_addresses) != set(nb_before):
    abort(
        "CSV and NetBox baselines differ."
    )


production_csv_hash_before = (
    sha256_file(CSV_FILE)
)


print("PASS: CSV allocations = 120")
print("PASS: NetBox allocations = 120")
print("PASS: datasets are equivalent")
print(
    f"PASS: {DUPLICATE} exists "
    "exactly once"
)


# ------------------------------------------------------------
# 2. Flat CSV failure injection
# ------------------------------------------------------------

print()
print("[2] MANUAL CSV FAILURE INJECTION")


working_copy = (
    RAW_DIR
    / "t04-manual-duplicate-working-copy.csv"
)


shutil.copy2(
    CSV_FILE,
    working_copy,
)


csv_start = utc_now()
csv_start_ns = time.perf_counter_ns()


with working_copy.open(
    "a",
    encoding="utf-8",
    newline="",
) as handle:

    writer = csv.DictWriter(
        handle,
        fieldnames=headers,
    )

    writer.writerow({
        "ip_address":
            str(DUPLICATE),

        "prefix":
            str(PREFIX),

        "status":
            "allocated",

        "description":
            DESCRIPTION,

        "test_id":
            "T04",

        "method":
            "manual-csv-failure-injection",
    })

    handle.flush()


csv_write_ms = (
    time.perf_counter_ns()
    - csv_start_ns
) / 1_000_000

csv_end = utc_now()


with working_copy.open(
    "r",
    encoding="utf-8-sig",
    newline="",
) as handle:

    injected_rows = list(
        csv.DictReader(handle)
    )


injected_addresses = [
    ipaddress.ip_address(
        row["ip_address"]
    )
    for row in injected_rows
    if row.get("ip_address")
]


duplicate_count = (
    injected_addresses.count(
        DUPLICATE
    )
)


if duplicate_count != 2:
    abort(
        "CSV duplicate injection "
        "did not create count=2."
    )


print(
    "PASS: flat CSV accepted "
    "duplicate write"
)

print(
    f"{DUPLICATE} count after write : "
    f"{duplicate_count}"
)

print(
    f"Write elapsed                  : "
    f"{csv_write_ms:.3f} ms"
)

print(
    "Conflict prevention            : NO"
)


# ------------------------------------------------------------
# 3. Detect duplicate after write
# ------------------------------------------------------------

print()
print("[3] MANUAL POST-WRITE DETECTION")


detect_start = utc_now()
detect_start_ns = time.perf_counter_ns()

seen = set()
duplicates = set()

for address in injected_addresses:
    if address in seen:
        duplicates.add(address)

    seen.add(address)


detect_ms = (
    time.perf_counter_ns()
    - detect_start_ns
) / 1_000_000

detect_end = utc_now()


if DUPLICATE not in duplicates:
    abort(
        "Duplicate scan failed."
    )


print(
    f"PASS: detected duplicate "
    f"{DUPLICATE}"
)

print(
    f"Detection elapsed              : "
    f"{detect_ms:.3f} ms"
)

print(
    "Detection stage                : "
    "POST-WRITE"
)


# ------------------------------------------------------------
# 4. NetBox duplicate attempt
# ------------------------------------------------------------

print()
print("[4] NETBOX FAILURE INJECTION")


nb_start = utc_now()
nb_start_ns = time.perf_counter_ns()


response = session.post(
    f"{NETBOX_URL}/api/ipam/ip-addresses/",
    json={
        "address":
            f"{DUPLICATE}/{PREFIX.prefixlen}",

        "status":
            "active",

        "description":
            DESCRIPTION,
    },
    timeout=30,
)


nb_elapsed_ms = (
    time.perf_counter_ns()
    - nb_start_ns
) / 1_000_000

nb_end = utc_now()


print(
    f"HTTP status                    : "
    f"{response.status_code}"
)

print(
    f"Response elapsed               : "
    f"{nb_elapsed_ms:.3f} ms"
)


try:
    error_response = response.json()

except ValueError:
    error_response = {
        "raw": response.text[:3000]
    }


if response.status_code != 400:
    abort(
        "Expected duplicate rejection "
        "HTTP 400 but received "
        f"{response.status_code}."
    )


print(
    "PASS: NetBox rejected "
    "duplicate before commit"
)

print(
    "Conflict prevention            : YES"
)

print(
    "Detection stage                : PRE-COMMIT"
)


# ------------------------------------------------------------
# 5. Integrity validation
# ------------------------------------------------------------

print()
print("[5] STATE INTEGRITY")


nb_after = netbox_addresses()


if len(nb_after) != EXPECTED_COUNT:
    abort(
        "NetBox allocation count "
        "changed after rejected POST."
    )


if nb_after.count(DUPLICATE) != 1:
    abort(
        "Duplicate candidate count "
        "changed in NetBox."
    )


production_csv_hash_after = (
    sha256_file(CSV_FILE)
)


if (
    production_csv_hash_before
    != production_csv_hash_after
):
    abort(
        "Production CSV was modified."
    )


if set(nb_before) != set(nb_after):
    abort(
        "NetBox state changed."
    )


print(
    "PASS: NetBox allocations still = 120"
)

print(
    f"PASS: NetBox {DUPLICATE} "
    "count still = 1"
)

print(
    "PASS: production CSV hash unchanged"
)

print(
    "PASS: duplicate exists only "
    "in isolated CSV evidence"
)


# ------------------------------------------------------------
# 6. Evidence
# ------------------------------------------------------------

print()
print("[6] EVIDENCE")


result = {
    "test_id":
        "T04",

    "test_name":
        "Duplicate IP detection",

    "prefix":
        str(PREFIX),

    "duplicate_candidate":
        str(DUPLICATE),

    "baseline_count":
        EXPECTED_COUNT,

    "global_uniqueness":
        True,

    "manual_csv": {
        "working_copy":
            str(working_copy),

        "duplicate_write_accepted":
            True,

        "duplicate_count_after_write":
            duplicate_count,

        "prevented":
            False,

        "detected":
            True,

        "detection_stage":
            "post-write",

        "write_start_timestamp":
            csv_start,

        "write_end_timestamp":
            csv_end,

        "write_elapsed_ms":
            csv_write_ms,

        "detection_start_timestamp":
            detect_start,

        "detection_end_timestamp":
            detect_end,

        "detection_elapsed_ms":
            detect_ms,
    },

    "netbox": {
        "duplicate_post_rejected":
            True,

        "http_status":
            response.status_code,

        "prevented":
            True,

        "detected":
            True,

        "detection_stage":
            "pre-commit",

        "start_timestamp":
            nb_start,

        "end_timestamp":
            nb_end,

        "elapsed_ms":
            nb_elapsed_ms,

        "error_response":
            error_response,

        "allocation_count_before":
            len(nb_before),

        "allocation_count_after":
            len(nb_after),
    },

    "integrity": {
        "production_csv_sha256_before":
            production_csv_hash_before,

        "production_csv_sha256_after":
            production_csv_hash_after,

        "production_csv_unchanged":
            True,

        "netbox_unchanged":
            True,
    },
}


raw_file = (
    RAW_DIR
    / "t04-duplicate-detection-result.json"
)

raw_file.write_text(
    json.dumps(
        result,
        indent=2,
    ),
    encoding="utf-8",
)


summary = {
    "test_id":
        "T04",

    "manual_csv": {
        "prevention":
            False,

        "detection":
            True,

        "stage":
            "post-write",
    },

    "netbox": {
        "prevention":
            True,

        "detection":
            True,

        "stage":
            "pre-commit",

        "http_status":
            response.status_code,
    },

    "conclusion":
        (
            "The flat CSV accepted the "
            "conflicting allocation and "
            "required post-write validation, "
            "whereas centralized NetBox IPAM "
            "rejected the duplicate before "
            "commit."
        ),
}


summary_file = (
    PROCESSED_DIR
    / "t04-duplicate-detection-summary.json"
)

summary_file.write_text(
    json.dumps(
        summary,
        indent=2,
    ),
    encoding="utf-8",
)


print(
    f"Raw evidence : {raw_file}"
)

print(
    f"Summary      : {summary_file}"
)


print()
print("[7] RESULT")

print()
print("Manual CSV")
print("  Duplicate write     : ACCEPTED")
print("  Conflict prevention : FAIL")
print("  Detection           : POST-WRITE")

print()
print("NetBox")
print("  Duplicate POST      : REJECTED")
print("  Conflict prevention : PASS")
print("  Detection           : PRE-COMMIT")


print()
print("=" * 104)
print(
    "T04 DUPLICATE DETECTION "
    "EXPERIMENT: PASS"
)
print(
    "PASS: centralized IPAM prevented "
    "the conflicting allocation"
)
print(
    "PASS: flat CSV demonstrated no "
    "intrinsic uniqueness enforcement"
)
print(
    "PASS: production datasets "
    "remain unchanged"
)
print("=" * 104)
