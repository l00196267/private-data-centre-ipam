"""
T09 - Re-allocate released IP addresses: PRECHECK (read-only, after T08).

Gate between T08 and the stateful T09 run (49-run-t09-reallocate-ip.py):

    - T08 summary exists with result PASS
    - CSV and NetBox (global table) both equal the 110-address post-T08
      set (canonical SHA256 recorded by the T08 precheck)
    - no NetBox object exists for any released address in ANY VRF
    - both sources agree that the next available address in the T01
      window 10.20.30.100-254 is 10.20.30.160 (lifecycle expectation)
    - NetBox's native first free address in the prefix is recorded as
      context (it ignores the experimental window)

Writes 07-testing/raw/t09-reallocation-precheck.json (refuses to overwrite).
No CSV or NetBox object is modified.
"""

import ipaddress
import json
from datetime import datetime, timezone

from ipam_experiment_common import (
    BASELINE_SET, CSV_FILE, PROCESSED_DIR, RAW_DIR, NetBox, abort,
    address_range, banner, canonical_hash, csv_prefix_addresses, file_sha256,
    find_next_available, read_csv_rows, refuse_existing,
    verify_equivalent_state, write_json,
)

RELEASED = sorted(address_range(ipaddress.ip_address("10.20.30.160"),
                                ipaddress.ip_address("10.20.30.169")), key=int)
START_SET = BASELINE_SET - set(RELEASED)
WINDOW_START = ipaddress.ip_address("10.20.30.100")
WINDOW_END = ipaddress.ip_address("10.20.30.254")
PREFIX_ID = 14

T08_PRECHECK = RAW_DIR / "t08-release-precheck.json"
T08_SUMMARY = PROCESSED_DIR / "t08-release-summary.json"
PRECHECK_FILE = RAW_DIR / "t09-reallocation-precheck.json"


def main():
    banner("T09 RE-ALLOCATE RELEASED IP - PRECHECK")
    print("\nMODE: READ-ONLY (CSV write DISABLED, NetBox POST/PATCH/DELETE DISABLED)")
    refuse_existing(PRECHECK_FILE)

    print("\n[1] T08 GATE")
    if not T08_SUMMARY.exists():
        abort("T08 summary not found - run T08 first.")
    t08 = json.loads(T08_SUMMARY.read_text(encoding="utf-8"))
    if t08.get("result") != "PASS":
        abort(f"T08 result is {t08.get('result')} - T09 must not run.")
    expected_hash = json.loads(T08_PRECHECK.read_text(encoding="utf-8"))[
        "expected_after"]["canonical_sha256"]
    print("PASS: T08 result PASS")

    netbox = NetBox()
    print("\n[2] POST-T08 STATE")
    state = verify_equivalent_state(netbox, START_SET, "PRE")
    if state["expected_sha256"] != expected_hash:
        abort("Post-T08 canonical hash differs from the T08 precheck expectation.")
    print(f"PASS: 110-address state equals T08 expectation {expected_hash[:12]}...")

    print("\n[3] RELEASED ADDRESSES ABSENT IN ALL VRFS")
    leftovers = {str(a): netbox.count("ipam/ip-addresses/", {"address": str(a)})
                 for a in RELEASED}
    if any(leftovers.values()):
        abort(f"Objects still exist for released addresses: {leftovers}")
    print("PASS: 0 NetBox objects for 10.20.30.160-169 (any VRF)")

    print("\n[4] LIFECYCLE EXPECTATION")
    _, rows = read_csv_rows()
    csv_next = find_next_available(csv_prefix_addresses(rows), WINDOW_START, WINDOW_END)
    nb_next = find_next_available(netbox.prefix_addresses(), WINDOW_START, WINDOW_END)
    native = netbox.get(f"ipam/prefixes/{PREFIX_ID}/available-ips/", {"limit": 1})
    native_first = native.json()[0]["address"] if native.ok and native.json() else None
    print(f"CSV next available (window)    : {csv_next}")
    print(f"NetBox next available (window) : {nb_next}")
    print(f"NetBox native first free       : {native_first} (whole prefix, no window)")
    if str(csv_next) != "10.20.30.160" or str(nb_next) != "10.20.30.160":
        abort("Next available address is not 10.20.30.160 in both sources.")
    print("PASS: both sources will re-use the lowest released address first")

    evidence = {
        "test_id": "T09", "test_name": "Reallocate released IP", "mode": "precheck",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "t08_result": t08.get("result"),
        "start_state": state, "production_csv_sha256": file_sha256(CSV_FILE),
        "released_addresses": [str(a) for a in RELEASED],
        "leftover_objects": leftovers,
        "window": f"{WINDOW_START}-{WINDOW_END}",
        "csv_next_available": str(csv_next), "netbox_next_available": str(nb_next),
        "netbox_native_first_free": native_first,
        "closure_target_sha256": canonical_hash(BASELINE_SET),
        "writes_performed": False,
    }
    write_json(PRECHECK_FILE, evidence)
    print(f"\nEvidence : {PRECHECK_FILE}")
    banner("T09 RE-ALLOCATION PRECHECK: PASS\nNo CSV or NetBox object was modified.")


if __name__ == "__main__":
    main()
