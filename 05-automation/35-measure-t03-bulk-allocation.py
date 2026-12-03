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

BASELINE_START = ipaddress.ip_address(
    "10.20.30.100"
)

BASELINE_END = ipaddress.ip_address(
    "10.20.30.169"
)

T03_START = ipaddress.ip_address(
    "10.20.30.170"
)

T03_END = ipaddress.ip_address(
    "10.20.30.219"
)

BATCH_SIZE = 10
BATCH_COUNT = 5

T03_DESCRIPTION = (
    "T03 controlled bulk allocation - "
    "CSV vs NetBox bulk API"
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

        rows = list(reader)

    return headers, rows


def csv_address_set(rows):

    addresses = set()

    for row in rows:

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
                f"Invalid CSV IP: {raw}"
            )

        if address in TARGET_PREFIX:

            addresses.add(
                address
            )

    return addresses


def get_netbox_addresses():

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
            "NetBox IP lookup failed: "
            f"HTTP {response.status_code}"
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

        next_response = session.get(
            next_url,
            timeout=30,
        )

        if (
            next_response.status_code
            != 200
        ):

            abort(
                "NetBox pagination failed."
            )

        next_payload = (
            next_response.json()
        )

        records.extend(
            next_payload.get(
                "results",
                []
            )
        )

        next_url = (
            next_payload.get(
                "next"
            )
        )


    addresses = set()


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

            addresses.add(
                address
            )

    return addresses


def append_csv_batch(
    addresses,
):

    start_wall = utc_now()
    start_ns = time.perf_counter_ns()

    with CSV_FILE.open(
        "a",
        encoding="utf-8",
        newline="",
    ) as handle:

        writer = csv.DictWriter(
            handle,
            fieldnames=CSV_HEADERS,
        )

        for address in addresses:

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
                    T03_DESCRIPTION,

                "test_id":
                    "T03",

                "method":
                    "manual-csv",
            })

        handle.flush()


    end_ns = time.perf_counter_ns()
    end_wall = utc_now()


    return {
        "method":
            "manual_csv_bulk",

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

        "records_processed":
            len(addresses),

        "success":
            True,
    }


def create_netbox_batch(
    addresses,
):

    payload = [
        {
            "address":
                (
                    f"{address}/"
                    f"{TARGET_PREFIX.prefixlen}"
                ),

            "status":
                "active",

            "description":
                T03_DESCRIPTION,
        }
        for address in addresses
    ]


    start_wall = utc_now()
    start_ns = time.perf_counter_ns()


    response = session.post(
        (
            f"{NETBOX_URL}"
            "/api/ipam/ip-addresses/"
        ),
        json=payload,
        timeout=30,
    )


    end_ns = time.perf_counter_ns()
    end_wall = utc_now()


    if response.status_code != 201:

        print()
        print(
            f"HTTP {response.status_code}"
        )

        print(
            response.text[:5000]
        )

        abort(
            "NetBox bulk POST failed."
        )


    created = response.json()


    if not isinstance(
        created,
        list,
    ):

        abort(
            "NetBox bulk response "
            "was not a list."
        )


    if len(created) != len(
        addresses
    ):

        abort(
            "NetBox bulk response "
            "count mismatch."
        )


    actual = {
        ipaddress.ip_interface(
            item["address"]
        ).ip
        for item in created
    }


    if actual != set(addresses):

        abort(
            "NetBox bulk response "
            "address set mismatch."
        )


    return {
        "method":
            "netbox_bulk_api",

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

        "records_processed":
            len(created),

        "success":
            True,

        "http_status":
            response.status_code,
    }


# ============================================================
# Address plan
# ============================================================

baseline = {
    ipaddress.ip_address(value)
    for value in range(
        int(BASELINE_START),
        int(BASELINE_END) + 1,
    )
}

t03_addresses = [
    ipaddress.ip_address(value)
    for value in range(
        int(T03_START),
        int(T03_END) + 1,
    )
]


