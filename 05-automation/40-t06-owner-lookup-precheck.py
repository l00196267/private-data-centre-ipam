"""
T06 - IP owner / asset lookup: PRECHECK (read-only).

Verifies the 120-address baseline in both methods, fixes the lookup target
list (seeded, 20 allocated + 5 unallocated), records whether both methods
hold the same descriptive metadata per address, and confirms the brownfield
probe address (10.10.30.10, dc-core-01) exists in NetBox with an assigned
interface. Writes 07-testing/raw/t06-owner-lookup-precheck.json.
No CSV or NetBox object is modified.
"""

import csv
import ipaddress
import json
import os
import random
import sys
from pathlib import Path

import requests
from dotenv import load_dotenv


PROJECT = Path(__file__).resolve().parent.parent
CSV_FILE = PROJECT / "06-baseline" / "manual-ipam.csv"
RAW_DIR = PROJECT / "07-testing" / "raw"
PRECHECK_FILE = RAW_DIR / "t06-owner-lookup-precheck.json"

TARGET_PREFIX = ipaddress.ip_network("10.20.30.0/24")
BASELINE = [ipaddress.ip_address(v) for v in range(
    int(ipaddress.ip_address("10.20.30.100")), int(ipaddress.ip_address("10.20.30.219")) + 1)]
SEED = 20261203
BROWNFIELD_PROBE = "10.10.30.10"


def abort(message):
    print()
    print(f"ERROR: {message}")
    sys.exit(1)


load_dotenv(PROJECT / ".env", override=True)
NETBOX_URL = os.getenv("NETBOX_URL", "").strip().rstrip("/")
NETBOX_TOKEN = os.getenv("NETBOX_TOKEN", "").strip()
if not NETBOX_URL or not NETBOX_TOKEN:
    abort("NETBOX_URL / NETBOX_TOKEN missing in .env")
if PRECHECK_FILE.exists():
    abort(f"Precheck evidence already exists, refusing to overwrite: {PRECHECK_FILE}")

session = requests.Session()
session.headers.update({"Authorization": f"Bearer {NETBOX_TOKEN}",
                        "Accept": "application/json"})


def get_all(path, params):
    params = dict(params, limit=1000)
    response = session.get(f"{NETBOX_URL}/api/{path}", params=params, timeout=30)
    if response.status_code != 200:
        abort(f"GET {path} failed: HTTP {response.status_code}")
    payload = response.json()
    records = list(payload.get("results", []))
    while payload.get("next"):
        response = session.get(payload["next"], timeout=30)
        if response.status_code != 200:
            abort("Pagination failed.")
        payload = response.json()
        records.extend(payload.get("results", []))
    return records


print("=" * 104)
print("T06 IP OWNER / ASSET LOOKUP - PRECHECK")
print("=" * 104)
print("\nMODE: READ-ONLY (CSV write DISABLED, NetBox POST/PATCH/DELETE DISABLED)")

# [1] CSV baseline
with CSV_FILE.open("r", encoding="utf-8-sig", newline="") as handle:
    rows = list(csv.DictReader(handle))
csv_meta = {}
for row in rows:
    try:
        address = ipaddress.ip_address(row["ip_address"].strip())
    except ValueError:
        continue
    if address in TARGET_PREFIX:
        csv_meta[address] = row
print(f"\n[1] CSV allocations in prefix : {len(csv_meta)}")
if set(csv_meta) != set(BASELINE):
    abort("CSV does not equal the 120-address baseline.")

# [2] NetBox baseline
nb_meta = {}
for record in get_all("ipam/ip-addresses/", {"parent": str(TARGET_PREFIX)}):
    nb_meta[ipaddress.ip_interface(record["address"]).ip] = record
print(f"[2] NetBox allocations       : {len(nb_meta)}")
if set(nb_meta) != set(BASELINE):
    abort("NetBox does not equal the 120-address baseline.")
print("PASS: CSV and NetBox datasets are equivalent")

# [3] Metadata agreement (recorded, not forced)
agree = sum(1 for a in BASELINE
            if csv_meta[a].get("description", "") == nb_meta[a].get("description", ""))
print(f"\n[3] Description agreement     : {agree}/{len(BASELINE)}")

# [4] Targets
rng = random.Random(SEED)
free = [ipaddress.ip_address(int(TARGET_PREFIX.network_address) + i)
        for i in list(range(1, 100)) + list(range(220, 255))]
targets = [{"address": str(a), "expected_found": True} for a in rng.sample(BASELINE, 20)]
targets += [{"address": str(a), "expected_found": False} for a in rng.sample(free, 5)]
rng.shuffle(targets)
print(f"[4] Lookup targets           : {len(targets)} (20 allocated, 5 unallocated, seed {SEED})")

# [5] Brownfield probe
probe = get_all("ipam/ip-addresses/", {"address": BROWNFIELD_PROBE})
csv_has_probe = any(r.get("ip_address", "").strip() == BROWNFIELD_PROBE for r in rows)
assigned = bool(probe and probe[0].get("assigned_object"))
print(f"\n[5] Brownfield probe {BROWNFIELD_PROBE}")
print(f"NetBox objects               : {len(probe)}")
print(f"Assigned to interface        : {assigned}")
print(f"Present in CSV baseline      : {csv_has_probe}")
if len(probe) != 1 or not assigned:
    abort("Brownfield probe address not found as a single assigned object.")

evidence = {
    "test_id": "T06", "test_name": "IP owner / asset lookup", "mode": "precheck",
    "prefix": str(TARGET_PREFIX), "baseline_count": len(BASELINE),
    "datasets_equivalent": True,
    "description_agreement": f"{agree}/{len(BASELINE)}",
    "seed": SEED, "targets": targets,
    "brownfield_probe": {"address": BROWNFIELD_PROBE, "netbox_found": True,
                         "assigned_to_interface": assigned,
                         "present_in_csv": csv_has_probe},
    "writes_performed": False,
}
PRECHECK_FILE.write_text(json.dumps(evidence, indent=2), encoding="utf-8")
print(f"\nEvidence : {PRECHECK_FILE}")
print("\n" + "=" * 104)
print("T06 OWNER LOOKUP PRECHECK: PASS")
print("No CSV or NetBox object was modified.")
print("=" * 104)
