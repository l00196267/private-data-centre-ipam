import argparse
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

FIXTURE_START = ipaddress.ip_address(
    "10.20.30.100"
)

FIXTURE_END = ipaddress.ip_address(
    "10.20.30.149"
)

EXPECTED_NEXT = ipaddress.ip_address(
    "10.20.30.150"
)

FIXTURE_DESCRIPTION = (
    "T01 controlled fixture - "
    "manual CSV vs NetBox/API"
)

CSV_HEADERS = [
    "ip_address",
    "prefix",
    "status",
    "description",
    "test_id",
    "method",
]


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


parser = argparse.ArgumentParser()

parser.add_argument(
    "--apply",
    action="store_true",
)

args = parser.parse_args()


def abort(message):

    print()
    print(f"ERROR: {message}")
    sys.exit(1)


if not NETBOX_URL:
    abort("NETBOX_URL missing.")

if not NETBOX_TOKEN:
    abort("NETBOX_TOKEN missing.")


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

    "Content-Type":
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
                response.text[:4000]
            )

            abort(
                f"GET {path} returned "
                f"HTTP {response.status_code}"
            )

        payload = response.json()

        results.extend(
            payload.get(
                "results",
                []
            )
        )

        url = payload.get("next")

    return results


def post(path, payload):

    response = session.post(
        f"{NETBOX_URL}{path}",
        json=payload,
        timeout=30,
    )

    if response.status_code != 201:

        print()
        print("FAILED PAYLOAD:")
        print(
            json.dumps(
                payload,
                indent=2,
            )
        )

        print()
        print("NETBOX RESPONSE:")
        print(
            response.text[:5000]
        )

        abort(
            f"POST {path} returned "
            f"HTTP {response.status_code}"
        )

    return response.json()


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


def status_value(value):

    if isinstance(
        value,
        dict,
    ):

        return (
            value.get("value")
            or value.get("label")
        )

    return value


fixture_ips = [
    ipaddress.ip_address(value)
    for value in range(
        int(FIXTURE_START),
        int(FIXTURE_END) + 1,
    )
]

fixture_set = set(
    fixture_ips
)

window_set = {
    ipaddress.ip_address(value)
    for value in range(
        int(WINDOW_START),
        int(WINDOW_END) + 1,
    )
}


if len(fixture_ips) != 50:

    abort(
        "Fixture must contain "
        "exactly 50 addresses."
    )


if EXPECTED_NEXT in fixture_set:

    abort(
        "Expected-next IP is "
        "already part of fixture."
    )


print("=" * 104)
print(
    "T01 CONTROLLED EQUIVALENT "
    "DATASET FIXTURE"
)
print("=" * 104)

print()

if args.apply:

    print("MODE: APPLY")
    print(
        "NetBox operations : GET / POST"
    )
    print(
        "Local CSV write   : ENABLED"
    )

else:

    print("MODE: DRY-RUN")
    print(
        "NetBox operations : GET only"
    )
    print(
        "Local CSV write   : DISABLED"
    )


print("PATCH             : DISABLED")
print("DELETE            : DISABLED")


# ============================================================
# Test definition
# ============================================================

print()
print("[1] CONTROLLED DATASET DEFINITION")

print(
    f"Prefix              : "
    f"{TARGET_PREFIX}"
)

print(
    f"Experimental window : "
    f"{WINDOW_START} - "
    f"{WINDOW_END}"
)

print(
    f"Fixture occupied    : "
    f"{FIXTURE_START} - "
    f"{FIXTURE_END}"
)

print(
    f"Fixture records     : "
    f"{len(fixture_ips)}"
)

print(
    f"Expected next IP    : "
    f"{EXPECTED_NEXT}"
)


# ============================================================
# Prefix protection
# ============================================================

print()
print("[2] NETBOX PREFIX SAFETY")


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
        f"{TARGET_PREFIX}, found "
        f"{len(prefix_matches)}."
    )


prefix_object = (
    prefix_matches[0]
)


if prefix_object.get("vrf"):

    abort(
        "T01 target prefix unexpectedly "
        "belongs to a VRF."
    )


print(
    f"PASS: {TARGET_PREFIX} "
    "exists exactly once"
)

print(
    f"Prefix ID           : "
    f"{prefix_object['id']}"
)

print(
    "PASS: target prefix is "
    "in the expected global table"
)


# ============================================================
# Existing NetBox state
# ============================================================

print()
print("[3] NETBOX WINDOW SAFETY")


all_ip_objects = get_all(
    "/api/ipam/ip-addresses/"
)


window_objects = {}


for item in all_ip_objects:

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


    if address in window_set:

        if address in window_objects:

            abort(
                f"Duplicate NetBox IP "
                f"object detected for "
                f"{address}."
            )

        window_objects[
            address
        ] = item


unexpected_existing = (
    set(window_objects)
    - fixture_set
)


