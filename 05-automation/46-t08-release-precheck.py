"""
T08 - Release IP addresses: PRECHECK (read-only).

Fixes and verifies the 10 controlled release targets 10.20.30.160-169
(all created by T02) before the stateful run (47-run-t08-release-ip.py):

    - CSV and NetBox (global table) both equal the 120-address baseline
      (canonical SHA256 c01f9570...a286)
    - each target appears exactly once in the CSV, with test_id T02
    - each target is exactly one NetBox object that is safe to release:
      global table, T02 description, no assigned interface, no NAT,
      not the primary / OOB IP of any device
    - the NetBox change log API is reachable and already holds the T02
      "create" record of every target (traceability baseline)
    - T09 expectation: after the release, the lowest free address in the
      window 10.20.30.100-254 must be 10.20.30.160

Records object IDs and last_updated stamps so the run can refuse to delete
anything that changed after this precheck.

Writes 07-testing/raw/t08-release-precheck.json (refuses to overwrite).
No CSV or NetBox object is modified.
"""

import ipaddress
from datetime import datetime, timezone

from ipam_experiment_common import (
    BASELINE_SET, BASELINE_SHA256, CSV_FILE, RAW_DIR, NetBox, abort,
    address_range, banner, canonical_hash, file_sha256, find_next_available,
    read_csv_rows, refuse_existing, verify_equivalent_state, write_json,
)

RELEASE_SET = address_range(ipaddress.ip_address("10.20.30.160"),
                            ipaddress.ip_address("10.20.30.169"))
RELEASE_ORDER = sorted(RELEASE_SET, key=int)
WINDOW_START = ipaddress.ip_address("10.20.30.100")
WINDOW_END = ipaddress.ip_address("10.20.30.254")
PRECHECK_FILE = RAW_DIR / "t08-release-precheck.json"


def main():
    banner("T08 RELEASE IP - PRECHECK")
    print("\nMODE: READ-ONLY (CSV write DISABLED, NetBox POST/PATCH/DELETE DISABLED)")
    refuse_existing(PRECHECK_FILE)
    netbox = NetBox()

    # [1] Baseline equivalence
    print("\n[1] BASELINE")
    state = verify_equivalent_state(netbox, BASELINE_SET, "PRE")
    if state["expected_sha256"] != BASELINE_SHA256:
        abort("Canonical baseline hash differs from the post-T03 reference.")
    print(f"PASS: canonical hash equals post-T03 reference {BASELINE_SHA256[:12]}...")

    # [2] CSV targets
    print("\n[2] CSV TARGETS")
    _, rows = read_csv_rows()
    csv_targets = {}
    for address in RELEASE_ORDER:
        matches = [r for r in rows if r.get("ip_address", "").strip() == str(address)]
        if len(matches) != 1 or matches[0].get("test_id") != "T02":
            abort(f"CSV: {address} must appear exactly once with test_id T02.")
        csv_targets[str(address)] = matches[0]
    print(f"PASS: {len(csv_targets)} targets present exactly once in CSV (test_id T02)")

    # [3] NetBox targets
    print("\n[3] NETBOX TARGETS")
    targets = []
    for address in RELEASE_ORDER:
        records = netbox.get_all("ipam/ip-addresses/",
                                 {"address": str(address), "vrf_id": "null"})
        if len(records) != 1:
            abort(f"NetBox: {address} must be exactly one global-table object.")
        r = records[0]
        checks = {
            "global_table": r.get("vrf") is None,
            "t02_description": str(r.get("description", "")).startswith("T02"),
            "no_assigned_interface": r.get("assigned_object_id") in (None, ""),
            "no_nat": r.get("nat_inside") is None and not r.get("nat_outside"),
            "not_primary_ip": netbox.count("dcim/devices/", {"primary_ip4_id": r["id"]}) == 0,
            "not_oob_ip": netbox.count("dcim/devices/", {"oob_ip_id": r["id"]}) == 0,
        }
        changes = netbox.get_all("core/object-changes/",
                                 {"changed_object_type": "ipam.ipaddress",
                                  "changed_object_id": r["id"]})
        creates = [c for c in changes if (c.get("action") or {}).get("value") == "create"]
        checks["changelog_create_record"] = len(creates) >= 1
        ok = all(checks.values())
        targets.append({"address": str(address), "object_id": r["id"],
                        "netbox_address": r["address"],
                        "status": (r.get("status") or {}).get("value"),
                        "description": r.get("description"),
                        "last_updated": r.get("last_updated"),
                        "changelog_records": len(changes),
                        "changelog_create_time": creates[0]["time"] if creates else None,
                        "checks": checks, "safe_to_release": ok})
        print(f"{str(address):<14} id={r['id']:<5} changes={len(changes)} safe={ok}"
              + ("" if ok else f"  FAILED: {[k for k, v in checks.items() if not v]}"))
        if not ok:
            abort(f"NetBox: {address} failed release safety checks.")
    print("PASS: all 10 NetBox objects are safe controlled T02 test objects")

    # [4] Expected outcomes
    print("\n[4] EXPECTED OUTCOMES")
    after = BASELINE_SET - RELEASE_SET
    next_free = find_next_available(after, WINDOW_START, WINDOW_END)
    print(f"Allocations after release     : {len(after)} (110 expected)")
    print(f"Utilisation after release     : {round(len(after) / 254 * 100, 4)} %")
    print(f"Next available after release  : {next_free} (T09 must reuse it)")
    print(f"Expected post-T08 SHA256      : {canonical_hash(after)}")
    if len(after) != 110 or str(next_free) != "10.20.30.160":
        abort("Expected post-release outcome is inconsistent.")

    evidence = {
        "test_id": "T08", "test_name": "Release an IP", "mode": "precheck",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "release_targets": [str(a) for a in RELEASE_ORDER],
        "baseline_state": state,
        "production_csv_sha256": file_sha256(CSV_FILE),
        "netbox_targets": targets,
        "expected_after": {"allocations": len(after),
                           "utilisation_pct": round(len(after) / 254 * 100, 4),
                           "canonical_sha256": canonical_hash(after),
                           "next_available": str(next_free)},
        "release_semantics": ("NetBox: deleting the IPAddress object returns the address to "
                              "the available pool; the change log keeps a pre-change snapshot. "
                              "CSV: the row is removed from the file."),
        "writes_performed": False,
    }
    write_json(PRECHECK_FILE, evidence)
    print(f"\nEvidence : {PRECHECK_FILE}")
    banner("T08 RELEASE PRECHECK: PASS\nNo CSV or NetBox object was modified.")


if __name__ == "__main__":
    main()
