import csv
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

INVALID_CANDIDATE = ipaddress.ip_address(
    "10.20.31.10"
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
    abort("manual-ipam.csv missing.")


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


def get_netbox_addresses():

    response = session.get(
        (
            f"{NETBOX_URL}"
            "/api/ipam/ip-addresses/"
        ),
        params={
            "parent":
                str(TARGET_PREFIX),
        },
        timeout=30,
    )

    if response.status_code != 200:
        abort(
            "NetBox IP lookup failed: "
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
            payload.get(
                "results",
                []
            )
        )

        next_url = payload.get(
            "next"
        )

    result = set()

    for item in records:

        raw = item.get("address")

        if not raw:
            continue

        address = (
            ipaddress.ip_interface(
                raw
            ).ip
        )

        if address in TARGET_PREFIX:
            result.add(address)

    return result


print("=" * 104)
print(
    "T05 INVALID SUBNET ALLOCATION "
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


# ------------------------------------------------------------
# 1. Target definition
# ------------------------------------------------------------

print()
print("[1] TARGET DEFINITION")

print(
    f"Authoritative subnet : "
    f"{TARGET_PREFIX}"
)

print(
    f"Invalid candidate    : "
    f"{INVALID_CANDIDATE}"
)


if INVALID_CANDIDATE in TARGET_PREFIX:
    abort(
        "Candidate unexpectedly belongs "
        "to target subnet."
    )


print(
    "PASS: candidate is syntactically valid"
)

print(
    "PASS: candidate is outside "
    "authoritative subnet"
)


# ------------------------------------------------------------
# 2. CSV baseline
# ------------------------------------------------------------

print()
print("[2] CSV BASELINE")


with CSV_FILE.open(
    "r",
    encoding="utf-8-sig",
    newline="",
) as handle:

    reader = csv.DictReader(handle)
    rows = list(reader)


csv_addresses = set()


for row in rows:

    raw = str(
        row.get(
            "ip_address",
            "",
        )
    ).strip()

    if not raw:
        continue

    address = (
        ipaddress.ip_address(
            raw
        )
    )

    if address in TARGET_PREFIX:
        csv_addresses.add(address)


if len(csv_addresses) != EXPECTED_ALLOCATIONS:
    abort(
        "CSV baseline must contain "
        "exactly 120 target allocations."
    )


print(
    "PASS: CSV target allocations = 120"
)


# ------------------------------------------------------------
# 3. NetBox authoritative prefix
# ------------------------------------------------------------

print()
print("[3] NETBOX AUTHORITATIVE PREFIX")


response = session.get(
    (
        f"{NETBOX_URL}"
        "/api/ipam/prefixes/"
    ),
    params={
        "prefix":
            str(TARGET_PREFIX),
    },
    timeout=30,
)


if response.status_code != 200:
    abort(
        "Prefix lookup failed: "
        f"HTTP {response.status_code}"
    )


records = response.json().get(
    "results",
    []
)


exact_prefixes = [
    item
    for item in records
    if item.get("prefix")
    == str(TARGET_PREFIX)
]


if len(exact_prefixes) != 1:
    abort(
        "Expected exactly one "
        "authoritative target prefix."
    )


prefix_object = exact_prefixes[0]
prefix_id = prefix_object["id"]


print(
    f"Prefix ID            : "
    f"{prefix_id}"
)

print(
    f"Prefix               : "
    f"{prefix_object['prefix']}"
)

print(
    "PASS: authoritative NetBox "
    "prefix located"
)


# ------------------------------------------------------------
# 4. Dataset equivalence
# ------------------------------------------------------------

print()
print("[4] DATASET EQUIVALENCE")


netbox_addresses = (
    get_netbox_addresses()
)


if len(netbox_addresses) != EXPECTED_ALLOCATIONS:
    abort(
        "NetBox baseline must contain "
        "exactly 120 target allocations."
    )


if csv_addresses != netbox_addresses:
    abort(
        "CSV and NetBox baseline "
        "sets differ."
    )


print(
    "PASS: NetBox target allocations = 120"
)

print(
    "PASS: CSV and NetBox datasets "
    "are equivalent"
)


# ------------------------------------------------------------
# 5. T05 methodology
# ------------------------------------------------------------

print()
print("[5] T05 FAILURE-INJECTION PLAN")

print(
    "Manual method       : append "
    "10.20.31.10 to isolated CSV "
    "while declaring target prefix "
    "10.20.30.0/24"
)

print(
    "Expected CSV result : row is "
    "accepted; invalid membership "
    "detected after write"
)

print(
    "Centralised method  : retrieve "
    "authoritative NetBox prefix and "
    "validate candidate membership"
)

print(
    "Expected IPAM result: candidate "
    "blocked before API POST"
)

print(
    "Production CSV      : WILL NOT "
    "be modified"
)

print(
    "NetBox write        : WILL NOT "
    "be attempted for invalid candidate"
)


# ------------------------------------------------------------
# Evidence
# ------------------------------------------------------------

evidence = {
    "test_id":
        "T05",

    "test_name":
        "Invalid subnet allocation",

    "mode":
        "precheck",

    "authoritative_prefix":
        str(TARGET_PREFIX),

    "netbox_prefix_id":
        prefix_id,

    "invalid_candidate":
        str(INVALID_CANDIDATE),

    "candidate_inside_prefix":
        False,

    "baseline": {
        "csv_allocations":
            len(csv_addresses),

        "netbox_allocations":
            len(netbox_addresses),

        "equivalent":
            True,
    },

    "methodology": {
        "manual_csv":
            (
                "Inject candidate into "
                "isolated CSV copy using "
                "incorrect declared subnet."
            ),

        "centralized_ipam":
            (
                "Validate candidate against "
                "authoritative NetBox prefix "
                "before any API write."
            ),
    },

    "writes_performed":
        False,
}


evidence_file = (
    RAW_DIR
    / "t05-invalid-subnet-precheck.json"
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
    "T05 INVALID SUBNET "
    "PRECHECK: PASS"
)
print(
    "No CSV or NetBox object "
    "was modified."
)
print("=" * 104)
