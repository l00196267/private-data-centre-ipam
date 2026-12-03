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

EVIDENCE_DIR = (
    PROJECT
    / "07-testing"
    / "raw"
)

TARGET_PREFIX = ipaddress.ip_network(
    "10.20.30.0/24"
)

WINDOW_START = ipaddress.ip_address(
    "10.20.30.100"
)

WINDOW_END = ipaddress.ip_address(
    "10.20.30.199"
)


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
        f"Manual CSV missing: "
        f"{CSV_FILE}"
    )


EVIDENCE_DIR.mkdir(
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


def get_all(path):

    url = f"{NETBOX_URL}{path}"
    results = []

    while url:

        response = session.get(
            url,
            timeout=30,
        )

        if response.status_code != 200:

            print(
                response.text[:3000]
            )

            abort(
                f"GET {path} returned "
                f"HTTP {response.status_code}"
            )

        data = response.json()

        results.extend(
            data.get(
                "results",
                []
            )
        )

        url = data.get("next")

    return results


def detect_column(
    headers,
    candidates,
):

    normalized = {
        str(header)
        .strip()
        .lower()
        .replace(" ", "_")
        .replace("-", "_"):
            header
        for header in headers
    }


    for candidate in candidates:

        if candidate in normalized:

            return normalized[
                candidate
            ]

    return None


print("=" * 100)
print(
    "T01 CONTROLLED EXPERIMENT "
    "PREFLIGHT"
)
print("=" * 100)

print()
print("MODE: READ-ONLY")
print("Manual CSV          : READ")
print("NetBox API          : GET only")
print("POST                : DISABLED")
print("PATCH               : DISABLED")
print("DELETE              : DISABLED")


# ============================================================
# Manual CSV
# ============================================================

print()
print("[1] MANUAL CSV")


with CSV_FILE.open(
    "r",
    encoding="utf-8-sig",
    newline="",
) as handle:

    reader = csv.DictReader(handle)

    headers = (
        reader.fieldnames
        or []
    )

    rows = list(reader)


print(
    f"File    : {CSV_FILE}"
)

print(
    f"Rows    : {len(rows)}"
)

print(
    f"Headers : {headers}"
)


ip_column = detect_column(
    headers,
    [
        "ip_address",
        "ip",
        "address",
        "ipaddress",
        "ipv4_address",
    ],
)


prefix_column = detect_column(
    headers,
    [
        "prefix",
        "subnet",
        "network",
        "cidr",
    ],
)


print(
    f"Detected IP column     : "
    f"{ip_column}"
)

print(
    f"Detected Prefix column : "
    f"{prefix_column}"
)


manual_ips = set()
invalid_manual_rows = []


if ip_column:

    for index, row in enumerate(
        rows,
        start=2,
    ):

        raw = str(
            row.get(
                ip_column,
                ""
            )
        ).strip()


        if not raw:

            continue


        try:

            address = (
                ipaddress.ip_interface(
                    raw
                ).ip
                if "/" in raw
                else ipaddress.ip_address(
                    raw
                )
            )

        except ValueError:

            invalid_manual_rows.append({
                "line":
                    index,

                "value":
                    raw,
            })

            continue


        if address in TARGET_PREFIX:

            manual_ips.add(
                address
            )


print(
    f"Manual IPs in "
    f"{TARGET_PREFIX}: "
    f"{len(manual_ips)}"
)

print(
    f"Invalid CSV IP rows : "
    f"{len(invalid_manual_rows)}"
)


# ============================================================
# NetBox Prefix validation
# ============================================================

print()
print("[2] NETBOX PREFIX")


prefixes = get_all(
    "/api/ipam/prefixes/"
)


prefix_matches = [
    item
    for item in prefixes
    if item.get("prefix")
    == str(TARGET_PREFIX)
]


if len(prefix_matches) != 1:

    abort(
        f"Expected exactly one "
        f"{TARGET_PREFIX} prefix, "
        f"found "
        f"{len(prefix_matches)}."
    )


prefix_object = (
    prefix_matches[0]
)


print(
    f"PASS: {TARGET_PREFIX} "
    "exists exactly once"
)

print(
    f"Prefix ID : "
    f"{prefix_object['id']}"
)


# ============================================================
# NetBox IP state
# ============================================================

print()
print("[3] NETBOX IP STATE")


ip_objects = get_all(
    "/api/ipam/ip-addresses/"
)


netbox_ips = set()


for item in ip_objects:

    raw = item.get(
        "address"
    )


    if not raw:

        continue


    try:

        address = (
            ipaddress.ip_interface(
                raw
            ).ip
        )

    except ValueError:

        continue


    if address in TARGET_PREFIX:

        netbox_ips.add(
            address
        )


print(
    f"NetBox IPs in "
    f"{TARGET_PREFIX}: "
    f"{len(netbox_ips)}"
)


# ============================================================
# Experimental window
# ============================================================

print()
print("[4] CONTROLLED TEST WINDOW")


window_addresses = [
    ipaddress.ip_address(value)
    for value in range(
        int(WINDOW_START),
        int(WINDOW_END) + 1,
    )
]


manual_window = sorted(
    address
    for address in manual_ips
    if address in window_addresses
)


netbox_window = sorted(
    address
    for address in netbox_ips
    if address in window_addresses
)


print(
    f"Window : "
    f"{WINDOW_START} - "
    f"{WINDOW_END}"
)

print(
    f"Capacity              : "
    f"{len(window_addresses)}"
)

print(
    f"Manual allocations    : "
    f"{len(manual_window)}"
)

print(
    f"NetBox allocations    : "
    f"{len(netbox_window)}"
)


if manual_window:

    print()
    print(
        "Existing manual allocations:"
    )

    for address in manual_window:

        print(
            f"  {address}"
        )


if netbox_window:

    print()
    print(
        "Existing NetBox allocations:"
    )

    for address in netbox_window:

        print(
            f"  {address}"
        )


# ============================================================
# Collision / safety result
# ============================================================

print()
print("[5] SAFETY DECISION")


window_clean = (
    len(manual_window) == 0
    and len(netbox_window) == 0
)


if window_clean:

    status = "PASS"

    decision = (
        "Experimental window is clean "
        "in both manual CSV and NetBox."
    )

else:

    status = "BLOCKED"

    decision = (
        "Experimental window contains "
        "existing allocations. "
        "Do not populate the fixture."
    )


print(
    f"Status   : {status}"
)

print(
    f"Decision : {decision}"
)


# ============================================================
# Evidence
# ============================================================

evidence = {
    "test":
        "T01-preflight",

    "target_prefix":
        str(TARGET_PREFIX),

    "experimental_window": {
        "start":
            str(WINDOW_START),

        "end":
            str(WINDOW_END),

        "capacity":
            len(
                window_addresses
            ),
    },

    "manual_csv": {
        "file":
            str(CSV_FILE),

        "rows":
            len(rows),

        "headers":
            headers,

        "detected_ip_column":
            ip_column,

        "detected_prefix_column":
            prefix_column,

        "target_prefix_ip_count":
            len(manual_ips),

        "window_ip_count":
            len(manual_window),

        "invalid_ip_rows":
            invalid_manual_rows,
    },

    "netbox": {
        "prefix_id":
            prefix_object[
                "id"
            ],

        "target_prefix_ip_count":
            len(netbox_ips),

        "window_ip_count":
            len(netbox_window),
    },

    "status":
        status,

    "decision":
        decision,
}


evidence_file = (
    EVIDENCE_DIR
    / "t01-preflight.json"
)


evidence_file.write_text(
    json.dumps(
        evidence,
        indent=2,
    ),
    encoding="utf-8",
)


print()
print(
    f"Evidence : "
    f"{evidence_file}"
)

print()
print("=" * 100)

if not window_clean:

    print(
        "T01 CONTROLLED EXPERIMENT "
        "PREFLIGHT: BLOCKED"
    )

    print("=" * 100)

    sys.exit(1)


print(
    "T01 CONTROLLED EXPERIMENT "
    "PREFLIGHT: PASS"
)

print(
    "No NetBox objects were created."
)

print(
    "No NetBox objects were modified."
)

print("=" * 100)
