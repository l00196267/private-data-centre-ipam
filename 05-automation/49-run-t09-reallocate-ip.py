"""
T09 - Re-allocate released IP addresses: RUN (STATEFUL - runs once, after T08).

Follows 48-t09-reallocate-precheck.py. 10 paired iterations, order
alternated. Each method must (1) discover the next available address in
the T01 window 10.20.30.100-254 and (2) allocate it:

    manual_csv : read file, lowest free address in window, append row
    netbox_api : read prefix IPs from NetBox, lowest free address in window,
                 POST /api/ipam/ip-addresses/

The discovery algorithm and window are identical for both methods (same as
T01), so only the source of truth differs. Lifecycle correctness = the
discovered address is the lowest released address (.160, .161 ... .169),
not a fresh one (.220). An address is never allocated if discovery
returns anything else; the run stops at the first failure.

Closure: both datasets must again equal the 120-address post-T03 baseline
(canonical SHA256 c01f9570...a286) and NetBox utilisation must return to
47.2441 %. The NetBox change log is read to reconstruct each address's
full lifecycle (T02 create -> T08 delete on the old object, T09 create on
the new object). The CSV is compared byte-for-byte with the pre-T08 backup
to record whether the flat file itself returned to its original form.

Writes (refuses to overwrite):
    07-testing/raw/t09-reallocation-runs.csv
    07-testing/raw/t09-reallocation-result.json
    07-testing/processed/t09-reallocation-summary.json
"""

import ipaddress
import json
import time

from ipam_experiment_common import (
    BASELINE_SET, BASELINE_SHA256, CSV_FILE, PROCESSED_DIR, RAW_DIR,
    TARGET_PREFIX, NetBox, abort, address_range, append_csv_row, banner,
    csv_prefix_addresses, elapsed_ms, file_sha256, find_next_available,
    read_csv_rows, refuse_existing, summarize, utc_now,
    verify_equivalent_state, write_json, write_runs_csv,
)

WINDOW_START = ipaddress.ip_address("10.20.30.100")
WINDOW_END = ipaddress.ip_address("10.20.30.254")
RELEASED = sorted(address_range(ipaddress.ip_address("10.20.30.160"),
                                ipaddress.ip_address("10.20.30.169")), key=int)
START_SET = BASELINE_SET - set(RELEASED)
DESCRIPTION = "T09 controlled re-allocation of released IP"
PREFIX_ID = 14
USABLE = 254

PRECHECK_FILE = RAW_DIR / "t09-reallocation-precheck.json"
T08_PRECHECK = RAW_DIR / "t08-release-precheck.json"
T08_CSV_BACKUP = RAW_DIR / "t08-pre-release-manual-ipam-backup.csv"
RUNS_FILE = RAW_DIR / "t09-reallocation-runs.csv"
RAW_FILE = RAW_DIR / "t09-reallocation-result.json"
SUMMARY_FILE = PROCESSED_DIR / "t09-reallocation-summary.json"
FIELDS = ["test_id", "run", "method", "expected_address", "chosen_address",
          "start_timestamp", "discover_ms", "allocate_ms", "elapsed_ms",
          "lifecycle_correct", "http_status", "object_id",
          "state_equal_after_pair", "notes"]


def csv_reallocate(expected):
    t0 = time.perf_counter_ns()
    _, rows = read_csv_rows()
    chosen = find_next_available(csv_prefix_addresses(rows), WINDOW_START, WINDOW_END)
    t1 = time.perf_counter_ns()
    if chosen != expected:
        return {"chosen_address": str(chosen), "discover_ms": elapsed_ms(t0, t1),
                "allocate_ms": 0, "elapsed_ms": elapsed_ms(t0, t1),
                "lifecycle_correct": False, "http_status": "", "object_id": "",
                "notes": "not allocated: wrong discovery result"}
    append_csv_row(CSV_FILE, {"ip_address": str(chosen), "prefix": str(TARGET_PREFIX),
                              "status": "allocated", "description": DESCRIPTION,
                              "test_id": "T09", "method": "manual-csv"})
    t2 = time.perf_counter_ns()
    return {"chosen_address": str(chosen), "discover_ms": elapsed_ms(t0, t1),
            "allocate_ms": elapsed_ms(t1, t2), "elapsed_ms": elapsed_ms(t0, t2),
            "lifecycle_correct": True, "http_status": "", "object_id": "", "notes": ""}


