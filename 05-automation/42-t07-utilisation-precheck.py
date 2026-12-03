"""
T07 - Subnet utilisation: PRECHECK (read-only).

Establishes the ground truth for 10.20.30.0/24 and the conditions under
which a simple "allocated / usable hosts" calculation matches NetBox's own
utilisation definition:

    - CSV and NetBox (global table) hold the same 120-address dataset
    - Prefix ID 14 is the only 10.20.30.0/24 prefix, is_pool=False,
      mark_utilized=False, no child prefixes and no IP ranges
      (NetBox counts ranges and child prefixes differently, and treats
      pools / mark_utilized specially)

Ground truth: 120 allocated / 254 usable hosts = 47.2441 %.

It also fingerprints the isolated "dirty" CSV working copies produced by
T04 (duplicate row) and T05 (address outside declared prefix), which the
T07 run re-uses read-only to measure data-quality sensitivity.

Writes 07-testing/raw/t07-utilisation-precheck.json (refuses to overwrite).
No CSV or NetBox object is modified.
"""

import csv
import hashlib
import ipaddress
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

import requests
from dotenv import load_dotenv


PROJECT = Path(__file__).resolve().parent.parent
CSV_FILE = PROJECT / "06-baseline" / "manual-ipam.csv"
RAW_DIR = PROJECT / "07-testing" / "raw"
PRECHECK_FILE = RAW_DIR / "t07-utilisation-precheck.json"
DIRTY_COPIES = {
    "t04_duplicate": RAW_DIR / "t04-manual-duplicate-working-copy.csv",
    "t05_invalid_subnet": RAW_DIR / "t05-manual-invalid-subnet-working-copy.csv",
}

TARGET_PREFIX = ipaddress.ip_network("10.20.30.0/24")
NETBOX_PREFIX_ID = 14
BASELINE = {ipaddress.ip_address(v) for v in range(
    int(ipaddress.ip_address("10.20.30.100")),
    int(ipaddress.ip_address("10.20.30.219")) + 1)}
USABLE = TARGET_PREFIX.num_addresses - 2
EXPECTED_PCT = round(len(BASELINE) / USABLE * 100, 4)


def abort(message):
    print()
    print(f"ERROR: {message}")
    sys.exit(1)


