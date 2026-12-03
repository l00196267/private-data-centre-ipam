import csv
import hashlib
import ipaddress
import json
import os
import sys
from pathlib import Path

import requests
from dotenv import load_dotenv


PROJECT = Path(__file__).resolve().parent.parent

CSV_FILE = (
    PROJECT
    / "06-baseline"
    / "manual-ipam.csv"
)

RAW_DIR = (
    PROJECT
    / "07-testing"
    / "raw"
)

TARGET_PREFIX = ipaddress.ip_network(
    "10.20.30.0/24"
)

BASELINE_START = ipaddress.ip_address(
    "10.20.30.100"
)

BASELINE_END = ipaddress.ip_address(
    "10.20.30.219"
)

DUPLICATE_CANDIDATE = (
    ipaddress.ip_address(
        "10.20.30.150"
    )
)

EXPECTED_ALLOCATIONS = 120


load_dotenv(
    PROJECT / ".env",
    override=True,
)

NETBOX_URL = (
    os.getenv("NETBOX_URL", "")
    .strip()
    .rstrip("/")
)

NETBOX_TOKEN = (
    os.getenv("NETBOX_TOKEN", "")
    .strip()
)


def abort(message):

    print()
    print(f"ERROR: {message}")
    sys.exit(1)


if not NETBOX_URL:
    abort("NETBOX_URL missing.")

if not NETBOX_TOKEN:
    abort("NETBOX_TOKEN missing.")

if not CSV_FILE.exists():
    abort(
        f"CSV baseline missing: "
        f"{CSV_FILE}"
    )


RAW_DIR.mkdir(
    parents=True,
    exist_ok=True,
)


session = requests.Session()

session.headers.update({
    "Authorization":
        f"Bearer {NETBOX_TOKEN}",

    "Accept":
        "application/json",
})


def canonical_hash(addresses):

    canonical = "\n".join(
        str(address)
        for address in sorted(
            addresses,
            key=int,
        )
    )

    return hashlib.sha256(
        canonical.encode(
            "utf-8"
        )
    ).hexdigest()


def get_netbox_records():

    response = session.get(
        (
            f"{NETBOX_URL}"
            "/api/ipam/ip-addresses/"
        ),
        params={
            "parent":
                str(
                    TARGET_PREFIX
                ),
        },
        timeout=30,
    )


    if response.status_code != 200:

        abort(
            "NetBox lookup failed: "
            f"HTTP "
            f"{response.status_code}"
        )


    payload = response.json()

    records = list(
        payload.get(
            "results",
            []
        )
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
            payload.get(
                "results",
                []
            )
        )

        next_url = payload.get(
            "next"
        )


    return records


print("=" * 104)
print(
    "T04 DUPLICATE DETECTION "
    "CONTROLLED EXPERIMENT PRECHECK"
)
print("=" * 104)

print()
print("MODE: READ-ONLY")
print("CSV write             : DISABLED")
print("NetBox GET            : ENABLED")
print("NetBox POST           : DISABLED")
print("NetBox PATCH          : DISABLED")
print("NetBox DELETE         : DISABLED")


# ============================================================
# Expected baseline
# ============================================================

expected_set = {
    ipaddress.ip_address(value)
    for value in range(
        int(BASELINE_START),
        int(BASELINE_END) + 1,
    )
}


if len(expected_set) != EXPECTED_ALLOCATIONS:

    abort(
        "Expected baseline does not "
        "contain 120 addresses."
    )


print()
print("[1] EXPECTED BASELINE")

print(
    f"Prefix              : "
    f"{TARGET_PREFIX}"
)

print(
    f"Expected allocations: "
    f"{EXPECTED_ALLOCATIONS}"
)

print(
    f"Expected range      : "
    f"{BASELINE_START} - "
    f"{BASELINE_END}"
)

print(
    f"Duplicate candidate : "
    f"{DUPLICATE_CANDIDATE}"
)


# ============================================================
# CSV baseline
# ============================================================

print()
print("[2] MANUAL CSV BASELINE")


with CSV_FILE.open(
    "r",
    encoding="utf-8-sig",
    newline="",
) as handle:

    reader = csv.DictReader(
        handle
    )

    headers = (
        reader.fieldnames
        or []
    )

    rows = list(reader)


csv_addresses = []


for line_number, row in enumerate(
    rows,
    start=2,
):

    raw = str(
        row.get(
            "ip_address",
            "",
        )
    ).strip()


    if not raw:

        continue


    try:

        address = (
            ipaddress.ip_address(
                raw
            )
        )

    except ValueError:

        abort(
            f"Invalid CSV IP on line "
            f"{line_number}: {raw}"
        )


    if address in TARGET_PREFIX:

        csv_addresses.append(
            address
        )


csv_set = set(
    csv_addresses
)


csv_duplicates = {
    address
    for address in csv_set
    if csv_addresses.count(
        address
    ) > 1
}


if csv_duplicates:

    abort(
        "CSV baseline already contains "
        "duplicate addresses: "
        + ", ".join(
            str(item)
            for item in sorted(
                csv_duplicates,
                key=int,
            )
        )
    )


if csv_set != expected_set:

    abort(
        "CSV baseline does not match "
        "expected 120-address dataset."
    )


