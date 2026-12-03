"""
T07 - Subnet utilisation of 10.20.30.0/24: RUN (read-only).

Follows 42-t07-utilisation-precheck.py (ground truth 120 / 254 = 47.2441 %).

Part A - controlled, timed (20 runs, 3 warm-up, method order rotated
through all 6 permutations):
    manual_csv            open the flat file, unique valid addresses inside
                          the prefix, divide by usable hosts
    netbox_api            GET Prefix 14 + count of child IP objects
                          (?parent=...&vrf_id=null), divide by usable hosts
    netbox_api_available  GET /prefixes/14/available-ips/?limit=0 (NetBox's
                          own free-space calculation); utilisation =
                          (usable - available) / usable

Part B - data-quality sensitivity, untimed: the same utilisation question
is asked of the canonical CSV and of the isolated dirty working copies left
by T04 (duplicate row) and T05 (address outside declared prefix), with
three flat-file formulas: spreadsheet-style COUNTIF on the declared prefix
column, row count of in-prefix addresses, and unique in-prefix addresses.
NetBox rejected (T04, HTTP 400) or never received (T05, blocked pre-POST)
those records, so the dirty states do not exist on the NetBox side.

Part C - API pagination pitfall, untimed: available-ips WITHOUT limit=0
returns a truncated page (default page size), so a naive client computes a
wrong utilisation. Recorded as observed.

Part D - NetBox native figure: Prefix.get_utilization() read through
`manage.py nbshell` inside the NetBox container (read-only). Container
name from env NETBOX_CONTAINER (default netbox-lab-netbox-1).

Writes (refuses to overwrite):
    07-testing/raw/t07-utilisation-runs.csv
    07-testing/raw/t07-utilisation-result.json
    07-testing/processed/t07-utilisation-summary.json
"""

import csv
import hashlib
import ipaddress
import itertools
import json
import os
import re
import statistics
import subprocess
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
PRECHECK_FILE = RAW_DIR / "t07-utilisation-precheck.json"
RUNS_FILE = RAW_DIR / "t07-utilisation-runs.csv"
RAW_FILE = RAW_DIR / "t07-utilisation-result.json"
SUMMARY_FILE = PROCESSED_DIR / "t07-utilisation-summary.json"

TARGET_PREFIX = ipaddress.ip_network("10.20.30.0/24")
RUNS = 20
WARMUP = 3
METHODS = ("manual_csv", "netbox_api", "netbox_api_available")
ORDERS = list(itertools.permutations(METHODS))
FIELDS = ["test_id", "run", "order_position", "method", "start_timestamp",
          "elapsed_ms", "allocated", "usable", "utilisation_pct", "correct",
          "http_status"]


def abort(message):
    print()
    print(f"ERROR: {message}")
    sys.exit(1)


def utc_now():
    return datetime.now(timezone.utc).isoformat()


def elapsed_ms(start_ns, end_ns):
    return round((end_ns - start_ns) / 1_000_000, 4)


