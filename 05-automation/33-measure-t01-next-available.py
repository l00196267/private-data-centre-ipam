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

WINDOW_START = ipaddress.ip_address(
    "10.20.30.100"
)

WINDOW_END = ipaddress.ip_address(
    "10.20.30.199"
)

EXPECTED_NEXT = ipaddress.ip_address(
    "10.20.30.150"
)

EXPECTED_ALLOCATED = 50

WARMUP_RUNS = 3
MEASURED_RUNS = 20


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
})


window_addresses = [
    ipaddress.ip_address(value)
    for value in range(
        int(WINDOW_START),
        int(WINDOW_END) + 1,
    )
]


def utc_now():

    return datetime.now(
        timezone.utc
    ).isoformat()


def find_next_available(
    allocated,
):

    for address in window_addresses:

        if address not in allocated:

            return address

    return None


# ============================================================
# CSV baseline lookup
# ============================================================

def lookup_csv():

    start_wall = utc_now()
    start_ns = time.perf_counter_ns()

    allocated = set()

    with CSV_FILE.open(
        "r",
        encoding="utf-8-sig",
        newline="",
    ) as handle:

        reader = csv.DictReader(
            handle
        )

        rows = list(
            reader
        )


    for row in rows:

        raw = str(
            row.get(
                "ip_address",
                "",
            )
        ).strip()

        if not raw:
            continue

        address = ipaddress.ip_address(
            raw
        )

        if address in TARGET_PREFIX:

            allocated.add(
                address
            )


    answer = find_next_available(
        allocated
    )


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

        "answer":
            str(answer)
            if answer
            else None,

        "records_processed":
            len(rows),

        "allocated_in_prefix":
            len(allocated),
    }


# ============================================================
# NetBox centralized lookup
# ============================================================

def lookup_netbox():

    start_wall = utc_now()
    start_ns = time.perf_counter_ns()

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
            "NetBox lookup returned "
            f"HTTP {response.status_code}: "
            f"{response.text[:1000]}"
        )


    payload = response.json()

    records = list(
        payload.get(
            "results",
            []
        )
    )


    # Follow pagination defensively.
    next_url = payload.get(
        "next"
    )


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
                "NetBox pagination "
                "request failed."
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


    allocated = set()


    for item in records:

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

            allocated.add(
                address
            )


    answer = find_next_available(
        allocated
    )


    end_ns = time.perf_counter_ns()
    end_wall = utc_now()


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

        "answer":
            str(answer)
            if answer
            else None,

        "records_processed":
            len(records),

        "allocated_in_prefix":
            len(allocated),
    }


def validate_result(result):

    if (
        result["answer"]
        != str(
            EXPECTED_NEXT
        )
    ):

        abort(
            f"{result['method']} "
            "returned unexpected "
            f"answer "
            f"{result['answer']}."
        )


    if (
        result[
            "allocated_in_prefix"
        ]
        != EXPECTED_ALLOCATED
    ):

        abort(
            f"{result['method']} "
            "saw unexpected allocation "
            f"count "
            f"{result['allocated_in_prefix']}."
        )


# ============================================================
# Pre-measurement fixture verification
# ============================================================

print("=" * 104)
print(
    "T01 NEXT AVAILABLE IP "
    "CONTROLLED BENCHMARK"
)
print("=" * 104)

print()
print("MODE: READ-ONLY BENCHMARK")
print("CSV modifications      : DISABLED")
print("NetBox GET             : ENABLED")
print("NetBox POST            : DISABLED")
print("NetBox PATCH           : DISABLED")
print("NetBox DELETE          : DISABLED")

print()
print("[1] FIXTURE VALIDATION")


csv_check = lookup_csv()
netbox_check = lookup_netbox()

validate_result(
    csv_check
)

validate_result(
    netbox_check
)


print(
    "PASS: CSV baseline returns "
    f"{EXPECTED_NEXT}"
)

print(
    "PASS: NetBox API returns "
    f"{EXPECTED_NEXT}"
)

print(
    "PASS: both methods observe "
    "50 allocated addresses"
)


# ============================================================
# Warm-up
# ============================================================

print()
print("[2] WARM-UP")


for run in range(
    1,
    WARMUP_RUNS + 1,
):

    csv_result = lookup_csv()
    netbox_result = lookup_netbox()

    validate_result(
        csv_result
    )

    validate_result(
        netbox_result
    )

    print(
        f"Warm-up {run}/{WARMUP_RUNS}: "
        "PASS"
    )


# ============================================================
# Measured runs
# ============================================================

print()
print("[3] MEASURED RUNS")


results = []