candidate_csv_count = (
    csv_addresses.count(
        DUPLICATE_CANDIDATE
    )
)


if candidate_csv_count != 1:

    abort(
        "Duplicate candidate must "
        "exist exactly once in CSV."
    )


print(
    f"CSV rows in prefix     : "
    f"{len(csv_addresses)}"
)

print(
    f"Unique CSV addresses   : "
    f"{len(csv_set)}"
)

print(
    f"Existing duplicates    : "
    f"{len(csv_duplicates)}"
)

print(
    f"{DUPLICATE_CANDIDATE} count : "
    f"{candidate_csv_count}"
)

print(
    "PASS: CSV baseline is clean"
)


# ============================================================
# NetBox baseline
# ============================================================

print()
print("[3] NETBOX BASELINE")


netbox_records = (
    get_netbox_records()
)

netbox_addresses = []


for item in netbox_records:

    raw = item.get(
        "address"
    )

    if not raw:
        continue


    address = (
        ipaddress.ip_interface(
            raw
        ).ip
    )


    if address in TARGET_PREFIX:

        netbox_addresses.append(
            address
        )


netbox_set = set(
    netbox_addresses
)


netbox_duplicates = {
    address
    for address in netbox_set
    if netbox_addresses.count(
        address
    ) > 1
}


if netbox_duplicates:

    abort(
        "NetBox baseline already "
        "contains duplicate IP objects."
    )


if netbox_set != expected_set:

    abort(
        "NetBox baseline does not "
        "match expected dataset."
    )


candidate_netbox_count = (
    netbox_addresses.count(
        DUPLICATE_CANDIDATE
    )
)


if candidate_netbox_count != 1:

    abort(
        "Duplicate candidate must "
        "exist exactly once in NetBox."
    )


print(
    f"NetBox IP objects      : "
    f"{len(netbox_addresses)}"
)

print(
    f"Unique NetBox addresses: "
    f"{len(netbox_set)}"
)

print(
    f"Existing duplicates    : "
    f"{len(netbox_duplicates)}"
)

print(
    f"{DUPLICATE_CANDIDATE} count : "
    f"{candidate_netbox_count}"
)

print(
    "PASS: NetBox baseline is clean"
)


# ============================================================
# Equivalence
# ============================================================

print()
print("[4] DATASET EQUIVALENCE")


csv_hash = canonical_hash(
    csv_set
)

netbox_hash = canonical_hash(
    netbox_set
)


print(
    f"CSV SHA256    : "
    f"{csv_hash}"
)

print(
    f"NetBox SHA256 : "
    f"{netbox_hash}"
)


if csv_set != netbox_set:

    abort(
        "CSV and NetBox allocation "
        "sets differ."
    )


if csv_hash != netbox_hash:

    abort(
        "CSV and NetBox canonical "
        "hashes differ."
    )


print(
    "PASS: CSV and NetBox datasets "
    "are identical"
)


# ============================================================
# T04 methodology
# ============================================================

print()
print("[5] T04 FAILURE-INJECTION PLAN")

print(
    f"Candidate       : "
    f"{DUPLICATE_CANDIDATE}"
)

print(
    "Manual method  : append duplicate "
    "to an isolated CSV working copy"
)

print(
    "Manual outcome : flat file accepts "
    "write; duplicate detected afterward"
)

print(
    "NetBox method  : attempt duplicate "
    "IPAddress POST"
)

print(
    "NetBox expected: HTTP 400; "
    "duplicate prevented before commit"
)

print(
    "Production CSV : WILL NOT be "
    "modified by T04"
)

print(
    "NetBox expected state change : NONE"
)


# ============================================================
# Evidence
# ============================================================

evidence = {
    "test_id":
        "T04",

    "test_name":
        "Duplicate IP detection",

    "mode":
        "precheck",

    "target_prefix":
        str(
            TARGET_PREFIX
        ),

    "baseline_allocations":
        EXPECTED_ALLOCATIONS,

    "duplicate_candidate":
        str(
            DUPLICATE_CANDIDATE
        ),

    "baseline": {
        "csv_count":
            len(csv_addresses),

        "csv_unique":
            len(csv_set),

        "netbox_count":
            len(netbox_addresses),

        "netbox_unique":
            len(netbox_set),

        "csv_sha256":
            csv_hash,

        "netbox_sha256":
            netbox_hash,

        "equivalent":
            True,
    },

    "planned_failure_injection": {
        "manual_csv":
            (
                "Duplicate appended to "
                "isolated working copy"
            ),

        "netbox":
            (
                "Duplicate POST against "
                "centralized global table"
            ),
    },

    "writes_performed":
        False,
}


evidence_file = (
    RAW_DIR
    / "t04-duplicate-detection-precheck.json"
)


evidence_file.write_text(
    json.dumps(
        evidence,
        indent=2,
    ),
    encoding="utf-8",
)


print()
print("[6] EVIDENCE")

print(
    f"Evidence : "
    f"{evidence_file}"
)


print()
print("=" * 104)
print(
    "T04 DUPLICATE DETECTION "
    "PRECHECK: PASS"
)

print(
    "No CSV or NetBox object "
    "was modified."
)

print("=" * 104)
