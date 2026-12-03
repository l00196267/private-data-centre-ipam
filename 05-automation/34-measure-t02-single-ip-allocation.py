import argparse
import csv
import ipaddress
import json
import os
import statistics
import sys
import time
from datetime import datetime, timezone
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

PROCESSED_DIR = (
    PROJECT
    / "07-testing"
    / "processed"
)

TARGET_PREFIX = ipaddress.ip_network(
    "10.20.30.0/24"
)

FIXTURE_START = ipaddress.ip_address(
    "10.20.30.100"
)

FIXTURE_END = ipaddress.ip_address(
    "10.20.30.149"
)

T02_START = ipaddress.ip_address(
    "10.20.30.150"
)

T02_END = ipaddress.ip_address(
    "10.20.30.169"
)

EXPECTED_FIXTURE_COUNT = 50

CSV_HEADERS = [
    "ip_address",
    "prefix",
    "status",
    "description",
    "test_id",
    "method",
]

T02_DESCRIPTION = (
    "T02 controlled single-IP allocation benchmark"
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


parser = argparse.ArgumentParser()

parser.add_argument(
    "--measure",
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

if not CSV_FILE.exists():
    abort(
        f"CSV baseline missing: "
        f"{CSV_FILE}"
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
    "Authorization":
        f"Bearer {NETBOX_TOKEN}",

    "Accept":
        "application/json",

    "Content-Type":
        "application/json",
})


def utc_now():

    return datetime.now(
        timezone.utc
    ).isoformat()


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


def read_csv_rows():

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

    return headers, rows


def extract_csv_addresses(rows):

    addresses = []


    for row in rows:

        raw = str(
            row.get(
                "ip_address",
                ""
            )
        ).strip()

        if not raw:
            continue


        try:

            address = ipaddress.ip_address(
                raw
            )

        except ValueError:

            abort(
                f"Invalid CSV address: "
                f"{raw}"
            )


        addresses.append(
            address
        )


    return addresses


def get_netbox_addresses():

    records = get_all(
        "/api/ipam/ip-addresses/"
    )

    addresses = []


    for item in records:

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

            addresses.append(
                address
            )


    return addresses


def append_csv_address(address):

    start_wall = utc_now()
    start_ns = time.perf_counter_ns()


    headers, rows = read_csv_rows()


    if headers != CSV_HEADERS:

        abort(
            "Unexpected manual CSV schema."
        )


    existing = set(
        extract_csv_addresses(
            rows
        )
    )


    if address in existing:

        abort(
            f"CSV already contains "
            f"{address}."
        )


    with CSV_FILE.open(
        "a",
        encoding="utf-8",
        newline="",
    ) as handle:

        writer = csv.DictWriter(
            handle,
            fieldnames=CSV_HEADERS,
        )


        writer.writerow({
            "ip_address":
                str(address),

            "prefix":
                str(TARGET_PREFIX),

            "status":
                "allocated",

            "description":
                T02_DESCRIPTION,

            "test_id":
                "T02",

            "method":
                "manual-csv",
        })


        handle.flush()


    end_ns = time.perf_counter_ns()
    end_wall = utc_now()


    return {
        "method":
            "manual_csv_baseline",

        "start_timestamp":
            start_wall,

        "end_timestamp":
            end_wall,

        "elapsed_ms":
            (
                end_ns
                - start_ns
            )
            / 1_000_000,

        "address":
            str(address),

        "success":
            True,

        "records_processed":
            len(rows) + 1,
    }


def create_netbox_address(address):

    start_wall = utc_now()
    start_ns = time.perf_counter_ns()


    response = session.post(
        (
            f"{NETBOX_URL}"
            "/api/ipam/ip-addresses/"
        ),
        json={
            "address":
                (
                    f"{address}/"
                    f"{TARGET_PREFIX.prefixlen}"
                ),

            "status":
                "active",

            "description":
                T02_DESCRIPTION,
        },
        timeout=30,
    )


    end_ns = time.perf_counter_ns()
    end_wall = utc_now()


    if response.status_code != 201:

        print()
        print(
            f"POST failed for "
            f"{address}"
        )

        print(
            f"HTTP "
            f"{response.status_code}"
        )

        print(
            response.text[:3000]
        )

        abort(
            "NetBox allocation failed."
        )


    created = response.json()


    actual = (
        ipaddress.ip_interface(
            created[
                "address"
            ]
        ).ip
    )


    if actual != address:

        abort(
            f"NetBox created "
            f"{actual}, expected "
            f"{address}."
        )


    return {
        "method":
            "netbox_api",

        "start_timestamp":
            start_wall,

        "end_timestamp":
            end_wall,

        "elapsed_ms":
            (
                end_ns
                - start_ns
            )
            / 1_000_000,

        "address":
            str(address),

        "success":
            True,

        "http_status":
            response.status_code,

        "object_id":
            created.get(
                "id"
            ),
    }


# ============================================================
# Desired T02 addresses
# ============================================================

t02_addresses = [
    ipaddress.ip_address(value)
    for value in range(
        int(T02_START),
        int(T02_END) + 1,
    )
]


if len(t02_addresses) != 20:

    abort(
        "T02 must contain "
        "exactly 20 addresses."
    )


print("=" * 104)
print(
    "T02 SINGLE-IP ALLOCATION "
    "CONTROLLED BENCHMARK"
)
print("=" * 104)

print()

if args.measure:

    print("MODE: MEASURE + WRITE")

else:

    print("MODE: PRECHECK / READ-ONLY")


print(
    "Manual CSV write      : "
    + (
        "ENABLED"
        if args.measure
        else "DISABLED"
    )
)

print(
    "NetBox POST           : "
    + (
        "ENABLED"
        if args.measure
        else "DISABLED"
    )
)

print("NetBox PATCH          : DISABLED")
print("NetBox DELETE         : DISABLED")


# ============================================================
# Baseline equivalence
# ============================================================

print()
print("[1] BASELINE EQUIVALENCE")


headers, csv_rows = (
    read_csv_rows()
)


if headers != CSV_HEADERS:

    abort(
        "Manual CSV schema differs "
        "from expected controlled schema."
    )


csv_addresses = (
    extract_csv_addresses(
        csv_rows
    )
)


netbox_addresses = (
    get_netbox_addresses()
)


csv_target = {
    address
    for address in csv_addresses
    if address in TARGET_PREFIX
}

netbox_target = {
    address
    for address in netbox_addresses
    if address in TARGET_PREFIX
}


expected_fixture = {
    ipaddress.ip_address(value)
    for value in range(
        int(FIXTURE_START),
        int(FIXTURE_END) + 1,
    )
}


if csv_target != expected_fixture:

    abort(
        "CSV baseline is not exactly "
        "the 50-address T01 fixture."
    )


if netbox_target != expected_fixture:

    abort(
        "NetBox baseline is not exactly "
        "the 50-address T01 fixture."
    )


if csv_target != netbox_target:

    abort(
        "CSV and NetBox starting states "
        "are not equivalent."
    )


print(
    "PASS: CSV starting allocations "
    "= 50"
)

print(
    "PASS: NetBox starting allocations "
    "= 50"
)

print(
    "PASS: starting allocation sets "
    "are identical"
)


# ============================================================
# Collision precheck
# ============================================================

print()
print("[2] T02 TARGET SAFETY")


collisions_csv = sorted(
    set(t02_addresses)
    & csv_target,
    key=int,
)

collisions_netbox = sorted(
    set(t02_addresses)
    & netbox_target,
    key=int,
)


if collisions_csv:

    abort(
        "T02 addresses already exist "
        "in CSV: "
        + ", ".join(
            str(item)
            for item in collisions_csv
        )
    )


if collisions_netbox:

    abort(
        "T02 addresses already exist "
        "in NetBox: "
        + ", ".join(
            str(item)
            for item in collisions_netbox
        )
    )


print(
    f"Target range : "
    f"{T02_START} - "
    f"{T02_END}"
)

print(
    "PASS: all 20 target addresses "
    "are free in CSV"
)

print(
    "PASS: all 20 target addresses "
    "are free in NetBox"
)


print()
print("[3] MEASUREMENT PLAN")

print(
    "Paired runs             : 20"
)

print(
    "Addresses               : "
    "10.20.30.150-10.20.30.169"
)

print(
    "Execution order         : "
    "alternated by run"
)

print(
    "Rollback between runs   : NO"
)

print(
    "State after each pair   : "
    "equivalent"
)

print(
    "Final allocations       : 70 "
    "in each method"
)


if not args.measure:

    print()
    print("=" * 104)
    print(
        "T02 ALLOCATION BENCHMARK "
        "PRECHECK: PASS"
    )

    print(
        "No CSV or NetBox objects "
        "were modified."
    )

    print("=" * 104)

    sys.exit(0)


# ============================================================
# Measurement
# ============================================================

print()
print("[4] MEASURED ALLOCATIONS")


results = []


for run_number, address in enumerate(
    t02_addresses,
    start=1,
):

    if run_number % 2 == 1:

        methods = [
            append_csv_address,
            create_netbox_address,
        ]

    else:

        methods = [
            create_netbox_address,
            append_csv_address,
        ]


    pair_results = []


    for method in methods:

        result = method(
            address
        )

        result[
            "test_id"
        ] = "T02"

        result[
            "run_number"
        ] = run_number

        result[
            "expected_address"
        ] = str(
            address
        )

        result[
            "error_detected"
        ] = False

        result[
            "notes"
        ] = (
            "Paired controlled "
            "single-IP allocation."
        )

        results.append(
            result
        )

        pair_results.append(
            result
        )


    csv_result = next(
        item
        for item in pair_results
        if item[
            "method"
        ]
        == "manual_csv_baseline"
    )

    netbox_result = next(
        item
        for item in pair_results
        if item[
            "method"
        ]
        == "netbox_api"
    )


    # --------------------------------------------------------
    # Pair equivalence verification
    # --------------------------------------------------------

    headers_now, rows_now = (
        read_csv_rows()
    )


    csv_now = set(
        extract_csv_addresses(
            rows_now
        )
    )


    netbox_now = set(
        get_netbox_addresses()
    )


    expected_now = (
        expected_fixture
        | set(
            t02_addresses[
                :run_number
            ]
        )
    )


    if (
        {
            item
            for item in csv_now
            if item in TARGET_PREFIX
        }
        != expected_now
    ):

        abort(
            f"Run {run_number}: "
            "CSV post-allocation state "
            "is incorrect."
        )


    if (
        {
            item
            for item in netbox_now
            if item in TARGET_PREFIX
        }
        != expected_now
    ):

        abort(
            f"Run {run_number}: "
            "NetBox post-allocation state "
            "is incorrect."
        )


    print(
        f"Run {run_number:02}/20 | "
        f"{address} | "
        f"CSV "
        f"{csv_result['elapsed_ms']:.3f} ms | "
        f"NetBox "
        f"{netbox_result['elapsed_ms']:.3f} ms | "
        "STATE MATCH"
    )


# ============================================================
# Final equivalence
# ============================================================

print()
print("[5] FINAL DATASET EQUIVALENCE")


_, final_csv_rows = (
    read_csv_rows()
)

final_csv = {
    address
    for address in (
        extract_csv_addresses(
            final_csv_rows
        )
    )
    if address in TARGET_PREFIX
}


final_netbox = {
    address
    for address in (
        get_netbox_addresses()
    )
    if address in TARGET_PREFIX
}


expected_final = (
    expected_fixture
    | set(
        t02_addresses
    )
)


if final_csv != expected_final:

    abort(
        "Final CSV allocation "
        "set is incorrect."
    )


if final_netbox != expected_final:

    abort(
        "Final NetBox allocation "
        "set is incorrect."
    )


if final_csv != final_netbox:

    abort(
        "Final CSV and NetBox "
        "allocation sets differ."
    )


print(
    "PASS: CSV allocation count "
    "= 70"
)

print(
    "PASS: NetBox allocation count "
    "= 70"
)

print(
    "PASS: final allocation sets "
    "are identical"
)


# ============================================================
# Statistics
# ============================================================

print()
print("[6] STATISTICAL SUMMARY")


def summarize(method_name):

    values = [
        item[
            "elapsed_ms"
        ]
        for item in results
        if item[
            "method"
        ] == method_name
    ]


    return {
        "n":
            len(values),

        "mean_ms":
            statistics.mean(
                values
            ),

        "median_ms":
            statistics.median(
                values
            ),

        "min_ms":
            min(
                values
            ),

        "max_ms":
            max(
                values
            ),

        "stdev_ms":
            statistics.stdev(
                values
            )
            if len(values) > 1
            else 0.0,
    }


csv_summary = summarize(
    "manual_csv_baseline"
)

netbox_summary = summarize(
    "netbox_api"
)


for label, summary in (
    (
        "CSV baseline",
        csv_summary,
    ),
    (
        "NetBox API",
        netbox_summary,
    ),
):

    print()
    print(label)

    print(
        f"  N       : "
        f"{summary['n']}"
    )

    print(
        f"  Mean    : "
        f"{summary['mean_ms']:.3f} ms"
    )

    print(
        f"  Median  : "
        f"{summary['median_ms']:.3f} ms"
    )

    print(
        f"  Min     : "
        f"{summary['min_ms']:.3f} ms"
    )

    print(
        f"  Max     : "
        f"{summary['max_ms']:.3f} ms"
    )

    print(
        f"  Std dev : "
        f"{summary['stdev_ms']:.3f} ms"
    )


# ============================================================
# Raw evidence
# ============================================================

raw_file = (
    RAW_DIR
    / "t02-single-ip-allocation-runs.csv"
)


fieldnames = [
    "test_id",
    "run_number",
    "method",
    "address",
    "expected_address",
    "start_timestamp",
    "end_timestamp",
    "elapsed_ms",
    "success",
    "error_detected",
    "records_processed",
    "http_status",
    "object_id",
    "notes",
]


with raw_file.open(
    "w",
    encoding="utf-8",
    newline="",
) as handle:

    writer = csv.DictWriter(
        handle,
        fieldnames=fieldnames,
    )

    writer.writeheader()


    for item in results:

        writer.writerow({
            key:
                item.get(key)
            for key in fieldnames
        })


summary = {
    "test_id":
        "T02",

    "test_name":
        "Allocate one IP",

    "prefix":
        str(
            TARGET_PREFIX
        ),

    "starting_allocations":
        50,

    "paired_runs":
        20,

    "allocation_range":
        {
            "start":
                str(
                    T02_START
                ),

            "end":
                str(
                    T02_END
                ),
        },

    "final_allocations":
        70,

    "final_state_equal":
        True,

    "csv_baseline":
        csv_summary,

    "netbox_api":
        netbox_summary,

    "methodology": {
        "manual_baseline":
            (
                "Flat-file CSV allocation "
                "with duplicate precheck "
                "and append operation."
            ),

        "centralized_ipam":
            (
                "NetBox REST API "
                "IPAddress POST."
            ),

        "execution_order":
            (
                "Alternated across paired "
                "runs to reduce systematic "
                "order bias."
            ),

        "rollback_between_runs":
            False,

        "state_equivalence_checked_after_each_pair":
            True,
    },
}


summary_file = (
    PROCESSED_DIR
    / "t02-single-ip-allocation-summary.json"
)


summary_file.write_text(
    json.dumps(
        summary,
        indent=2,
    ),
    encoding="utf-8",
)


print()
print("[7] EVIDENCE")

print(
    f"Raw runs : "
    f"{raw_file}"
)

print(
    f"Summary  : "
    f"{summary_file}"
)


print()
print("=" * 104)
print(
    "T02 SINGLE-IP ALLOCATION "
    "BENCHMARK: PASS"
)

print(
    "PASS: all 20 paired allocations "
    "completed successfully"
)

print(
    "PASS: CSV and NetBox remained "
    "equivalent after every run"
)

print(
    "PASS: final allocation sets "
    "contain exactly 70 addresses"
)

print(
    "No existing allocation was "
    "patched or deleted."
)

print("=" * 104)
