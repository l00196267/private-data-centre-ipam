"""
T06 - IP owner / asset lookup: RUN (read-only).

Part A - controlled, timed: the 25 targets fixed by the precheck are looked
up once per method, order alternated per run, after 3 warm-up lookups.
    Manual CSV : open file, scan rows, return description/test_id.
    NetBox API : GET /api/ipam/ip-addresses/?address=X.
    Correctness = found/not-found matches expectation.

Part B - capability probe, untimed: the brownfield management address
10.10.30.10 is resolved to interface, device, rack, location, site, role and
the operational custom fields (operational_owner, criticality,
failure_domain) that NetBox holds. The CSV baseline holds no such data;
this is recorded as a structural limitation, not timed.

Writes (refuses to overwrite):
    07-testing/raw/t06-owner-lookup-runs.csv
    07-testing/raw/t06-owner-lookup-result.json
    07-testing/processed/t06-owner-lookup-summary.json
"""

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
CSV_FILE = PROJECT / "06-baseline" / "manual-ipam.csv"
RAW_DIR = PROJECT / "07-testing" / "raw"
PROCESSED_DIR = PROJECT / "07-testing" / "processed"
PRECHECK_FILE = RAW_DIR / "t06-owner-lookup-precheck.json"
RUNS_FILE = RAW_DIR / "t06-owner-lookup-runs.csv"
RAW_FILE = RAW_DIR / "t06-owner-lookup-result.json"
SUMMARY_FILE = PROCESSED_DIR / "t06-owner-lookup-summary.json"

TARGET_PREFIX = ipaddress.ip_network("10.20.30.0/24")
WARMUP = 3
OPERATIONAL_FIELDS = ["operational_owner", "criticality", "failure_domain",
                      "lifecycle_state", "monitoring_profile"]
FIELDS = ["test_id", "run", "method", "target", "expected_found", "start_timestamp",
          "elapsed_ms", "found", "description", "test_id_metadata", "correct",
          "http_status"]


def abort(message):
    print()
    print(f"ERROR: {message}")
    sys.exit(1)


def utc_now():
    return datetime.now(timezone.utc).isoformat()


def elapsed_ms(start_ns, end_ns):
    return round((end_ns - start_ns) / 1_000_000, 4)


def stats(values):
    return {"n": len(values), "mean_ms": statistics.mean(values),
            "median_ms": statistics.median(values), "min_ms": min(values),
            "max_ms": max(values),
            "stdev_ms": statistics.stdev(values) if len(values) > 1 else 0.0}


load_dotenv(PROJECT / ".env", override=True)
NETBOX_URL = os.getenv("NETBOX_URL", "").strip().rstrip("/")
NETBOX_TOKEN = os.getenv("NETBOX_TOKEN", "").strip()
if not NETBOX_URL or not NETBOX_TOKEN:
    abort("NETBOX_URL / NETBOX_TOKEN missing in .env")
if not PRECHECK_FILE.exists():
    abort("Run 40-t06-owner-lookup-precheck.py first.")
for existing in (RUNS_FILE, RAW_FILE, SUMMARY_FILE):
    if existing.exists():
        abort(f"Evidence already exists, refusing to overwrite: {existing}")

session = requests.Session()
session.headers.update({"Authorization": f"Bearer {NETBOX_TOKEN}",
                        "Accept": "application/json"})
precheck = json.loads(PRECHECK_FILE.read_text(encoding="utf-8"))
targets = precheck["targets"]


def csv_lookup(address):
    t0 = time.perf_counter_ns()
    with CSV_FILE.open("r", encoding="utf-8-sig", newline="") as handle:
        match = next((r for r in csv.DictReader(handle)
                      if r.get("ip_address", "").strip() == address), None)
    t1 = time.perf_counter_ns()
    return elapsed_ms(t0, t1), {
        "found": match is not None,
        "description": (match or {}).get("description", ""),
        "test_id_metadata": (match or {}).get("test_id", ""),
        "http_status": ""}


