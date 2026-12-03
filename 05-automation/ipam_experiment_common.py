"""
Shared helpers for the T04-T10 controlled experiments.

Design rules (see 07-testing/test-plan.md and CLAUDE handoff):
- The NetBox token is read from the project .env and is never printed.
- Raw evidence files are immutable: a script refuses to run if its raw
  output already exists, which also prevents accidental re-runs of
  stateful experiments.
- All NetBox IP queries in the controlled prefix are restricted to the
  global table (vrf_id=null) so that the isolated T10 rebuild VRF can
  never contaminate T04-T09 measurements.
"""

import csv
import hashlib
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

CSV_FILE = PROJECT / "06-baseline" / "manual-ipam.csv"
RAW_DIR = PROJECT / "07-testing" / "raw"
PROCESSED_DIR = PROJECT / "07-testing" / "processed"
LOG_DIR = PROJECT / "08-evidence" / "logs"

TARGET_PREFIX = ipaddress.ip_network("10.20.30.0/24")

CSV_HEADERS = [
    "ip_address",
    "prefix",
    "status",
    "description",
    "test_id",
    "method",
]

# Post-T03 controlled dataset: 10.20.30.100-219 (120 addresses).
BASELINE_START = ipaddress.ip_address("10.20.30.100")
BASELINE_END = ipaddress.ip_address("10.20.30.219")
BASELINE_SHA256 = (
    "c01f9570e4ad805d681322294f5d35b0c0a4df6afbcf3b37b584559db9c1a286"
)


def address_range(start, end):
    return {
        ipaddress.ip_address(value)
        for value in range(int(start), int(end) + 1)
    }


BASELINE_SET = address_range(BASELINE_START, BASELINE_END)


# ------------------------------------------------------------------
# Generic helpers
# ------------------------------------------------------------------

def abort(message):
    print()
    print(f"ERROR: {message}")
    sys.exit(1)


def banner(title):
    print("=" * 104)
    print(title)
    print("=" * 104)


def utc_now():
    return datetime.now(timezone.utc).isoformat()


def elapsed_ms(start_ns, end_ns):
    return round((end_ns - start_ns) / 1_000_000, 4)


def canonical_hash(addresses):
    canonical = "\n".join(
        str(address) for address in sorted(addresses, key=int)
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def file_sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def summarize(values):
    values = [float(v) for v in values]
    if not values:
        return {"n": 0}
    return {
        "n": len(values),
        "mean_ms": statistics.mean(values),
        "median_ms": statistics.median(values),
        "min_ms": min(values),
        "max_ms": max(values),
        "stdev_ms": statistics.stdev(values) if len(values) > 1 else 0.0,
    }


def refuse_existing(*paths):
    """Raw evidence is immutable: never overwrite a previous run."""
    existing = [str(p) for p in paths if Path(p).exists()]
    if existing:
        abort(
            "Evidence already exists, refusing to overwrite "
            "(raw results are immutable / stateful test must not be "
            "re-run):\n  " + "\n  ".join(existing)
        )


def write_json(path, payload):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, default=str),
                    encoding="utf-8")
    return path


def write_runs_csv(path, rows, fieldnames):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        for row in rows:
            writer.writerow({key: row.get(key, "") for key in fieldnames})
    return path


# ------------------------------------------------------------------
# Manual CSV baseline
# ------------------------------------------------------------------

def read_csv_rows(path=CSV_FILE):
    with Path(path).open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        headers = list(reader.fieldnames or [])
        rows = list(reader)
    return headers, rows


def csv_prefix_addresses(rows, prefix=TARGET_PREFIX):
    """Return the list (not set) of valid addresses inside prefix."""
    found = []
    for row in rows:
        raw = str(row.get("ip_address", "")).strip()
        if not raw:
            continue
        try:
            address = ipaddress.ip_address(raw)
        except ValueError:
            continue
        if address in prefix:
            found.append(address)
    return found


def write_csv_rows_atomic(path, rows, headers=CSV_HEADERS):
    """Write to a temp file in the same folder, then replace."""
    path = Path(path)
    temp = path.with_name(path.name + ".writing")
    with temp.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=headers)
        writer.writeheader()
        for row in rows:
            writer.writerow({key: row.get(key, "") for key in headers})
    os.replace(temp, path)


def append_csv_row(path, row, headers=CSV_HEADERS):
    with Path(path).open("a", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=headers)
        writer.writerow({key: row.get(key, "") for key in headers})