def netbox_reallocate(netbox, expected):
    t0 = time.perf_counter_ns()
    chosen = find_next_available(netbox.prefix_addresses(), WINDOW_START, WINDOW_END)
    t1 = time.perf_counter_ns()
    if chosen != expected:
        return {"chosen_address": str(chosen), "discover_ms": elapsed_ms(t0, t1),
                "allocate_ms": 0, "elapsed_ms": elapsed_ms(t0, t1),
                "lifecycle_correct": False, "http_status": "", "object_id": "",
                "notes": "not allocated: wrong discovery result"}
    response = netbox.post("ipam/ip-addresses/", {
        "address": f"{chosen}/{TARGET_PREFIX.prefixlen}",
        "status": "active", "description": DESCRIPTION})
    t2 = time.perf_counter_ns()
    ok = response.status_code == 201
    return {"chosen_address": str(chosen), "discover_ms": elapsed_ms(t0, t1),
            "allocate_ms": elapsed_ms(t1, t2), "elapsed_ms": elapsed_ms(t0, t2),
            "lifecycle_correct": ok, "http_status": response.status_code,
            "object_id": response.json().get("id") if ok else "",
            "notes": "" if ok else response.text[:500]}


def changes_for(netbox, object_id):
    records = netbox.get_all("core/object-changes/",
                             {"changed_object_type": "ipam.ipaddress",
                              "changed_object_id": object_id})
    return [{"object_id": object_id, "action": (c.get("action") or {}).get("value"),
             "time": c.get("time"), "user": c.get("user_name"),
             "description": ((c.get("postchange_data") or c.get("prechange_data") or {})
                             .get("description"))}
            for c in sorted(records, key=lambda c: c["time"])]