if len(baseline) != 70:

    abort(
        "Expected 70-address baseline."
    )


if len(t03_addresses) != 50:

    abort(
        "Expected exactly 50 "
        "T03 addresses."
    )


batches = [
    t03_addresses[
        index:
        index + BATCH_SIZE
    ]
    for index in range(
        0,
        len(t03_addresses),
        BATCH_SIZE,
    )
]


if len(batches) != BATCH_COUNT:

    abort(
        "Expected five T03 batches."
    )


print("=" * 104)
print(
    "T03 BULK 50-IP ALLOCATION "
    "CONTROLLED BENCHMARK"
)
print("=" * 104)

print()

if args.measure:

    print("MODE: MEASURE + WRITE")

else:

    print("MODE: PRECHECK / READ-ONLY")


print(
    "CSV write              : "
    + (
        "ENABLED"
        if args.measure
        else "DISABLED"
    )
)

print(
    "NetBox bulk POST       : "
    + (
        "ENABLED"
        if args.measure
        else "DISABLED"
    )
)

print("NetBox PATCH           : DISABLED")
print("NetBox DELETE          : DISABLED")


# ============================================================
# API capability check
# ============================================================

print()
print("[1] NETBOX BULK API CAPABILITY")


options_response = session.options(
    (
        f"{NETBOX_URL}"
        "/api/ipam/ip-addresses/"
    ),
    timeout=30,
)


if options_response.status_code != 200:

    abort(
        "OPTIONS request failed: "
        f"HTTP "
        f"{options_response.status_code}"
    )


allow_header = (
    options_response.headers.get(
        "Allow",
        "",
    )
)


if "POST" not in allow_header:

    abort(
        "IPAddress list endpoint "
        "does not advertise POST."
    )


print(
    "PASS: IPAddress list endpoint "
    "supports POST"
)

print(
    f"Allow : {allow_header}"
)


# ============================================================
# Baseline equivalence
# ============================================================

print()
print("[2] BASELINE EQUIVALENCE")


headers, rows = read_csv_rows()


if headers != CSV_HEADERS:

    abort(
        "CSV schema differs from "
        "expected controlled schema."
    )


csv_existing = (
    csv_address_set(
        rows
    )
)

netbox_existing = (
    get_netbox_addresses()
)


if csv_existing != baseline:

    abort(
        "CSV baseline is not exactly "
        "10.20.30.100-169."
    )


if netbox_existing != baseline:

    abort(
        "NetBox baseline is not exactly "
        "10.20.30.100-169."
    )


if (
    csv_existing
    != netbox_existing
):

    abort(
        "CSV and NetBox baseline "
        "sets differ."
    )


print(
    "PASS: CSV baseline = 70"
)

print(
    "PASS: NetBox baseline = 70"
)

print(
    "PASS: allocation sets identical"
)


# ============================================================
# T03 target safety
# ============================================================

print()
print("[3] T03 TARGET SAFETY")


target_set = set(
    t03_addresses
)


csv_collisions = (
    target_set
    & csv_existing
)

netbox_collisions = (
    target_set
    & netbox_existing
)


if csv_collisions:

    abort(
        "T03 CSV collision detected."
    )


if netbox_collisions:

    abort(
        "T03 NetBox collision detected."
    )


print(
    f"Target range : "
    f"{T03_START} - {T03_END}"
)

print(
    "PASS: all 50 addresses "
    "are free in CSV"
)

print(
    "PASS: all 50 addresses "
    "are free in NetBox"
)


# ============================================================
# Measurement plan
# ============================================================

print()
print("[4] MEASUREMENT PLAN")

print(
    f"Total addresses      : "
    f"{len(t03_addresses)}"
)

print(
    f"Batch size           : "
    f"{BATCH_SIZE}"
)

print(
    f"Paired batches       : "
    f"{BATCH_COUNT}"
)