if unexpected_existing:

    abort(
        "Unexpected existing addresses "
        "inside T01 window: "
        + ", ".join(
            str(item)
            for item in sorted(
                unexpected_existing,
                key=int,
            )
        )
    )


create_ips = []
reuse_ips = []


for address in fixture_ips:

    existing = (
        window_objects.get(
            address
        )
    )


    if existing is None:

        create_ips.append(
            address
        )

        continue


    description = (
        existing.get(
            "description"
        )
        or ""
    )


    if (
        description
        != FIXTURE_DESCRIPTION
    ):

        abort(
            f"{address} already exists "
            "but is not owned by the "
            "T01 controlled fixture."
        )


    current_status = status_value(
        existing.get(
            "status"
        )
    )


    if str(
        current_status
    ).lower() not in (
        "active",
        "active",
    ):

        abort(
            f"{address}: unexpected "
            f"status {current_status}."
        )


    reuse_ips.append(
        address
    )


print(
    f"Existing fixture IPs : "
    f"{len(reuse_ips)}"
)

print(
    f"NetBox IPs to create : "
    f"{len(create_ips)}"
)

print(
    f"Unexpected IPs       : "
    f"{len(unexpected_existing)}"
)


# ============================================================
# Manual CSV safety
# ============================================================

print()
print("[4] MANUAL CSV SAFETY")


csv_state = "EMPTY"


if CSV_FILE.exists():

    raw_text = CSV_FILE.read_text(
        encoding="utf-8-sig"
    )


    if raw_text.strip():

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

            rows = list(
                reader
            )


        if headers != CSV_HEADERS:

            abort(
                "manual-ipam.csv already "
                "contains an unexpected "
                "schema. Refusing to "
                "overwrite it."
            )


        csv_addresses = []


        for row in rows:

            try:

                address = (
                    ipaddress.ip_address(
                        row[
                            "ip_address"
                        ]
                    )
                )

            except (
                KeyError,
                ValueError,
            ):

                abort(
                    "manual-ipam.csv "
                    "contains an invalid "
                    "IP address."
                )


            if (
                row.get(
                    "test_id"
                )
                != "T01"
            ):

                abort(
                    "manual-ipam.csv "
                    "contains data not "
                    "owned by T01."
                )


            csv_addresses.append(
                address
            )


        if set(
            csv_addresses
        ) != fixture_set:

            abort(
                "Existing T01 CSV does "
                "not match the desired "
                "fixture."
            )


        if len(
            csv_addresses
        ) != 50:

            abort(
                "Existing CSV does not "
                "contain exactly 50 "
                "fixture records."
            )


        csv_state = "REUSE"


print(
    f"CSV file             : "
    f"{CSV_FILE}"
)

print(
    f"CSV state            : "
    f"{csv_state}"
)


# ============================================================
# Plan
# ============================================================

print()
print("[5] FIXTURE PLAN")

print(
    f"NetBox CREATE : "
    f"{len(create_ips)}"
)

print(
    f"NetBox REUSE  : "
    f"{len(reuse_ips)}"
)

print(
    f"CSV action    : "
    f"{'WRITE 50 records' if csv_state == 'EMPTY' else 'REUSE 50 records'}"
)


fixture_digest = canonical_hash(
    fixture_set
)


print(
    f"Canonical fixture SHA256 : "
    f"{fixture_digest}"
)


if not args.apply:

    print()
    print("=" * 104)
    print(
        "T01 CONTROLLED FIXTURE "
        "PRECHECK: PASS"
    )
    print(
        "No NetBox objects were created."
    )
    print(
        "manual-ipam.csv was not modified."
    )
    print("=" * 104)

    sys.exit(0)


# ============================================================
# NetBox fixture deployment
# ============================================================

print()
print("[6] NETBOX FIXTURE APPLY")


created = 0
reused = 0


for address in fixture_ips:

    existing = (
        window_objects.get(
            address
        )
    )


    if existing:

        print(
            f"REUSE  {address}"
        )

        reused += 1
        continue


    created_object = post(
        "/api/ipam/ip-addresses/",
        {
            "address":
                (
                    f"{address}/"
                    f"{TARGET_PREFIX.prefixlen}"
                ),

            "status":
                "active",

            "description":
                FIXTURE_DESCRIPTION,
        },
    )


    window_objects[
        address
    ] = created_object


    print(
        f"CREATE {address}"
    )

    created += 1


# ============================================================
# NetBox post-write verification
# ============================================================

print()
print("[7] NETBOX POST-WRITE VALIDATION")


final_ip_objects = get_all(
    "/api/ipam/ip-addresses/"
)


final_window = {}


for item in final_ip_objects:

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


    if address in window_set:

        if address in final_window:

            abort(
                f"Duplicate final "
                f"address: {address}"
            )

        final_window[
            address
        ] = item


if set(
    final_window
) != fixture_set:

    missing = (
        fixture_set
        - set(
            final_window
        )
    )

    extra = (
        set(
            final_window
        )
        - fixture_set
    )

    abort(
        "NetBox fixture validation "
        "failed. "
        f"Missing={sorted(missing, key=int)} "
        f"Extra={sorted(extra, key=int)}"
    )