for run_number in range(
    1,
    MEASURED_RUNS + 1,
):

    # Alternate execution order to reduce
    # systematic order/cache bias.
    if run_number % 2 == 1:

        ordered_methods = [
            lookup_csv,
            lookup_netbox,
        ]

    else:

        ordered_methods = [
            lookup_netbox,
            lookup_csv,
        ]


    run_results = []


    for method in ordered_methods:

        result = method()

        validate_result(
            result
        )

        result[
            "test_id"
        ] = "T01"

        result[
            "run_number"
        ] = run_number

        result[
            "success"
        ] = True

        result[
            "error_detected"
        ] = False

        result[
            "expected_answer"
        ] = str(
            EXPECTED_NEXT
        )

        result[
            "notes"
        ] = (
            "Controlled equivalent "
            "dataset; lookup only."
        )

        results.append(
            result
        )

        run_results.append(
            result
        )


    csv_run = next(
        item
        for item in run_results
        if item["method"]
        == "manual_csv_baseline"
    )

    netbox_run = next(
        item
        for item in run_results
        if item["method"]
        == "netbox_api"
    )


    print(
        f"Run {run_number:02}/{MEASURED_RUNS} | "
        f"CSV "
        f"{csv_run['elapsed_ms']:.3f} ms | "
        f"NetBox "
        f"{netbox_run['elapsed_ms']:.3f} ms | "
        f"Answer {EXPECTED_NEXT}"
    )


# ============================================================
# Statistics
# ============================================================

print()
print("[4] STATISTICAL SUMMARY")


def summarize(
    method_name,
):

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
        f"  N         : "
        f"{summary['n']}"
    )

    print(
        f"  Mean      : "
        f"{summary['mean_ms']:.3f} ms"
    )

    print(
        f"  Median    : "
        f"{summary['median_ms']:.3f} ms"
    )

    print(
        f"  Min       : "
        f"{summary['min_ms']:.3f} ms"
    )

    print(
        f"  Max       : "
        f"{summary['max_ms']:.3f} ms"
    )

    print(
        f"  Std dev   : "
        f"{summary['stdev_ms']:.3f} ms"
    )


median_delta = (
    netbox_summary[
        "median_ms"
    ]
    - csv_summary[
        "median_ms"
    ]
)


if (
    csv_summary[
        "median_ms"
    ]
    > 0
):

    median_ratio = (
        netbox_summary[
            "median_ms"
        ]
        / csv_summary[
            "median_ms"
        ]
    )

else:

    median_ratio = None


print()
print(
    f"Median difference "
    f"(NetBox - CSV) : "
    f"{median_delta:.3f} ms"
)


if median_ratio is not None:

    print(
        f"Median ratio "
        f"(NetBox / CSV) : "
        f"{median_ratio:.2f}x"
    )


# ============================================================
# Save raw results
# ============================================================

raw_csv = (
    RAW_DIR
    / "t01-next-available-ip-runs.csv"
)


fieldnames = [
    "test_id",
    "run_number",
    "method",
    "start_timestamp",
    "end_timestamp",
    "elapsed_ms",
    "success",
    "error_detected",
    "records_processed",
    "allocated_in_prefix",
    "answer",
    "expected_answer",
    "notes",
]


with raw_csv.open(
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
        "T01",

    "test_name":
        "Find next available IP",

    "target_prefix":
        str(
            TARGET_PREFIX
        ),

    "experimental_window": {
        "start":
            str(
                WINDOW_START
            ),

        "end":
            str(
                WINDOW_END
            ),
    },

    "fixture_allocations":
        EXPECTED_ALLOCATED,

    "expected_answer":
        str(
            EXPECTED_NEXT
        ),

    "warmup_runs":
        WARMUP_RUNS,

    "measured_runs_per_method":
        MEASURED_RUNS,

    "methodology": {
        "csv":
            (
                "Local flat-file baseline: "
                "open CSV, parse allocations, "
                "scan controlled window."
            ),

        "netbox":
            (
                "Centralized NetBox REST API: "
                "retrieve IP addresses filtered "
                "by parent prefix, then scan "
                "the same controlled window."
            ),

        "execution_order":
            (
                "Alternated on each run "
                "to reduce order/cache bias."
            ),

        "human_manual_timing":
            False,
    },

    "csv_baseline":
        csv_summary,

    "netbox_api":
        netbox_summary,

    "median_difference_ms":
        median_delta,

    "median_ratio_netbox_over_csv":
        median_ratio,
}


summary_file = (
    PROCESSED_DIR
    / "t01-next-available-ip-summary.json"
)


summary_file.write_text(
    json.dumps(
        summary,
        indent=2,
    ),
    encoding="utf-8",
)


print()
print("[5] EVIDENCE")

print(
    f"Raw runs : "
    f"{raw_csv}"
)

print(
    f"Summary  : "
    f"{summary_file}"
)


print()
print("=" * 104)
print(
    "T01 NEXT AVAILABLE IP "
    "BENCHMARK: PASS"
)
print(
    "Both methods returned the "
    "same correct address in all "
    "measured runs."
)
print(
    "No allocation was created, "
    "modified or deleted."
)
print("=" * 104)