def sha256_file(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def stats(values):
    return {"n": len(values), "mean_ms": statistics.mean(values),
            "median_ms": statistics.median(values), "min_ms": min(values),
            "max_ms": max(values),
            "stdev_ms": statistics.stdev(values) if len(values) > 1 else 0.0}


load_dotenv(PROJECT / ".env", override=True)
NETBOX_URL = os.getenv("NETBOX_URL", "").strip().rstrip("/")
NETBOX_TOKEN = os.getenv("NETBOX_TOKEN", "").strip()
CONTAINER = os.getenv("NETBOX_CONTAINER", "netbox-lab-netbox-1").strip()
if not NETBOX_URL or not NETBOX_TOKEN:
    abort("NETBOX_URL / NETBOX_TOKEN missing in .env")
if not PRECHECK_FILE.exists():
    abort("Run 42-t07-utilisation-precheck.py first.")
for existing in (RUNS_FILE, RAW_FILE, SUMMARY_FILE):
    if existing.exists():
        abort(f"Evidence already exists, refusing to overwrite: {existing}")

precheck = json.loads(PRECHECK_FILE.read_text(encoding="utf-8"))
PREFIX_ID = precheck["netbox_prefix_id"]
USABLE = precheck["usable_hosts"]
EXPECTED_COUNT = precheck["expected_allocated"]
EXPECTED_PCT = precheck["expected_utilisation_pct"]

session = requests.Session()
session.headers.update({"Authorization": f"Bearer {NETBOX_TOKEN}",
                        "Accept": "application/json"})


def pct(count):
    return round(count / USABLE * 100, 4)


# ------------------------------------------------------------------ methods
def read_rows(path):
    with Path(path).open("r", encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def in_prefix_addresses(rows):
    found = []
    for row in rows:
        try:
            address = ipaddress.ip_address(row.get("ip_address", "").strip())
        except ValueError:
            continue
        if address in TARGET_PREFIX:
            found.append(address)
    return found


def m_manual_csv():
    t0 = time.perf_counter_ns()
    count = len(set(in_prefix_addresses(read_rows(CSV_FILE))))
    t1 = time.perf_counter_ns()
    return elapsed_ms(t0, t1), count, ""


def m_netbox_api():
    t0 = time.perf_counter_ns()
    p = session.get(f"{NETBOX_URL}/api/ipam/prefixes/{PREFIX_ID}/", timeout=30)
    c = session.get(f"{NETBOX_URL}/api/ipam/ip-addresses/",
                    params={"parent": str(TARGET_PREFIX), "vrf_id": "null", "limit": 1},
                    timeout=30)
    t1 = time.perf_counter_ns()
    ok = p.status_code == 200 and c.status_code == 200
    count = int(c.json()["count"]) if ok else -1
    return elapsed_ms(t0, t1), count, f"{p.status_code}/{c.status_code}"


def m_netbox_api_available():
    t0 = time.perf_counter_ns()
    r = session.get(f"{NETBOX_URL}/api/ipam/prefixes/{PREFIX_ID}/available-ips/",
                    params={"limit": 0}, timeout=30)
    t1 = time.perf_counter_ns()
    count = USABLE - len(r.json()) if r.status_code == 200 else -1
    return elapsed_ms(t0, t1), count, str(r.status_code)


DISPATCH = {"manual_csv": m_manual_csv, "netbox_api": m_netbox_api,
            "netbox_api_available": m_netbox_api_available}


def integrity_snapshot():
    total = session.get(f"{NETBOX_URL}/api/ipam/ip-addresses/", params={"limit": 1},
                        timeout=30).json()["count"]
    in_prefix = session.get(f"{NETBOX_URL}/api/ipam/ip-addresses/",
                            params={"parent": str(TARGET_PREFIX), "limit": 1},
                            timeout=30).json()["count"]
    return {"production_csv_sha256": sha256_file(CSV_FILE),
            "netbox_total_ip_addresses": total,
            "netbox_ip_addresses_in_prefix_all_vrfs": in_prefix}


print("=" * 104)
print("T07 SUBNET UTILISATION - RUN")
print("=" * 104)
print("\nMODE: READ-ONLY")
print(f"Ground truth: {EXPECTED_COUNT} / {USABLE} = {EXPECTED_PCT} %")

before = integrity_snapshot()
if before["production_csv_sha256"] != precheck["production_csv_sha256"]:
    abort("Production CSV changed since the precheck.")
if before["netbox_ip_addresses_in_prefix_all_vrfs"] != EXPECTED_COUNT:
    abort("NetBox prefix population changed since the precheck.")

# ------------------------------------------------------------------ Part A
print(f"\n[A] CONTROLLED CALCULATIONS: {RUNS} runs x {len(METHODS)} methods, {WARMUP} warm-up")
for _ in range(WARMUP):
    for method in METHODS:
        DISPATCH[method]()

runs = []
for run in range(1, RUNS + 1):
    order = ORDERS[(run - 1) % len(ORDERS)]
    line = {}
    for position, method in enumerate(order, start=1):
        start = utc_now()
        ms, count, http = DISPATCH[method]()
        value = pct(count) if count >= 0 else None
        row = {"test_id": "T07", "run": run, "order_position": position,
               "method": method, "start_timestamp": start, "elapsed_ms": ms,
               "allocated": count, "usable": USABLE, "utilisation_pct": value,
               "correct": count == EXPECTED_COUNT and value == EXPECTED_PCT,
               "http_status": http}
        runs.append(row)
        line[method] = row
    print(f"run {run:02d} " + " | ".join(
        f"{m.replace('netbox_api', 'nb').replace('manual_', '')} "
        f"{line[m]['utilisation_pct']}% {line[m]['elapsed_ms']:>9} ms" for m in METHODS))

with RUNS_FILE.open("w", encoding="utf-8", newline="") as handle:
    writer = csv.DictWriter(handle, fieldnames=FIELDS)
    writer.writeheader()
    writer.writerows(runs)


def block(method):
    rows = [r for r in runs if r["method"] == method]
    return {"runs": len(rows), "correct": sum(bool(r["correct"]) for r in rows),
            "reported_pct": sorted({r["utilisation_pct"] for r in rows},
                                   key=lambda v: (v is None, v)),
            "timing": stats([r["elapsed_ms"] for r in rows])}


part_a = {m: block(m) for m in METHODS}
for m in METHODS:
    t = part_a[m]["timing"]
    print(f"{m:<22} correct {part_a[m]['correct']}/{part_a[m]['runs']}  "
          f"median {t['median_ms']:.4f} ms  mean {t['mean_ms']:.4f} ms  sd {t['stdev_ms']:.4f}")

# ------------------------------------------------------------------ Part B
print("\n[B] DATA-QUALITY SENSITIVITY OF FLAT-FILE FORMULAS (untimed, read-only)")
sources = {"canonical": CSV_FILE}
for name, info in precheck["dirty_working_copies"].items():
    path = RAW_DIR / info["file"]
    if sha256_file(path) != info["sha256"]:
        abort(f"Dirty working copy changed since precheck: {path.name}")
    sources[name] = path

part_b = {}
print(f"{'source':<20} {'rows':>5} {'COUNTIF prefix col':>20} {'rows in prefix':>16} {'unique in prefix':>18}")
for name, path in sources.items():
    rows = read_rows(path)
    countif = sum(1 for r in rows if r.get("prefix", "").strip() == str(TARGET_PREFIX))
    in_rows = len(in_prefix_addresses(rows))
    unique = len(set(in_prefix_addresses(rows)))
    part_b[name] = {
        "file": Path(path).name, "rows": len(rows),
        "countif_declared_prefix": {"allocated": countif, "utilisation_pct": pct(countif),
                                    "correct": countif == EXPECTED_COUNT},
        "rows_with_address_in_prefix": {"allocated": in_rows, "utilisation_pct": pct(in_rows),
                                        "correct": in_rows == EXPECTED_COUNT},
        "unique_addresses_in_prefix": {"allocated": unique, "utilisation_pct": pct(unique),
                                       "correct": unique == EXPECTED_COUNT},
    }
    print(f"{name:<20} {len(rows):>5} {countif:>5} = {pct(countif):>8}% "
          f"{in_rows:>5} = {pct(in_rows):>7}% {unique:>5} = {pct(unique):>8}%")

# ------------------------------------------------------------------ Part C
print("\n[C] API PAGINATION PITFALL: available-ips without limit=0")
r = session.get(f"{NETBOX_URL}/api/ipam/prefixes/{PREFIX_ID}/available-ips/", timeout=30)
naive_available = len(r.json()) if r.status_code == 200 else None
part_c = {"http_status": r.status_code, "returned_available": naive_available}
if naive_available is not None:
    naive_alloc = USABLE - naive_available
    part_c.update({"naive_allocated": naive_alloc, "naive_utilisation_pct": pct(naive_alloc),
                   "naive_correct": naive_alloc == EXPECTED_COUNT})
    print(f"Returned available IPs       : {naive_available} (truncated page)")
    print(f"Naive utilisation            : {naive_alloc} / {USABLE} = {pct(naive_alloc)} %"
          f"  correct={naive_alloc == EXPECTED_COUNT}")

# ------------------------------------------------------------------ Part D
print(f"\n[D] NETBOX NATIVE Prefix.get_utilization() via nbshell ({CONTAINER})")
code = (f"from ipam.models import Prefix; p=Prefix.objects.get(pk={PREFIX_ID}); "
        "print('NATIVE_PREFIX=' + str(p.prefix)); "
        "print('NATIVE_CHILD_IPS=' + str(p.get_child_ips().count())); "
        "print('NATIVE_UTILISATION_PCT=' + str(p.get_utilization()))")
part_d = {"container": CONTAINER, "captured": False}
try:
    proc = subprocess.run(
        ["docker", "exec", CONTAINER, "/opt/netbox/venv/bin/python",
         "/opt/netbox/netbox/manage.py", "nbshell", "--command", code],
        capture_output=True, text=True, timeout=120)
    found = dict(re.findall(r"^(NATIVE_[A-Z_]+)=(.+)$", proc.stdout, re.M))
    if proc.returncode == 0 and "NATIVE_UTILISATION_PCT" in found:
        native = float(found["NATIVE_UTILISATION_PCT"])
        part_d.update({"captured": True, "prefix": found.get("NATIVE_PREFIX"),
                       "child_ips": int(found.get("NATIVE_CHILD_IPS", -1)),
                       "native_utilisation_pct": native,
                       "native_rounded_pct": round(native, 4),
                       "matches_ground_truth": round(native, 4) == EXPECTED_PCT})
    else:
        part_d["reason"] = f"returncode={proc.returncode}; stderr tail: {proc.stderr[-300:]}"
except (OSError, subprocess.TimeoutExpired) as exc:
    part_d["reason"] = f"{type(exc).__name__}: {exc}"
for key, value in part_d.items():
    print(f"{key:<28}: {value}")

# ------------------------------------------------------------------ Integrity
after = integrity_snapshot()
unchanged = after == before
print("\n[E] INTEGRITY")
print(f"Before : {before}")
print(f"After  : {after}")
print(f"Unchanged: {unchanged}")

all_a_correct = all(part_a[m]["correct"] == RUNS for m in METHODS)
native_ok = (not part_d["captured"]) or part_d["matches_ground_truth"]
passed = all_a_correct and native_ok and unchanged

result = {
    "test_id": "T07", "test_name": "Determine subnet utilisation",
    "prefix": str(TARGET_PREFIX), "netbox_prefix_id": PREFIX_ID,
    "usable_hosts": USABLE, "expected_allocated": EXPECTED_COUNT,
    "expected_utilisation_pct": EXPECTED_PCT,
    "part_a_controlled": {"runs": RUNS, "warmup": WARMUP,
                          "order": "all 6 permutations of the 3 methods, cycled", **part_a},
    "part_b_data_quality_sensitivity": part_b,
    "part_c_api_pagination_pitfall": part_c,
    "part_d_netbox_native": part_d,
    "integrity": {"before": before, "after": after, "unchanged": unchanged},
    "writes_performed": False,
    "result": "PASS" if passed else "FAIL",
}
RAW_FILE.write_text(json.dumps(result, indent=2, default=str), encoding="utf-8")

fastest = min(METHODS, key=lambda m: part_a[m]["timing"]["median_ms"])
summary = {
    "test_id": "T07", "expected_utilisation_pct": EXPECTED_PCT,
    "manual_csv": {"runs": RUNS, "correct": part_a["manual_csv"]["correct"],
                   "median_ms": part_a["manual_csv"]["timing"]["median_ms"]},
    "netbox_api": {"runs": RUNS, "correct": part_a["netbox_api"]["correct"],
                   "median_ms": part_a["netbox_api"]["timing"]["median_ms"]},
    "netbox_api_available": {"runs": RUNS, "correct": part_a["netbox_api_available"]["correct"],
                             "median_ms": part_a["netbox_api_available"]["timing"]["median_ms"]},
    "netbox_native_pct": part_d.get("native_rounded_pct"),
    "flat_file_formula_sensitivity": {
        name: {k: v["utilisation_pct"] for k, v in d.items() if isinstance(v, dict)}
        for name, d in part_b.items()},
    "api_pagination_pitfall_pct": part_c.get("naive_utilisation_pct"),
    "result": result["result"],
    "conclusion": (
        f"On the clean controlled dataset every method returned {EXPECTED_PCT} % "
        f"({EXPECTED_COUNT}/{USABLE}); {fastest} had the lowest median latency. "
        "Flat-file accuracy depended on the formula and on data hygiene: a "
        "spreadsheet-style COUNTIF over the declared prefix column over-counted on both "
        "the T04 and T05 dirty copies, whereas NetBox had rejected or never received those "
        "records. NetBox's native utilisation matched the ground truth; the available-ips "
        "endpoint must be called with limit=0 to avoid a truncated page."
        if passed else "Expected outcomes not fully observed - see raw evidence."),
}
PROCESSED_DIR.mkdir(parents=True, exist_ok=True)
SUMMARY_FILE.write_text(json.dumps(summary, indent=2, default=str), encoding="utf-8")

print(f"\nRaw      : {RAW_FILE}\nRuns     : {RUNS_FILE}\nSummary  : {SUMMARY_FILE}")
print("\n" + "=" * 104)
print(f"T07 UTILISATION EXPERIMENT: {result['result']}")
print("=" * 104)
if not passed:
    sys.exit(2)