def netbox_lookup(address):
    t0 = time.perf_counter_ns()
    response = session.get(f"{NETBOX_URL}/api/ipam/ip-addresses/",
                           params={"address": address}, timeout=30)
    t1 = time.perf_counter_ns()
    results = response.json().get("results", []) if response.status_code == 200 else []
    record = results[0] if results else {}
    return elapsed_ms(t0, t1), {
        "found": bool(results), "description": record.get("description", ""),
        "test_id_metadata": "", "http_status": response.status_code}


print("=" * 104)
print("T06 IP OWNER / ASSET LOOKUP - RUN")
print("=" * 104)
print("\nMODE: READ-ONLY")

# ------------------------------------------------------------------ Part A
print(f"\n[A] CONTROLLED LOOKUPS: {len(targets)} targets, {WARMUP} warm-up")
for target in targets[:WARMUP]:
    csv_lookup(target["address"])
    netbox_lookup(target["address"])

runs = []
for run, target in enumerate(targets, start=1):
    order = ("csv", "netbox") if run % 2 else ("netbox", "csv")
    pair = {}
    for method in order:
        start = utc_now()
        if method == "csv":
            ms, result = csv_lookup(target["address"])
            name = "manual_csv"
        else:
            ms, result = netbox_lookup(target["address"])
            name = "netbox_api"
        # A NetBox error response must never count as a correct "not found".
        transport_ok = method == "csv" or result["http_status"] == 200
        row = {"test_id": "T06", "run": run, "method": name,
               "target": target["address"], "expected_found": target["expected_found"],
               "start_timestamp": start, "elapsed_ms": ms, **result,
               "correct": transport_ok and result["found"] == target["expected_found"]}
        pair[name] = row
        runs.append(row)
    print(f"run {run:02d} {target['address']:<14} expected={target['expected_found']!s:<5} "
          f"csv={pair['manual_csv']['found']!s:<5} {pair['manual_csv']['elapsed_ms']:>9} ms | "
          f"netbox={pair['netbox_api']['found']!s:<5} {pair['netbox_api']['elapsed_ms']:>9} ms")

with RUNS_FILE.open("w", encoding="utf-8", newline="") as handle:
    writer = csv.DictWriter(handle, fieldnames=FIELDS)
    writer.writeheader()
    writer.writerows(runs)

# ------------------------------------------------------------------ Part B
probe_address = precheck["brownfield_probe"]["address"]
print(f"\n[B] BROWNFIELD ASSET CONTEXT PROBE: {probe_address}")
with CSV_FILE.open("r", encoding="utf-8-sig", newline="") as handle:
    csv_has_probe = any(r.get("ip_address", "").strip() == probe_address
                        for r in csv.DictReader(handle))
response = session.get(f"{NETBOX_URL}/api/ipam/ip-addresses/",
                       params={"address": probe_address}, timeout=30)
if response.status_code != 200 or not response.json().get("results"):
    abort(f"Brownfield probe lookup failed: HTTP {response.status_code}")
record = response.json()["results"][0]
assigned = record.get("assigned_object") or {}
device_ref = assigned.get("device") or {}
context = {
    "address": record.get("address"),
    "status": (record.get("status") or {}).get("value"),
    "vrf": (record.get("vrf") or {}).get("name") or "Global",
    "assigned_object_type": record.get("assigned_object_type"),
    "interface": assigned.get("name"),
    "device": device_ref.get("name"),
}
if device_ref.get("id"):
    dev = session.get(f"{NETBOX_URL}/api/dcim/devices/{device_ref['id']}/", timeout=30)
    if dev.status_code == 200:
        d = dev.json()
        cf = d.get("custom_fields") or {}
        context.update({
            "site": (d.get("site") or {}).get("name"),
            "location": (d.get("location") or {}).get("name"),
            "rack": (d.get("rack") or {}).get("name"),
            "position_u": d.get("position"),
            "role": (d.get("role") or {}).get("name"),
            "device_type": (d.get("device_type") or {}).get("model"),
            "tags": [t.get("name") for t in d.get("tags", [])],
            "operational_fields": {k: cf.get(k) for k in OPERATIONAL_FIELDS if k in cf},
        })