def main():
    banner("T09 RE-ALLOCATE RELEASED IP - STATEFUL CONTROLLED EXPERIMENT (RUNS ONCE)")
    refuse_existing(RUNS_FILE, RAW_FILE, SUMMARY_FILE)
    if not PRECHECK_FILE.exists():
        abort("Run 48-t09-reallocate-precheck.py first.")
    precheck = json.loads(PRECHECK_FILE.read_text(encoding="utf-8"))
    if file_sha256(CSV_FILE) != precheck["production_csv_sha256"]:
        abort("Production CSV changed since the T09 precheck.")
    if not CSV_FILE.read_bytes().endswith(b"\n"):
        abort("Production CSV does not end with a newline - append would corrupt a row.")
    old_ids = {t["address"]: t["object_id"] for t in
               json.loads(T08_PRECHECK.read_text(encoding="utf-8"))["netbox_targets"]}

    netbox = NetBox()
    print("\n[1] PRE-STATE")
    before = verify_equivalent_state(netbox, START_SET, "PRE")

    print("\n[2] PAIRED RE-ALLOCATIONS")
    runs = []
    for run, expected in enumerate(RELEASED, start=1):
        order = ("csv", "netbox") if run % 2 else ("netbox", "csv")
        pair = []
        for method in order:
            start = utc_now()
            result = (csv_reallocate(expected) if method == "csv"
                      else netbox_reallocate(netbox, expected))
            pair.append({"test_id": "T09", "run": run,
                         "method": "manual_csv" if method == "csv" else "netbox_api",
                         "expected_address": str(expected), "start_timestamp": start,
                         **result})
        target = START_SET | set(RELEASED[:run])
        _, rows = read_csv_rows()
        equal = set(csv_prefix_addresses(rows)) == set(netbox.prefix_addresses()) == target
        for row in pair:
            row["state_equal_after_pair"] = equal
            runs.append(row)
        print(f"run {run:02d} expect {str(expected):<14} "
              + " | ".join(f"{r['method']} -> {r['chosen_address']} {r['elapsed_ms']:>9} ms"
                           for r in pair)
              + f" | equal={equal}")
        if not equal or not all(r["lifecycle_correct"] for r in pair):
            write_runs_csv(RUNS_FILE, runs, FIELDS)
            abort("Lifecycle or state check failed - stopping (runs saved).")
    write_runs_csv(RUNS_FILE, runs, FIELDS)

    print("\n[3] CLOSURE")
    after = verify_equivalent_state(netbox, BASELINE_SET, "POST")
    closure = after["csv_sha256"] == after["netbox_sha256"] == BASELINE_SHA256
    avail = netbox.get(f"ipam/prefixes/{PREFIX_ID}/available-ips/", {"limit": 0})
    nb_util = round((USABLE - len(avail.json())) / USABLE * 100, 4) if avail.ok else None
    csv_bytes_restored = file_sha256(CSV_FILE) == file_sha256(T08_CSV_BACKUP)
    print(f"Address-set hash == baseline   : {closure}")
    print(f"NetBox utilisation             : {nb_util} % (47.2441 expected)")
    print(f"CSV file byte-identical to pre-T08 backup: {csv_bytes_restored} "
          "(row order / descriptions differ after re-allocation)")

    print("\n[4] LIFECYCLE TRACEABILITY (NetBox change log)")
    new_ids = {r["chosen_address"]: r["object_id"] for r in runs if r["method"] == "netbox_api"}
    lifecycle = {}
    for address in (str(a) for a in RELEASED):
        history = changes_for(netbox, old_ids[address]) + changes_for(netbox, new_ids[address])
        lifecycle[address] = history
        print(f"{address:<14} " + " -> ".join(
            f"{h['action']}#{h['object_id']}" for h in history))
    trace_ok = all([h["action"] for h in hist] == ["create", "delete", "create"]
                   for hist in lifecycle.values())
    print(f"Full create->delete->create history for all 10: {trace_ok}")

    lifecycle_all = all(r["lifecycle_correct"] for r in runs)
    passed = (lifecycle_all and closure and after["equivalent"]
              and nb_util == 47.2441 and trace_ok)

    def block(name):
        rows = [r for r in runs if r["method"] == name]
        return {"iterations": len(rows),
                "lifecycle_correct": sum(bool(r["lifecycle_correct"]) for r in rows),
                "discover": summarize([r["discover_ms"] for r in rows]),
                "allocate": summarize([r["allocate_ms"] for r in rows]),
                "total": summarize([r["elapsed_ms"] for r in rows])}

    result = {
        "test_id": "T09", "test_name": "Reallocate released IP",
        "window": f"{WINDOW_START}-{WINDOW_END}",
        "released_addresses": [str(a) for a in RELEASED],
        "manual_csv": block("manual_csv"), "netbox_api": block("netbox_api"),
        "all_pairs_equal": all(r["state_equal_after_pair"] for r in runs),
        "lifecycle_closure_hash_matches_baseline": closure,
        "baseline_sha256": BASELINE_SHA256,
        "netbox_utilisation_after_pct": nb_util,
        "csv_file_byte_identical_to_pre_t08": csv_bytes_restored,
        "netbox_lifecycle_history": lifecycle,
        "netbox_full_history_all_addresses": trace_ok,
        "new_netbox_object_ids": new_ids, "old_netbox_object_ids": old_ids,
        "state_before": before, "state_after": after,
        "result": "PASS" if passed else "FAIL",
    }
    write_json(RAW_FILE, result)

    summary = {
        "test_id": "T09",
        "manual_csv": {"lifecycle_correct": f"{result['manual_csv']['lifecycle_correct']}/10",
                       "median_ms": result["manual_csv"]["total"]["median_ms"],
                       "history_retained": False},
        "netbox_api": {"lifecycle_correct": f"{result['netbox_api']['lifecycle_correct']}/10",
                       "median_ms": result["netbox_api"]["total"]["median_ms"],
                       "history_retained": trace_ok},
        "all_pairs_equal": result["all_pairs_equal"],
        "lifecycle_closure_hash_matches_baseline": closure,
        "netbox_utilisation_after_pct": nb_util,
        "csv_file_byte_identical_to_pre_t08": csv_bytes_restored,
        "result": result["result"],
        "conclusion": (
            "Both methods re-used the released addresses in order (.160-.169) and returned to "
            "the 120-address baseline (hash match). NetBox retained the complete "
            "create -> delete -> create history of every address; the flat CSV holds only the "
            "current rows."
            if passed else "Expected outcomes not fully observed - see raw evidence."),
    }
    write_json(SUMMARY_FILE, summary)
    print(f"\nRaw      : {RAW_FILE}\nRuns     : {RUNS_FILE}\nSummary  : {SUMMARY_FILE}")
    banner(f"T09 RE-ALLOCATION EXPERIMENT: {result['result']}")
    if not passed:
        raise SystemExit(2)


if __name__ == "__main__":
    main()