def find_next_available(allocated, window_start, window_end):
    allocated = set(allocated)
    for value in range(int(window_start), int(window_end) + 1):
        candidate = ipaddress.ip_address(value)
        if candidate not in allocated:
            return candidate
    return None


# ------------------------------------------------------------------
# NetBox
# ------------------------------------------------------------------

class NetBox:

    def __init__(self):
        load_dotenv(PROJECT / ".env", override=True)
        self.url = os.getenv("NETBOX_URL", "").strip().rstrip("/")
        token = os.getenv("NETBOX_TOKEN", "").strip()
        if not self.url:
            abort("NETBOX_URL missing in .env")
        if not token:
            abort("NETBOX_TOKEN missing in .env")
        self.session = requests.Session()
        self.session.headers.update({
            "Authorization": f"Bearer {token}",
            "Accept": "application/json",
            "Content-Type": "application/json",
        })

    def api(self, path):
        if path.startswith("http"):
            return path
        return f"{self.url}/api/{path.lstrip('/')}"

    def get(self, path, params=None):
        return self.session.get(self.api(path), params=params, timeout=30)

    def post(self, path, payload):
        return self.session.post(self.api(path), json=payload, timeout=30)

    def delete(self, path):
        return self.session.delete(self.api(path), timeout=30)

    def get_all(self, path, params=None):
        params = dict(params or {})
        params.setdefault("limit", 1000)
        response = self.get(path, params)
        if response.status_code != 200:
            abort(f"NetBox GET {path} failed: HTTP {response.status_code}")
        payload = response.json()
        records = list(payload.get("results", []))
        next_url = payload.get("next")
        while next_url:
            response = self.get(next_url)
            if response.status_code != 200:
                abort("NetBox pagination failed.")
            payload = response.json()
            records.extend(payload.get("results", []))
            next_url = payload.get("next")
        return records

    def count(self, path, params=None):
        params = dict(params or {})
        params["limit"] = 1
        response = self.get(path, params)
        if response.status_code != 200:
            abort(f"NetBox count {path} failed: HTTP {response.status_code}")
        return int(response.json().get("count", 0))

    def prefix_ip_records(self, prefix=TARGET_PREFIX, vrf_id="null"):
        params = {"parent": str(prefix)}
        if vrf_id is not None:
            params["vrf_id"] = vrf_id
        return self.get_all("ipam/ip-addresses/", params)

    def prefix_addresses(self, prefix=TARGET_PREFIX, vrf_id="null"):
        found = []
        for record in self.prefix_ip_records(prefix, vrf_id):
            raw = record.get("address")
            if not raw:
                continue
            address = ipaddress.ip_interface(raw).ip
            if address in prefix:
                found.append(address)
        return found


# ------------------------------------------------------------------
# Shared state verification
# ------------------------------------------------------------------

def verify_equivalent_state(netbox, expected_set, label):
    """Check CSV and NetBox both equal expected_set; return evidence."""
    _, rows = read_csv_rows()
    csv_list = csv_prefix_addresses(rows)
    nb_list = netbox.prefix_addresses()

    csv_set, nb_set = set(csv_list), set(nb_list)
    evidence = {
        "label": label,
        "csv_rows_in_prefix": len(csv_list),
        "csv_unique": len(csv_set),
        "netbox_objects_in_prefix": len(nb_list),
        "netbox_unique": len(nb_set),
        "csv_sha256": canonical_hash(csv_set),
        "netbox_sha256": canonical_hash(nb_set),
        "expected_sha256": canonical_hash(expected_set),
    }
    evidence["csv_matches_expected"] = (
        csv_set == expected_set and len(csv_list) == len(csv_set)
    )
    evidence["netbox_matches_expected"] = (
        nb_set == expected_set and len(nb_list) == len(nb_set)
    )
    evidence["equivalent"] = (
        evidence["csv_matches_expected"]
        and evidence["netbox_matches_expected"]
    )

    print(f"[{label}] CSV {len(csv_list)} rows / {len(csv_set)} unique | "
          f"NetBox {len(nb_list)} objects / {len(nb_set)} unique")
    print(f"[{label}] CSV SHA256    : {evidence['csv_sha256']}")
    print(f"[{label}] NetBox SHA256 : {evidence['netbox_sha256']}")

    if not evidence["equivalent"]:
        abort(f"{label}: CSV/NetBox state does not match the expected "
              f"dataset. Stopping without further changes.")
    print(f"[{label}] PASS: CSV and NetBox equal the expected dataset")
    return evidence
