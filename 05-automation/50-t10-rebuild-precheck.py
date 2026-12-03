"""
T10 - Rebuild environment / reproducibility: PRECHECK (read-only, after T09).

Gate for the stateful T10 run (51-run-t10-rebuild-reproducibility.py),
which rebuilds the exported IPAM source of truth into an isolated, tagged
VRF "T10-REBUILD" and never modifies the global table.

Checks:
    - T09 summary exists with result PASS
    - CSV and NetBox (global table) equal the 120-address baseline
    - VRF "T10-REBUILD" does not exist and no object carries tag
      "t10-rebuild" (the run must start from an empty isolated target)
    - global-table prefixes have no duplicate CIDRs (the rebuild VRF uses
      enforce_unique, so a duplicate would fail mid-build)
    - impact assessment: global CONTAINER prefixes that would count the
      rebuilt IPs in their native utilisation while the VRF exists
      (NetBox containers in the global table aggregate all VRFs)

Writes 07-testing/raw/t10-rebuild-precheck.json (refuses to overwrite).
No CSV or NetBox object is modified.
"""

import ipaddress
import json
from collections import Counter
from datetime import datetime, timezone

from ipam_experiment_common import (
    BASELINE_SET, BASELINE_SHA256, CSV_FILE, PROCESSED_DIR, RAW_DIR,
    TARGET_PREFIX, NetBox, abort, banner, file_sha256, refuse_existing,
    verify_equivalent_state, write_json,
)

VRF_NAME = "T10-REBUILD"
TAG_SLUG = "t10-rebuild"
T09_SUMMARY = PROCESSED_DIR / "t09-reallocation-summary.json"
PRECHECK_FILE = RAW_DIR / "t10-rebuild-precheck.json"


def main():
    banner("T10 REBUILD / REPRODUCIBILITY - PRECHECK")
    print("\nMODE: READ-ONLY (CSV write DISABLED, NetBox POST/PATCH/DELETE DISABLED)")
    refuse_existing(PRECHECK_FILE)

    print("\n[1] T09 GATE")
    if not T09_SUMMARY.exists():
        abort("T09 summary not found - run T09 first.")
    t09 = json.loads(T09_SUMMARY.read_text(encoding="utf-8"))
    if t09.get("result") != "PASS":
        abort(f"T09 result is {t09.get('result')} - T10 must not run.")
    print("PASS: T09 result PASS")

    netbox = NetBox()
    print("\n[2] BASELINE")
    state = verify_equivalent_state(netbox, BASELINE_SET, "PRE")
    if state["netbox_sha256"] != BASELINE_SHA256:
        abort("NetBox baseline hash differs from the post-T03 reference.")

    print("\n[3] ISOLATED TARGET IS EMPTY")
    vrfs = netbox.get_all("ipam/vrfs/", {"name": VRF_NAME})
    tags = netbox.get_all("extras/tags/", {"slug": TAG_SLUG})
    tagged = {}
    if tags:
        for path in ("ipam/vrfs/", "ipam/prefixes/", "ipam/ip-addresses/"):
            tagged[path] = netbox.count(path, {"tag": TAG_SLUG})
    print(f"VRF {VRF_NAME} exists           : {bool(vrfs)}")
    print(f"Tag {TAG_SLUG} exists           : {bool(tags)}")
    print(f"Objects tagged {TAG_SLUG}       : {tagged or 0}")
    if vrfs or any(tagged.values()):
        abort("Isolated rebuild target is not empty - inspect before running T10.")
    print("PASS: rebuild target is empty")

    print("\n[4] GLOBAL SOURCE OF TRUTH TO EXPORT")
    prefixes = netbox.get_all("ipam/prefixes/", {"vrf_id": "null"})
    cidrs = [p["prefix"] for p in prefixes]
    dupes = {c: n for c, n in Counter(cidrs).items() if n > 1}
    statuses = Counter((p.get("status") or {}).get("value") for p in prefixes)
    ip_records = netbox.prefix_ip_records()
    global_ip_total = netbox.count("ipam/ip-addresses/", {"vrf_id": "null"})
    all_prefix_total = netbox.count("ipam/prefixes/")
    print(f"Global prefixes                 : {len(prefixes)}  {dict(statuses)}")
    print(f"All prefixes (any VRF)          : {all_prefix_total}")
    print(f"Duplicate global CIDRs          : {dupes or 'none'}")
    print(f"Controlled IPs to export        : {len(ip_records)}")
    print(f"Global IP total (not exported)  : {global_ip_total}")
    if dupes:
        abort("Duplicate global CIDRs would fail the enforce_unique rebuild VRF.")
    if len(ip_records) != len(BASELINE_SET):
        abort("Controlled IP export size is not 120.")

    print("\n[5] IMPACT WHILE THE REBUILD VRF EXISTS")
    containers = [p for p in prefixes
                  if (p.get("status") or {}).get("value") == "container"
                  and TARGET_PREFIX.subnet_of(ipaddress.ip_network(p["prefix"]))]
    for p in containers:
        print(f"Container {p['prefix']:<16} (id {p['id']}) would aggregate the rebuilt IPs/prefixes")
    print(f"Objects the run will create     : 1 VRF, <=1 tag, {len(prefixes)} prefixes, "
          f"{len(ip_records)} IPs (per cold build)")
    print("Unfiltered queries on 10.20.30.0/24 (scripts 31-36) would see 240 IPs "
          "while the VRF is populated.")

    evidence = {
        "test_id": "T10", "test_name": "Rebuild environment / reproducibility",
        "mode": "precheck", "timestamp": datetime.now(timezone.utc).isoformat(),
        "t09_result": t09.get("result"), "baseline_state": state,
        "production_csv_sha256": file_sha256(CSV_FILE),
        "rebuild_target": {"vrf": VRF_NAME, "vrf_exists": bool(vrfs),
                           "tag": TAG_SLUG, "tag_exists": bool(tags),
                           "tagged_objects": tagged},
        "global_source": {"prefixes": len(prefixes), "prefix_status_counts": dict(statuses),
                          "duplicate_cidrs": dupes, "controlled_ips": len(ip_records),
                          "global_ip_total": global_ip_total,
                          "all_prefix_total": all_prefix_total},
        "impact_containers": [{"id": p["id"], "prefix": p["prefix"]} for p in containers],
        "writes_performed": False,
    }
    write_json(PRECHECK_FILE, evidence)
    print(f"\nEvidence : {PRECHECK_FILE}")
    banner("T10 REBUILD PRECHECK: PASS\nNo CSV or NetBox object was modified.")


if __name__ == "__main__":
    main()