def sha256_file(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def canonical_hash(addresses):
    text = "\n".join(str(a) for a in sorted(addresses, key=int))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


load_dotenv(PROJECT / ".env", override=True)
NETBOX_URL = os.getenv("NETBOX_URL", "").strip().rstrip("/")
NETBOX_TOKEN = os.getenv("NETBOX_TOKEN", "").strip()
if not NETBOX_URL or not NETBOX_TOKEN:
    abort("NETBOX_URL / NETBOX_TOKEN missing in .env")
if PRECHECK_FILE.exists():
    abort(f"Precheck evidence already exists, refusing to overwrite: {PRECHECK_FILE}")
for name, path in DIRTY_COPIES.items():
    if not path.exists():
        abort(f"Dirty working copy missing ({name}): {path}")

session = requests.Session()
session.headers.update({"Authorization": f"Bearer {NETBOX_TOKEN}",
                        "Accept": "application/json"})


def get_json(path, params=None):
    response = session.get(f"{NETBOX_URL}/api/{path}", params=params, timeout=30)
    if response.status_code != 200:
        abort(f"GET {path} failed: HTTP {response.status_code}")
    return response.json()


def get_all(path, params):
    payload = get_json(path, dict(params, limit=1000))
    records = list(payload.get("results", []))
    while payload.get("next"):
        response = session.get(payload["next"], timeout=30)
        if response.status_code != 200:
            abort("Pagination failed.")
        payload = response.json()
        records.extend(payload.get("results", []))
    return records


print("=" * 104)
print("T07 SUBNET UTILISATION - PRECHECK")
print("=" * 104)
print("\nMODE: READ-ONLY (CSV write DISABLED, NetBox POST/PATCH/DELETE DISABLED)")

# [1] CSV baseline
with CSV_FILE.open("r", encoding="utf-8-sig", newline="") as handle:
    rows = list(csv.DictReader(handle))
csv_list = []
for row in rows:
    try:
        address = ipaddress.ip_address(row.get("ip_address", "").strip())
    except ValueError:
        continue
    if address in TARGET_PREFIX:
        csv_list.append(address)
print(f"\n[1] CSV rows in prefix          : {len(csv_list)} ({len(set(csv_list))} unique)")
if set(csv_list) != BASELINE or len(csv_list) != len(BASELINE):
    abort("CSV does not equal the 120-address baseline (or contains duplicates).")

# [2] NetBox baseline (global table only)
nb_list = [ipaddress.ip_interface(r["address"]).ip
           for r in get_all("ipam/ip-addresses/", {"parent": str(TARGET_PREFIX),
                                                   "vrf_id": "null"})]
print(f"[2] NetBox objects in prefix    : {len(nb_list)} ({len(set(nb_list))} unique)")
if set(nb_list) != BASELINE or len(nb_list) != len(BASELINE):
    abort("NetBox does not equal the 120-address baseline.")
print("PASS: CSV and NetBox datasets are equivalent")
print(f"Canonical dataset SHA256       : {canonical_hash(BASELINE)}")

# [3] Prefix definition conditions
print("\n[3] NETBOX PREFIX CONDITIONS")
prefix = get_json(f"ipam/prefixes/{NETBOX_PREFIX_ID}/")
same_prefix = get_json("ipam/prefixes/", {"prefix": str(TARGET_PREFIX), "limit": 1})["count"]
child_prefixes = get_json("ipam/prefixes/", {"within": str(TARGET_PREFIX), "limit": 1})["count"]
ip_ranges = get_json("ipam/ip-ranges/", {"parent": str(TARGET_PREFIX), "limit": 1})["count"]
conditions = {
    "prefix": prefix.get("prefix"),
    "status": (prefix.get("status") or {}).get("value"),
    "vrf": (prefix.get("vrf") or {}).get("name"),
    "is_pool": prefix.get("is_pool"),
    "mark_utilized": prefix.get("mark_utilized"),
    "prefixes_with_same_cidr": same_prefix,
    "child_prefixes": child_prefixes,
    "ip_ranges_in_prefix": ip_ranges,
}
for key, value in conditions.items():
    print(f"{key:<30}: {value}")
if (conditions["prefix"] != str(TARGET_PREFIX) or conditions["vrf"] is not None
        or conditions["is_pool"] or conditions["mark_utilized"]
        or same_prefix != 1 or child_prefixes != 0 or ip_ranges != 0):
    abort("Prefix conditions differ from those assumed by the ground truth.")
print("PASS: NetBox utilisation definition equals allocated / (size - 2) for this prefix")

# [4] Ground truth
print(f"\n[4] GROUND TRUTH               : {len(BASELINE)} / {USABLE} = {EXPECTED_PCT} %")

# [5] Dirty working copies (read-only fingerprints)
print("\n[5] ISOLATED DIRTY WORKING COPIES (read-only)")
dirty = {}
for name, path in DIRTY_COPIES.items():
    dirty[name] = {"file": path.name, "sha256": sha256_file(path)}
    print(f"{name:<20}: {path.name}  {dirty[name]['sha256']}")

evidence = {
    "test_id": "T07", "test_name": "Determine subnet utilisation", "mode": "precheck",
    "timestamp": datetime.now(timezone.utc).isoformat(),
    "prefix": str(TARGET_PREFIX), "netbox_prefix_id": NETBOX_PREFIX_ID,
    "usable_hosts": USABLE, "expected_allocated": len(BASELINE),
    "expected_utilisation_pct": EXPECTED_PCT,
    "canonical_dataset_sha256": canonical_hash(BASELINE),
    "production_csv_sha256": sha256_file(CSV_FILE),
    "datasets_equivalent": True,
    "netbox_prefix_conditions": conditions,
    "dirty_working_copies": dirty,
    "writes_performed": False,
}
PRECHECK_FILE.write_text(json.dumps(evidence, indent=2), encoding="utf-8")
print(f"\nEvidence : {PRECHECK_FILE}")
print("\n" + "=" * 104)
print("T07 UTILISATION PRECHECK: PASS")
print("No CSV or NetBox object was modified.")
print("=" * 104)