for address, item in (
    final_window.items()
):

    if (
        item.get(
            "description"
        )
        != FIXTURE_DESCRIPTION
    ):

        abort(
            f"{address}: description "
            "does not match T01 fixture."
        )


print(
    "PASS: NetBox contains exactly "
    "50 T01 fixture addresses"
)

print(
    f"Created : {created}"
)

print(
    f"Reused  : {reused}"
)


# ============================================================
# Manual CSV write
# ============================================================

print()
print("[8] MANUAL CSV APPLY")


if csv_state == "EMPTY":

    with CSV_FILE.open(
        "w",
        encoding="utf-8",
        newline="",
    ) as handle:

        writer = csv.DictWriter(
            handle,
            fieldnames=CSV_HEADERS,
        )

        writer.writeheader()


        for address in fixture_ips:

            writer.writerow({
                "ip_address":
                    str(address),

                "prefix":
                    str(
                        TARGET_PREFIX
                    ),

                "status":
                    "allocated",

                "description":
                    FIXTURE_DESCRIPTION,

                "test_id":
                    "T01",

                "method":
                    "manual-csv",
            })


    print(
        "WRITE: 50 controlled "
        "manual CSV records"
    )

else:

    print(
        "REUSE: existing 50 "
        "manual CSV records"
    )


# ============================================================
# CSV post-write validation
# ============================================================

with CSV_FILE.open(
    "r",
    encoding="utf-8",
    newline="",
) as handle:

    reader = csv.DictReader(
        handle
    )

    final_csv_rows = list(
        reader
    )


final_csv_ips = {
    ipaddress.ip_address(
        row[
            "ip_address"
        ]
    )
    for row in final_csv_rows
}


if final_csv_ips != fixture_set:

    abort(
        "Manual CSV final allocation "
        "set does not match fixture."
    )


if len(
    final_csv_rows
) != 50:

    abort(
        "Manual CSV must contain "
        "exactly 50 records."
    )


print(
    "PASS: manual CSV contains "
    "exactly 50 T01 records"
)


# ============================================================
# Equivalence proof
# ============================================================

print()
print("[9] EQUIVALENCE PROOF")


netbox_set = set(
    final_window
)

csv_set = final_csv_ips


netbox_hash = canonical_hash(
    netbox_set
)

csv_hash = canonical_hash(
    csv_set
)


print(
    f"CSV allocation count    : "
    f"{len(csv_set)}"
)

print(
    f"NetBox allocation count : "
    f"{len(netbox_set)}"
)

print(
    f"CSV canonical SHA256    : "
    f"{csv_hash}"
)

print(
    f"NetBox canonical SHA256 : "
    f"{netbox_hash}"
)


if csv_set != netbox_set:

    abort(
        "CSV and NetBox allocation "
        "sets differ."
    )


if csv_hash != netbox_hash:

    abort(
        "Canonical hashes differ."
    )


if EXPECTED_NEXT in csv_set:

    abort(
        "Expected-next address is "
        "not actually free."
    )


print(
    "PASS: CSV and NetBox contain "
    "identical allocation sets"
)

print(
    "PASS: canonical hashes match"
)

print(
    f"PASS: expected next available "
    f"address is {EXPECTED_NEXT}"
)


# ============================================================
# Evidence
# ============================================================

evidence = {
    "test":
        "T01",

    "purpose":
        (
            "Controlled equivalent "
            "dataset for manual CSV "
            "vs NetBox/API comparison"
        ),

    "prefix":
        str(
            TARGET_PREFIX
        ),

    "window": {
        "start":
            str(
                WINDOW_START
            ),

        "end":
            str(
                WINDOW_END
            ),

        "capacity":
            100,
    },

    "fixture": {
        "start":
            str(
                FIXTURE_START
            ),

        "end":
            str(
                FIXTURE_END
            ),

        "records":
            50,

        "expected_next_available":
            str(
                EXPECTED_NEXT
            ),
    },

    "apply": {
        "netbox_created":
            created,

        "netbox_reused":
            reused,

        "csv_records":
            len(
                final_csv_rows
            ),
    },

    "equivalence": {
        "csv_count":
            len(csv_set),

        "netbox_count":
            len(netbox_set),

        "csv_sha256":
            csv_hash,

        "netbox_sha256":
            netbox_hash,

        "equal":
            True,
    },

    "measurement_included":
        False,
}


evidence_file = (
    EVIDENCE_DIR
    / "t01-controlled-fixture.json"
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
print("=" * 104)
print(
    "T01 CONTROLLED EQUIVALENT "
    "DATASET: PASS"
)
print(
    "Fixture creation is setup only; "
    "no timing measurement was taken."
)
print(
    "No existing IP object was "
    "patched or deleted."
)
print("=" * 104)
