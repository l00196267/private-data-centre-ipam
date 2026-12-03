"""
T08 - Release IP addresses: RUN (STATEFUL - runs once).

Follows 46-t08-release-precheck.py. Releases the 10 controlled T02 test
addresses 10.20.30.160-169 in both methods, paired, order alternated:

    manual_csv : read file, remove the row, atomic rewrite (CRLF kept)
    netbox_api : GET the object fixed by the precheck, re-verify it is
                 unchanged and safe, DELETE /api/ipam/ip-addresses/{id}/

DELETE justification: in NetBox, deleting the IPAddress object IS the
release (the address returns to the available pool) and the change log
keeps a pre-change snapshot. Deletion is limited to the 10 object IDs
fixed by the precheck; an object whose last_updated stamp or safety checks
changed since then is never deleted. Full backups of the production CSV
and of the 10 NetBox objects are written before the first change. T09
re-allocates the same addresses and restores the 120-address dataset.

Post-release verification (untimed):
    - CSV and NetBox both equal the 110-address expected set
    - NetBox available-ips (limit=0) lists all 10 released addresses
    - NetBox change log holds a "delete" record with prechange_data for
      each released object; the CSV keeps no history of removed rows

Writes (refuses to overwrite):
    07-testing/raw/t08-pre-release-manual-ipam-backup.csv
    07-testing/raw/t08-pre-release-netbox-objects.json
    07-testing/raw/t08-release-runs.csv
    07-testing/raw/t08-release-result.json
    07-testing/processed/t08-release-summary.json
"""

import ipaddress
import json
import shutil
import time

from ipam_experiment_common import (
    BASELINE_SET, CSV_FILE, PROCESSED_DIR, RAW_DIR, NetBox, abort,
    address_range, banner, canonical_hash, csv_prefix_addresses, elapsed_ms,
    file_sha256, read_csv_rows, refuse_existing, summarize, utc_now,
    verify_equivalent_state, write_csv_rows_atomic, write_json, write_runs_csv,
)

RELEASE_SET = address_range(ipaddress.ip_address("10.20.30.160"),
                            ipaddress.ip_address("10.20.30.169"))
RELEASE_ORDER = sorted(RELEASE_SET, key=int)
EXPECTED_AFTER = BASELINE_SET - RELEASE_SET
PREFIX_ID = 14
USABLE = 254

PRECHECK_FILE = RAW_DIR / "t08-release-precheck.json"
CSV_BACKUP = RAW_DIR / "t08-pre-release-manual-ipam-backup.csv"
NB_BACKUP = RAW_DIR / "t08-pre-release-netbox-objects.json"
RUNS_FILE = RAW_DIR / "t08-release-runs.csv"
RAW_FILE = RAW_DIR / "t08-release-result.json"
SUMMARY_FILE = PROCESSED_DIR / "t08-release-summary.json"
FIELDS = ["test_id", "run", "method", "address", "start_timestamp",
          "lookup_ms", "write_ms", "elapsed_ms", "success", "http_status",
          "object_id", "records_after", "state_equal_after_pair"]


def csv_release(address):
    t0 = time.perf_counter_ns()
    headers, rows = read_csv_rows()
    remaining = [r for r in rows if r.get("ip_address", "").strip() != str(address)]
    removed = len(rows) - len(remaining)
    t1 = time.perf_counter_ns()
    if removed != 1:
        abort(f"CSV: expected exactly one row for {address}, found {removed}.")
    write_csv_rows_atomic(CSV_FILE, remaining, headers)
    t2 = time.perf_counter_ns()
    return {"lookup_ms": elapsed_ms(t0, t1), "write_ms": elapsed_ms(t1, t2),
            "elapsed_ms": elapsed_ms(t0, t2), "success": True,
            "http_status": "", "object_id": "", "records_after": len(remaining)}


def still_safe(record, fixed):
    return (record.get("last_updated") == fixed["last_updated"]
            and ipaddress.ip_interface(record["address"]).ip == ipaddress.ip_address(fixed["address"])
            and record.get("vrf") is None
            and record.get("assigned_object_id") in (None, "")
            and record.get("nat_inside") is None and not record.get("nat_outside")
            and str(record.get("description", "")).startswith("T02"))