for key, value in context.items():
    print(f"{key:<22}: {value}")
print(f"{'present_in_csv':<22}: {csv_has_probe}")

# ------------------------------------------------------------------ Evidence
csv_rows = [r for r in runs if r["method"] == "manual_csv"]
nb_rows = [r for r in runs if r["method"] == "netbox_api"]
desc_agree = sum(1 for c, n in zip(sorted(csv_rows, key=lambda r: r["run"]),
                                   sorted(nb_rows, key=lambda r: r["run"]))
                 if c["expected_found"] and c["description"] == n["description"])
hits = sum(1 for t in targets if t["expected_found"])
csv_correct = sum(r["correct"] for r in csv_rows)
nb_correct = sum(r["correct"] for r in nb_rows)
context_fields = sum(1 for k in ("interface", "device", "site", "location", "rack", "role")
                     if context.get(k))
passed = (csv_correct == len(targets) and nb_correct == len(targets) and context_fields > 0)

result = {
    "test_id": "T06", "test_name": "IP owner / asset lookup",
    "part_a_controlled": {
        "targets": len(targets), "warmup": WARMUP, "seed": precheck["seed"],
        "manual_csv": {"correct": csv_correct, "timing": stats([r["elapsed_ms"] for r in csv_rows])},
        "netbox_api": {"correct": nb_correct, "timing": stats([r["elapsed_ms"] for r in nb_rows])},
        "description_agreement_on_hits": f"{desc_agree}/{hits}",
    },
    "part_b_brownfield_probe": {
        "address": probe_address, "manual_csv_found": csv_has_probe,
        "netbox_context": context, "netbox_context_fields_resolved": context_fields,
        "note": "Untimed capability probe. The CSV baseline only covers the controlled "
                "test prefix and holds no device, rack or ownership data.",
    },
    "writes_performed": False,
    "result": "PASS" if passed else "FAIL",
}
RAW_FILE.write_text(json.dumps(result, indent=2, default=str), encoding="utf-8")

summary = {
    "test_id": "T06",
    "manual_csv": {"correct": f"{csv_correct}/{len(targets)}",
                   "median_ms": result["part_a_controlled"]["manual_csv"]["timing"]["median_ms"],
                   "asset_context_available": csv_has_probe},
    "netbox": {"correct": f"{nb_correct}/{len(targets)}",
               "median_ms": result["part_a_controlled"]["netbox_api"]["timing"]["median_ms"],
               "asset_context_available": context_fields > 0},
    "result": result["result"],
    "conclusion": (
        f"Both methods returned correct found/not-found results for the controlled dataset; "
        f"the {'flat CSV' if result['part_a_controlled']['manual_csv']['timing']['median_ms'] < result['part_a_controlled']['netbox_api']['timing']['median_ms'] else 'NetBox API'} "
        f"had the lower median latency. Only NetBox resolved the brownfield address to its "
        f"interface, device, rack and site context."
        if passed else "Expected outcomes not fully observed - see raw evidence."),
}
PROCESSED_DIR.mkdir(parents=True, exist_ok=True)
SUMMARY_FILE.write_text(json.dumps(summary, indent=2, default=str), encoding="utf-8")

print(f"\nCSV correct    : {csv_correct}/{len(targets)}  median "
      f"{summary['manual_csv']['median_ms']:.4f} ms")
print(f"NetBox correct : {nb_correct}/{len(targets)}  median "
      f"{summary['netbox']['median_ms']:.4f} ms")
print(f"Description agreement on hits: {desc_agree}/{hits}")
print(f"\nRaw      : {RAW_FILE}\nRuns     : {RUNS_FILE}\nSummary  : {SUMMARY_FILE}")
print("\n" + "=" * 104)
print(f"T06 OWNER LOOKUP EXPERIMENT: {result['result']}")
print("=" * 104)
if not passed:
    sys.exit(2)