print(
    "Execution order     : "
    "alternated by batch"
)

print(
    "NetBox operation    : "
    "single bulk POST per batch"
)

print(
    "CSV operation       : "
    "single append session per batch"
)

print(
    "Rollback            : NO"
)

print(
    "Final allocations   : 120"
)


if not args.measure:

    print()
    print("=" * 104)
    print(
        "T03 BULK ALLOCATION "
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
print("[5] MEASURED BULK ALLOCATIONS")


results = []


for batch_number, batch in enumerate(
    batches,
    start=1,
):

    if batch_number % 2 == 1:

        methods = [
            append_csv_batch,
            create_netbox_batch,
        ]

    else:

        methods = [
            create_netbox_batch,
            append_csv_batch,
        ]


    pair_results = []


    for method in methods:

        result = method(
            batch
        )

        result[
            "test_id"
        ] = "T03"

        result[
            "batch_number"
        ] = batch_number

        result[
            "batch_start"
        ] = str(
            batch[0]
        )

        result[
            "batch_end"
        ] = str(
            batch[-1]
        )

        result[
            "records_per_batch"
        ] = len(
            batch
        )

        result[
            "error_detected"
        ] = False

        result[
            "notes"
        ] = (
            "Controlled paired "
            "10-address bulk allocation."
        )

        results.append(
            result
        )

        pair_results.append(
            result
        )


    # --------------------------------------------------------
    # State equivalence after each batch
    # --------------------------------------------------------

    _, current_rows = (
        read_csv_rows()
    )

    current_csv = (
        csv_address_set(
            current_rows
        )
    )

    current_netbox = (
        get_netbox_addresses()
    )


    expected_now = (
        baseline
        | set(
            t03_addresses[
                :
                batch_number
                * BATCH_SIZE
            ]
        )
    )


    if current_csv != expected_now:

        abort(
            f"Batch {batch_number}: "
            "CSV state mismatch."
        )


    if (
        current_netbox
        != expected_now
    ):

        abort(
            f"Batch {batch_number}: "
            "NetBox state mismatch."
        )


    csv_result = next(
        item
        for item in pair_results
        if item["method"]
        == "manual_csv_bulk"
    )

    netbox_result = next(
        item
        for item in pair_results
        if item["method"]
        == "netbox_bulk_api"
    )


    print(
        f"Batch "
        f"{batch_number:02}/05 | "
        f"{batch[0]}-{batch[-1]} | "
        f"CSV "
        f"{csv_result['elapsed_ms']:.3f} ms | "
        f"NetBox "
        f"{netbox_result['elapsed_ms']:.3f} ms | "
        "10 records | STATE MATCH"
    )


# ============================================================
# Final state
# ============================================================

print()
print("[6] FINAL DATASET EQUIVALENCE")


_, final_rows = read_csv_rows()

final_csv = (
    csv_address_set(
        final_rows
    )
)

final_netbox = (
    get_netbox_addresses()
)

expected_final = (
    baseline
    | target_set
)


if final_csv != expected_final:

    abort(
        "Final CSV state incorrect."
    )


if (
    final_netbox
    != expected_final
):

    abort(
        "Final NetBox state incorrect."
    )


if final_csv != final_netbox:

    abort(
        "Final CSV and NetBox "
        "datasets differ."
    )


print(
    "PASS: CSV allocation count "
    "= 120"
)

print(
    "PASS: NetBox allocation count "
    "= 120"
)

print(
    "PASS: final allocation sets "
    "are identical"
)


# ============================================================
# Statistics
# ============================================================

print()
print("[7] STATISTICAL SUMMARY")


def summarize(method):

    values = [
        item[
            "elapsed_ms"
        ]
        for item in results
        if item[
            "method"
        ] == method
    ]


    per_record = [
        value / BATCH_SIZE
        for value in values
    ]


    return {
        "n_batches":
            len(values),

        "records_per_batch":
            BATCH_SIZE,

        "total_records":
            (
                len(values)
                * BATCH_SIZE
            ),

        "mean_batch_ms":
            statistics.mean(
                values
            ),

        "median_batch_ms":
            statistics.median(
                values
            ),

        "min_batch_ms":
            min(values),

        "max_batch_ms":
            max(values),

        "stdev_batch_ms":
            statistics.stdev(
                values
            )
            if len(values) > 1
            else 0.0,

        "mean_ms_per_record":
            statistics.mean(
                per_record
            ),
    }


csv_summary = summarize(
    "manual_csv_bulk"
)

netbox_summary = summarize(
    "netbox_bulk_api"
)


for label, summary in (
    (
        "CSV bulk baseline",
        csv_summary,
    ),
    (
        "NetBox bulk API",
        netbox_summary,
    ),
):

    print()
    print(label)

    print(
        f"  Batches        : "
        f"{summary['n_batches']}"
    )

    print(
        f"  Records        : "
        f"{summary['total_records']}"
    )

    print(
        f"  Mean batch     : "
        f"{summary['mean_batch_ms']:.3f} ms"
    )

    print(
        f"  Median batch   : "
        f"{summary['median_batch_ms']:.3f} ms"
    )

    print(
        f"  Min batch      : "
        f"{summary['min_batch_ms']:.3f} ms"
    )

    print(
        f"  Max batch      : "
        f"{summary['max_batch_ms']:.3f} ms"
    )

    print(
        f"  Std dev        : "
        f"{summary['stdev_batch_ms']:.3f} ms"
    )

    print(
        f"  Mean / record  : "
        f"{summary['mean_ms_per_record']:.3f} ms"
    )


# ============================================================
# Evidence
# ============================================================

raw_file = (
    RAW_DIR
    / "t03-bulk-allocation-runs.csv"
)


fieldnames = [
    "test_id",
    "batch_number",
    "method",
    "batch_start",
    "batch_end",
    "records_per_batch",
    "start_timestamp",
    "end_timestamp",
    "elapsed_ms",
    "success",
    "error_detected",
    "records_processed",
    "http_status",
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
        "T03",

    "test_name":
        "Bulk allocation of 50 IP addresses",

    "prefix":
        str(
            TARGET_PREFIX
        ),

    "starting_allocations":
        70,

    "total_allocated":
        50,

    "batch_size":
        BATCH_SIZE,

    "paired_batches":
        BATCH_COUNT,

    "final_allocations":
        120,

    "final_state_equal":
        True,

    "csv_bulk":
        csv_summary,

    "netbox_bulk_api":
        netbox_summary,

    "methodology": {
        "csv":
            (
                "Flat-file baseline using "
                "one CSV append session "
                "per 10-address batch."
            ),

        "netbox":
            (
                "NetBox REST API bulk "
                "POST with a JSON list "
                "of 10 IPAddress objects."
            ),

        "execution_order":
            (
                "Alternated by batch."
            ),

        "rollback_between_batches":
            False,

        "state_equivalence_after_each_batch":
            True,

        "human_manual_timing":
            False,
    },
}


summary_file = (
    PROCESSED_DIR
    / "t03-bulk-allocation-summary.json"
)


summary_file.write_text(
    json.dumps(
        summary,
        indent=2,
    ),
    encoding="utf-8",
)


print()
print("[8] EVIDENCE")

print(
    f"Raw runs : {raw_file}"
)

print(
    f"Summary  : {summary_file}"
)


print()
print("=" * 104)
print(
    "T03 BULK 50-IP ALLOCATION "
    "BENCHMARK: PASS"
)

print(
    "PASS: 50 addresses allocated "
    "by each method"
)

print(
    "PASS: all five paired batches "
    "remained equivalent"
)

print(
    "PASS: final datasets contain "
    "exactly 120 addresses"
)

print("=" * 104)