def netbox_release(netbox, fixed):
    object_id = fixed["object_id"]
    t0 = time.perf_counter_ns()
    response = netbox.get(f"ipam/ip-addresses/{object_id}/")
    t1 = time.perf_counter_ns()
    if response.status_code != 200 or not still_safe(response.json(), fixed):
        abort(f"NetBox: object {object_id} ({fixed['address']}) changed since the "
              f"precheck or is not safe - refusing to delete.")
    t2 = time.perf_counter_ns()
    deleted = netbox.delete(f"ipam/ip-addresses/{object_id}/")
    t3 = time.perf_counter_ns()
    if deleted.status_code != 204:
        abort(f"DELETE {object_id} returned HTTP {deleted.status_code} - stopping.")
    return {"lookup_ms": elapsed_ms(t0, t1), "write_ms": elapsed_ms(t2, t3),
            "elapsed_ms": elapsed_ms(t0, t3), "success": True,
            "http_status": deleted.status_code, "object_id": object_id,
            "records_after": ""}


def main():
    banner("T08 RELEASE IP - STATEFUL CONTROLLED EXPERIMENT (RUNS ONCE)")
    refuse_existing(CSV_BACKUP, NB_BACKUP, RUNS_FILE, RAW_FILE, SUMMARY_FILE)
    if not PRECHECK_FILE.exists():
        abort("Run 46-t08-release-precheck.py first.")
    precheck = json.loads(PRECHECK_FILE.read_text(encoding="utf-8"))
    fixed = {t["address"]: t for t in precheck["netbox_targets"]}
    if sorted(fixed) != sorted(str(a) for a in RELEASE_ORDER):
        abort("Precheck targets differ from the release set.")
    if file_sha256(CSV_FILE) != precheck["production_csv_sha256"]:
        abort("Production CSV changed since the precheck.")

    netbox = NetBox()
    print("\n[1] PRE-STATE")
    before = verify_equivalent_state(netbox, BASELINE_SET, "PRE")

    # Backups first, before any change.
    print("\n[2] BACKUPS")
    shutil.copyfile(CSV_FILE, CSV_BACKUP)
    objects = []
    for address in RELEASE_ORDER:
        r = netbox.get(f"ipam/ip-addresses/{fixed[str(address)]['object_id']}/")
        if r.status_code != 200 or not still_safe(r.json(), fixed[str(address)]):
            abort(f"Pre-release safety check failed for {address} - nothing changed.")
        objects.append(r.json())
    write_json(NB_BACKUP, objects)
    print(f"CSV backup    : {CSV_BACKUP.name}  {file_sha256(CSV_BACKUP)}")
    print(f"NetBox backup : {NB_BACKUP.name}  ({len(objects)} objects)")

    # Paired releases.
    print("\n[3] PAIRED RELEASES")
    runs = []
    for run, address in enumerate(RELEASE_ORDER, start=1):
        order = ("csv", "netbox") if run % 2 else ("netbox", "csv")
        pair = []
        for method in order:
            start = utc_now()
            result = (csv_release(address) if method == "csv"
                      else netbox_release(netbox, fixed[str(address)]))
            pair.append({"test_id": "T08", "run": run,
                         "method": "manual_csv" if method == "csv" else "netbox_api",
                         "address": str(address), "start_timestamp": start, **result})
        expected = BASELINE_SET - set(RELEASE_ORDER[:run])
        _, rows = read_csv_rows()
        csv_set = set(csv_prefix_addresses(rows))
        nb_set = set(netbox.prefix_addresses())
        equal = csv_set == nb_set == expected
        for row in pair:
            row["state_equal_after_pair"] = equal
            runs.append(row)
        print(f"run {run:02d} release {str(address):<14} "
              + " | ".join(f"{r['method']} {r['elapsed_ms']:>9} ms" for r in pair)
              + f"  equal={equal}")
        if not equal:
            write_runs_csv(RUNS_FILE, runs, FIELDS)
            abort("State diverged after pair - stopping (runs and backups saved).")
    write_runs_csv(RUNS_FILE, runs, FIELDS)

    # Post-release verification.
    print("\n[4] POST-STATE")
    after = verify_equivalent_state(netbox, EXPECTED_AFTER, "POST")

    print("\n[5] NETBOX AVAILABILITY")
    avail = netbox.get(f"ipam/prefixes/{PREFIX_ID}/available-ips/", {"limit": 0})
    available = {ipaddress.ip_interface(a["address"]).ip for a in avail.json()} if avail.ok else set()
    released_available = RELEASE_SET <= available
    nb_util = round((USABLE - len(available)) / USABLE * 100, 4)
    print(f"available-ips (limit=0)       : {len(available)}")
    print(f"All 10 released now available : {released_available}")
    print(f"NetBox utilisation            : {nb_util} %")

    print("\n[6] TRACEABILITY (NetBox change log)")
    trace = []
    for address in RELEASE_ORDER:
        oid = fixed[str(address)]["object_id"]
        changes = netbox.get_all("core/object-changes/",
                                 {"changed_object_type": "ipam.ipaddress",
                                  "changed_object_id": oid})
        deletes = [c for c in changes if (c.get("action") or {}).get("value") == "delete"]
        d = deletes[0] if deletes else {}
        entry = {"address": str(address), "object_id": oid,
                 "lifecycle_actions": [(c.get("action") or {}).get("value")
                                       for c in sorted(changes, key=lambda c: c["time"])],
                 "delete_recorded": bool(deletes),
                 "delete_time": d.get("time"), "delete_user": d.get("user_name"),
                 "delete_request_id": d.get("request_id"),
                 "prechange_address": (d.get("prechange_data") or {}).get("address"),
                 "prechange_description": (d.get("prechange_data") or {}).get("description")}
        trace.append(entry)
        print(f"{str(address):<14} id={oid:<5} actions={entry['lifecycle_actions']} "
              f"prechange={entry['prechange_address']}")
    trace_ok = all(t["delete_recorded"] and t["prechange_address"] for t in trace)
    csv_history = any(r.get("ip_address", "").strip() in {str(a) for a in RELEASE_SET}
                      for r in read_csv_rows()[1])
    print(f"Delete records with snapshot  : {sum(t['delete_recorded'] for t in trace)}/10")
    print(f"CSV retains released rows     : {csv_history} (history only in backup file)")

    all_equal = all(r["state_equal_after_pair"] for r in runs)
    passed = (all_equal and after["equivalent"] and released_available
              and nb_util == round(len(EXPECTED_AFTER) / USABLE * 100, 4) and trace_ok)

    def timing(method, field="elapsed_ms"):
        return summarize([r[field] for r in runs if r["method"] == method])

    result = {
        "test_id": "T08", "test_name": "Release an IP",
        "released": [str(a) for a in RELEASE_ORDER],
        "starting_allocations": len(BASELINE_SET),
        "final_allocations": len(EXPECTED_AFTER),
        "manual_csv": {"successes": sum(r["success"] for r in runs if r["method"] == "manual_csv"),
                       "timing": timing("manual_csv"),
                       "write_only": timing("manual_csv", "write_ms")},
        "netbox_api": {"successes": sum(r["success"] for r in runs if r["method"] == "netbox_api"),
                       "timing": timing("netbox_api"),
                       "delete_only": timing("netbox_api", "write_ms"),
                       "deleted_object_ids": [r["object_id"] for r in runs
                                              if r["method"] == "netbox_api"]},
        "all_pairs_equal": all_equal,
        "netbox_availability": {"available_ips": len(available),
                                "released_all_available": released_available,
                                "utilisation_pct": nb_util},
        "traceability": {"netbox_change_log": trace,
                         "netbox_delete_records_with_snapshot": sum(
                             1 for t in trace if t["delete_recorded"] and t["prechange_address"]),
                         "csv_retains_history": csv_history},
        "backups": {"csv": CSV_BACKUP.name, "csv_sha256": file_sha256(CSV_BACKUP),
                    "netbox": NB_BACKUP.name},
        "state_before": before, "state_after": after,
        "post_t08_canonical_sha256": canonical_hash(EXPECTED_AFTER),
        "result": "PASS" if passed else "FAIL",
    }
    write_json(RAW_FILE, result)

    summary = {
        "test_id": "T08", "released": len(RELEASE_ORDER),
        "final_allocations": len(EXPECTED_AFTER),
        "all_pairs_equal": all_equal,
        "manual_csv": {"successes": result["manual_csv"]["successes"],
                       "median_ms": result["manual_csv"]["timing"]["median_ms"],
                       "history_retained": csv_history},
        "netbox_api": {"successes": result["netbox_api"]["successes"],
                       "median_ms": result["netbox_api"]["timing"]["median_ms"],
                       "released_visible_as_available": released_available,
                       "change_log_delete_records": result["traceability"][
                           "netbox_delete_records_with_snapshot"]},
        "result": result["result"],
        "conclusion": (
            "Both methods released the same 10 addresses with equivalent state after every "
            "pair. NetBox immediately exposed them as available and kept an auditable delete "
            "record with a pre-change snapshot for each object; the flat CSV retained no "
            "record of the removed rows outside the manual backup."
            if passed else "Expected outcomes not fully observed - see raw evidence."),
    }
    write_json(SUMMARY_FILE, summary)
    print(f"\nRaw      : {RAW_FILE}\nRuns     : {RUNS_FILE}\nSummary  : {SUMMARY_FILE}")
    banner(f"T08 RELEASE IP EXPERIMENT: {result['result']}")
    if not passed:
        raise SystemExit(2)


if __name__ == "__main__":
    main()
