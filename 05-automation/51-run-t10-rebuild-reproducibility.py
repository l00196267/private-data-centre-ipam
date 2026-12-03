"""
T10 - Rebuild environment / reproducibility: RUN (STATEFUL - runs once).

Follows 50-t10-rebuild-precheck.py. The global table is NEVER modified.

1. Export the IPAM source of truth from NetBox (18 global-table prefixes +
   the 120 controlled IP objects) to an immutable JSON snapshot, with an
   object-level fingerprint (prefix/status/description/is_pool/
   mark_utilized; address/status/description).

2. Centralised method (Python + REST, declarative converge into the
   isolated, tagged VRF "T10-REBUILD"):
     cold build #1   create VRF + all objects from the export
     re-apply        same converge again - idempotency: must create 0
     teardown #1     delete ONLY objects in that VRF carrying the tag
     cold build #2   rebuild from the same export into a fresh VRF
   Reproducibility = build #1 and build #2 fingerprints are identical and
   equal to the export.
   Final state (required argument):
     --final teardown  remove build #2 too (NetBox returns to pre-T10 state;
                       the change log keeps every create/delete)
     --final keep      leave build #2 in place as visible evidence

3. Manual baseline: rebuild the flat file from the same export twice;
   verify address set, per-row fingerprint and byte-identical output.
   The flat file cannot represent the prefix hierarchy.

Deletion safety: an object is deleted only if it is in the T10 VRF AND
carries the t10-rebuild tag; the VRF only when it is empty. On any failure
the run stops WITHOUT automatic cleanup, leaving the state for inspection.

Writes (refuses to overwrite):
    07-testing/raw/t10-source-of-truth-export.json
    07-testing/raw/t10-rebuilt-manual-ipam-run1.csv / -run2.csv
    07-testing/raw/t10-rebuild-runs.csv
    07-testing/raw/t10-rebuild-result.json
    07-testing/processed/t10-rebuild-summary.json
"""

import argparse
import hashlib
import ipaddress
import json
import time

from ipam_experiment_common import (
    BASELINE_SET, BASELINE_SHA256, CSV_FILE, CSV_HEADERS, PROCESSED_DIR,
    RAW_DIR, TARGET_PREFIX, NetBox, abort, banner, canonical_hash,
    csv_prefix_addresses, elapsed_ms, file_sha256, read_csv_rows,
    refuse_existing, utc_now, verify_equivalent_state, write_csv_rows_atomic,
    write_json, write_runs_csv,
)

VRF_NAME = "T10-REBUILD"
TAG_SLUG = "t10-rebuild"
BATCH = 50

PRECHECK_FILE = RAW_DIR / "t10-rebuild-precheck.json"
EXPORT_FILE = RAW_DIR / "t10-source-of-truth-export.json"
CSV_RUN_FILES = [RAW_DIR / f"t10-rebuilt-manual-ipam-run{i}.csv" for i in (1, 2)]
RUNS_FILE = RAW_DIR / "t10-rebuild-runs.csv"
RAW_FILE = RAW_DIR / "t10-rebuild-result.json"
SUMMARY_FILE = PROCESSED_DIR / "t10-rebuild-summary.json"
FIELDS = ["test_id", "run", "method", "phase", "start_timestamp", "elapsed_ms",
          "vrf_id", "prefixes_created", "ips_created", "prefixes_deleted",
          "ips_deleted", "prefixes_total", "ips_total", "address_sha256",
          "prefix_fingerprint", "ip_fingerprint", "matches_export", "notes"]


def sha(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True).encode("utf-8")).hexdigest()


def prefix_key(p):
    net = ipaddress.ip_network(p["prefix"])
    return (int(net.network_address), net.prefixlen)


def prefix_fp(prefixes):
    return sha(sorted(([p["prefix"], p["status"], p["description"], p["is_pool"],
                        p["mark_utilized"]] for p in prefixes)))


def ip_fp(ips):
    return sha(sorted(([r["address"], r["status"], r["description"]] for r in ips)))


def norm_prefix(p):
    return {"prefix": p["prefix"], "status": (p.get("status") or {}).get("value"),
            "description": p.get("description", ""), "is_pool": bool(p.get("is_pool")),
            "mark_utilized": bool(p.get("mark_utilized"))}


def norm_ip(r):
    return {"address": r["address"], "status": (r.get("status") or {}).get("value"),
            "description": r.get("description", "")}


def export_source(netbox):
    prefixes = sorted((norm_prefix(p) for p in netbox.get_all("ipam/prefixes/", {"vrf_id": "null"})),
                      key=prefix_key)
    ips = sorted((norm_ip(r) for r in netbox.prefix_ip_records()),
                 key=lambda r: int(ipaddress.ip_interface(r["address"]).ip))
    return {"exported_at": utc_now(), "source": "NetBox global table",
            "prefix_count": len(prefixes), "ip_count": len(ips),
            "prefix_fingerprint": prefix_fp(prefixes), "ip_fingerprint": ip_fp(ips),
            "ip_address_sha256": canonical_hash(ipaddress.ip_interface(r["address"]).ip
                                                for r in ips),
            "prefixes": prefixes, "ips": ips}


def ensure_tag(netbox):
    tags = netbox.get_all("extras/tags/", {"slug": TAG_SLUG})
    if tags:
        return tags[0]["id"], False
    r = netbox.post("extras/tags/", {"name": TAG_SLUG, "slug": TAG_SLUG,
                                      "description": "T10 isolated rebuild (experiment)"})
    if r.status_code != 201:
        abort(f"Tag create failed: HTTP {r.status_code} {r.text[:300]}")
    return r.json()["id"], True


def create_vrf(netbox, tag_id):
    if netbox.get_all("ipam/vrfs/", {"name": VRF_NAME}):
        abort(f"VRF {VRF_NAME} already exists - stopping for inspection.")
    r = netbox.post("ipam/vrfs/", {"name": VRF_NAME, "enforce_unique": True,
                                    "description": "T10 isolated rebuild target",
                                    "tags": [tag_id]})
    if r.status_code != 201:
        abort(f"VRF create failed: HTTP {r.status_code} {r.text[:300]}")
    return r.json()["id"]


def bulk_post(netbox, path, objects):
    for i in range(0, len(objects), BATCH):
        r = netbox.post(path, objects[i:i + BATCH])
        if r.status_code != 201:
            abort(f"Bulk POST {path} failed: HTTP {r.status_code} {r.text[:500]} "
                  f"- stopping WITHOUT cleanup; inspect VRF {VRF_NAME}.")


def read_vrf(netbox, vrf_id):
    prefixes = [norm_prefix(p) for p in netbox.get_all("ipam/prefixes/", {"vrf_id": vrf_id})]
    ips = [norm_ip(r) for r in netbox.get_all("ipam/ip-addresses/", {"vrf_id": vrf_id})]
    return prefixes, ips


def converge(netbox, export, vrf_id, tag_id):
    """Declarative converge: create only what is missing in the VRF."""
    t0 = time.perf_counter_ns()
    have_p = {p["prefix"] for p in netbox.get_all("ipam/prefixes/", {"vrf_id": vrf_id})}
    new_p = [{**p, "vrf": vrf_id, "tags": [tag_id]}
             for p in export["prefixes"] if p["prefix"] not in have_p]
    if new_p:
        bulk_post(netbox, "ipam/prefixes/", new_p)
    have_ip = {r["address"] for r in netbox.get_all("ipam/ip-addresses/", {"vrf_id": vrf_id})}
    new_ip = [{**r, "vrf": vrf_id, "tags": [tag_id]}
              for r in export["ips"] if r["address"] not in have_ip]
    if new_ip:
        bulk_post(netbox, "ipam/ip-addresses/", new_ip)
    t1 = time.perf_counter_ns()
    return elapsed_ms(t0, t1), len(new_p), len(new_ip)


def verify_vrf(netbox, export, vrf_id):
    prefixes, ips = read_vrf(netbox, vrf_id)
    pfp, ifp = prefix_fp(prefixes), ip_fp(ips)
    digest = canonical_hash(ipaddress.ip_interface(r["address"]).ip for r in ips)
    return {"prefixes_total": len(prefixes), "ips_total": len(ips),
            "address_sha256": digest, "prefix_fingerprint": pfp, "ip_fingerprint": ifp,
            "matches_export": (pfp == export["prefix_fingerprint"]
                               and ifp == export["ip_fingerprint"]
                               and digest == BASELINE_SHA256)}


def teardown(netbox, vrf_id, tag_id):
    """Delete only objects in the T10 VRF that carry the T10 tag, then the VRF."""
    t0 = time.perf_counter_ns()
    deleted = {}
    for path in ("ipam/ip-addresses/", "ipam/prefixes/"):
        records = netbox.get_all(path, {"vrf_id": vrf_id})
        unsafe = [r["id"] for r in records
                  if (r.get("vrf") or {}).get("id") != vrf_id
                  or TAG_SLUG not in {t.get("slug") for t in r.get("tags", [])}]
        if unsafe:
            abort(f"Teardown refused: untagged/foreign objects in {path}: {unsafe[:10]}")
        ids = [{"id": r["id"]} for r in records]
        for i in range(0, len(ids), BATCH):
            r = netbox.session.delete(netbox.api(path), json=ids[i:i + BATCH], timeout=60)
            if r.status_code != 204:
                abort(f"Bulk DELETE {path} failed: HTTP {r.status_code} {r.text[:300]}")
        deleted[path] = len(ids)
    if netbox.count("ipam/prefixes/", {"vrf_id": vrf_id}) or \
            netbox.count("ipam/ip-addresses/", {"vrf_id": vrf_id}):
        abort("VRF not empty after teardown - refusing to delete the VRF.")
    vrf = netbox.get(f"ipam/vrfs/{vrf_id}/").json()
    if vrf.get("name") != VRF_NAME or TAG_SLUG not in {t.get("slug") for t in vrf.get("tags", [])}:
        abort("VRF identity/tag check failed - refusing to delete it.")
    r = netbox.delete(f"ipam/vrfs/{vrf_id}/")
    if r.status_code != 204:
        abort(f"VRF DELETE failed: HTTP {r.status_code}")
    t1 = time.perf_counter_ns()
    return elapsed_ms(t0, t1), deleted["ipam/prefixes/"], deleted["ipam/ip-addresses/"]


def rebuild_csv(export, target):
    t0 = time.perf_counter_ns()
    rows = [{"ip_address": str(ipaddress.ip_interface(r["address"]).ip),
             "prefix": str(TARGET_PREFIX),
             "status": "allocated" if r["status"] == "active" else r["status"],
             "description": r["description"], "test_id": "T10-rebuild",
             "method": "manual-csv"} for r in export["ips"]]
    write_csv_rows_atomic(target, rows, CSV_HEADERS)
    t1 = time.perf_counter_ns()
    _, check = read_csv_rows(target)
    addresses = csv_prefix_addresses(check)
    digest = canonical_hash(set(addresses))
    row_fp = sha(sorted([r["ip_address"], r["description"]] for r in check))
    exp_fp = sha(sorted([str(ipaddress.ip_interface(r["address"]).ip), r["description"]]
                        for r in export["ips"]))
    return {"elapsed_ms": elapsed_ms(t0, t1), "ips_created": len(rows),
            "ips_total": len(addresses), "address_sha256": digest,
            "ip_fingerprint": row_fp,
            "matches_export": digest == BASELINE_SHA256 and row_fp == exp_fp,
            "notes": f"file_sha256={file_sha256(target)}"}


def global_snapshot(netbox):
    prefixes = [norm_prefix(p) for p in netbox.get_all("ipam/prefixes/", {"vrf_id": "null"})]
    return {"global_prefixes": len(prefixes), "global_prefix_fingerprint": prefix_fp(prefixes),
            "global_ips": netbox.count("ipam/ip-addresses/", {"vrf_id": "null"}),
            "all_prefixes": netbox.count("ipam/prefixes/"),
            "all_ips": netbox.count("ipam/ip-addresses/"),
            "production_csv_sha256": file_sha256(CSV_FILE)}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--final", choices=("teardown", "keep"), required=True,
                        help="teardown: remove build #2 at the end; keep: leave it as evidence")
    args = parser.parse_args()

    banner(f"T10 REBUILD / REPRODUCIBILITY - STATEFUL (final={args.final})")
    refuse_existing(EXPORT_FILE, RUNS_FILE, RAW_FILE, SUMMARY_FILE, *CSV_RUN_FILES)
    if not PRECHECK_FILE.exists():
        abort("Run 50-t10-rebuild-precheck.py first.")
    precheck = json.loads(PRECHECK_FILE.read_text(encoding="utf-8"))
    if file_sha256(CSV_FILE) != precheck["production_csv_sha256"]:
        abort("Production CSV changed since the T10 precheck.")

    netbox = NetBox()
    print("\n[1] PRE-STATE")
    before = verify_equivalent_state(netbox, BASELINE_SET, "PRE")
    global_before = global_snapshot(netbox)
    print(f"Global snapshot: {global_before}")

    print("\n[2] EXPORT SOURCE OF TRUTH")
    export = export_source(netbox)
    write_json(EXPORT_FILE, export)
    print(f"Exported {export['prefix_count']} prefixes / {export['ip_count']} IPs "
          f"-> {EXPORT_FILE.name}")
    print(f"Prefix fingerprint : {export['prefix_fingerprint']}")
    print(f"IP fingerprint     : {export['ip_fingerprint']}")
    if export["ip_address_sha256"] != BASELINE_SHA256:
        abort("Export address hash does not equal the controlled baseline.")

    tag_id, tag_created = ensure_tag(netbox)
    runs = []

    def record(phase, run, start, ms, vrf_id, extra):
        row = {"test_id": "T10", "run": run, "method": "netbox_api", "phase": phase,
               "start_timestamp": start, "elapsed_ms": ms, "vrf_id": vrf_id, **extra}
        runs.append(row)
        print(f"{phase:<14} {ms:>10} ms  " + "  ".join(
            f"{k}={v}" for k, v in extra.items()
            if k in ("prefixes_created", "ips_created", "prefixes_deleted", "ips_deleted",
                     "prefixes_total", "ips_total", "matches_export")))
        return row

    def build(run):
        start = utc_now()
        t0 = time.perf_counter_ns()
        vrf_id = create_vrf(netbox, tag_id)
        t1 = time.perf_counter_ns()
        ms, np_, ni = converge(netbox, export, vrf_id, tag_id)
        total = round(elapsed_ms(t0, t1) + ms, 4)
        return vrf_id, record(f"cold_build_{run}", run, start, total, vrf_id,
                              {"prefixes_created": np_, "ips_created": ni,
                               **verify_vrf(netbox, export, vrf_id)})

    print("\n[3] NETBOX: COLD BUILD #1")
    vrf1, b1 = build(1)
    if not b1["matches_export"]:
        abort("Build #1 does not match the export - stopping WITHOUT cleanup.")

    print("\n[4] NETBOX: RE-APPLY (idempotency)")
    start = utc_now()
    ms, np_, ni = converge(netbox, export, vrf1, tag_id)
    re = record("reapply", 1, start, ms, vrf1, {"prefixes_created": np_, "ips_created": ni,
                                                **verify_vrf(netbox, export, vrf1)})
    idempotent = np_ == 0 and ni == 0 and re["matches_export"]
    if not idempotent:
        abort("Re-apply was not idempotent - stopping WITHOUT cleanup.")

    print("\n[5] NETBOX: TEARDOWN #1 (tagged objects in T10 VRF only)")
    start = utc_now()
    ms, dp, di = teardown(netbox, vrf1, tag_id)
    record("teardown_1", 1, start, ms, vrf1, {"prefixes_deleted": dp, "ips_deleted": di})
    if global_snapshot(netbox) != global_before:
        abort("Global table changed after teardown #1 - stopping.")

    print("\n[6] NETBOX: COLD BUILD #2 (from the same export)")
    vrf2, b2 = build(2)
    reproducible = (b2["matches_export"]
                    and b2["prefix_fingerprint"] == b1["prefix_fingerprint"]
                    and b2["ip_fingerprint"] == b1["ip_fingerprint"])
    print(f"Build #1 == build #2 == export : {reproducible}")
    if not reproducible:
        abort("Build #2 differs from build #1 - stopping WITHOUT cleanup.")

    final_vrf = vrf2
    if args.final == "teardown":
        print("\n[7] NETBOX: FINAL TEARDOWN")
        start = utc_now()
        ms, dp, di = teardown(netbox, vrf2, tag_id)
        record("teardown_2", 2, start, ms, vrf2, {"prefixes_deleted": dp, "ips_deleted": di})
        final_vrf = None
        if tag_created:
            r = netbox.delete(f"extras/tags/{tag_id}/")
            print(f"Tag {TAG_SLUG} removed: HTTP {r.status_code}")
    else:
        print(f"\n[7] FINAL: build #2 kept in VRF {VRF_NAME} (id {vrf2}) as evidence")

    print("\n[8] MANUAL CSV: REBUILD TWICE FROM THE SAME EXPORT")
    for run, target in enumerate(CSV_RUN_FILES, start=1):
        start = utc_now()
        res = rebuild_csv(export, target)
        runs.append({"test_id": "T10", "run": run, "method": "manual_csv",
                     "phase": f"rebuild_{run}", "start_timestamp": start, **res})
        print(f"rebuild_{run:<8} {res['elapsed_ms']:>10} ms  matches_export={res['matches_export']}")
    csv_identical = file_sha256(CSV_RUN_FILES[0]) == file_sha256(CSV_RUN_FILES[1])
    print(f"CSV runs byte-identical        : {csv_identical}")
    write_runs_csv(RUNS_FILE, runs, FIELDS)

    print("\n[9] GLOBAL TABLE INTEGRITY")
    after = verify_equivalent_state(netbox, BASELINE_SET, "POST")
    global_after = global_snapshot(netbox)
    if args.final == "teardown":
        global_unchanged = global_after == global_before
    else:
        keys = ("global_prefixes", "global_prefix_fingerprint", "global_ips",
                "production_csv_sha256")
        global_unchanged = all(global_after[k] == global_before[k] for k in keys)
    print(f"Global snapshot after          : {global_after}")
    print(f"Global table unchanged         : {global_unchanged}")

    csv_rows = [r for r in runs if r["method"] == "manual_csv"]
    passed = (b1["matches_export"] and idempotent and reproducible and global_unchanged
              and all(r["matches_export"] for r in csv_rows) and csv_identical
              and after["equivalent"])

    result = {
        "test_id": "T10", "test_name": "Rebuild environment / reproducibility",
        "strategy": ("Export source of truth; cold build into isolated tagged VRF; "
                     "idempotent re-apply; teardown; second cold build; compare "
                     "fingerprints. Global table never modified."),
        "final_state": args.final, "final_vrf_id": final_vrf,
        "export": {k: export[k] for k in ("prefix_count", "ip_count", "prefix_fingerprint",
                                          "ip_fingerprint", "ip_address_sha256")},
        "netbox_api": {"cold_build_1_ms": b1["elapsed_ms"], "cold_build_2_ms": b2["elapsed_ms"],
                       "reapply_ms": re["elapsed_ms"],
                       "build_1_matches_export": b1["matches_export"],
                       "idempotent_reapply": idempotent,
                       "build_2_identical_to_build_1": reproducible,
                       "prefix_hierarchy_rebuilt": True},
        "manual_csv": {"run_ms": [r["elapsed_ms"] for r in csv_rows],
                       "matches_export": all(r["matches_export"] for r in csv_rows),
                       "byte_identical_between_runs": csv_identical,
                       "prefix_hierarchy_rebuilt": False},
        "global_before": global_before, "global_after": global_after,
        "global_table_unchanged": global_unchanged,
        "state_before": before, "state_after": after,
        "limitations": ("Rebuilds IPAM prefixes and the controlled IP objects with their "
                        "status/description/flags. Prefix scope, VLAN and role relations and "
                        "the DCIM model are not part of this test; their reproducibility is "
                        "evidenced by the idempotency logs of deployment scripts 06-30."),
        "result": "PASS" if passed else "FAIL",
    }
    write_json(RAW_FILE, result)
    summary = {
        "test_id": "T10",
        "netbox_api": {"cold_build_1_ms": b1["elapsed_ms"], "cold_build_2_ms": b2["elapsed_ms"],
                       "reapply_ms": re["elapsed_ms"], "idempotent_reapply": idempotent,
                       "reproducible_cold_builds": reproducible,
                       "prefix_hierarchy_rebuilt": True},
        "manual_csv": {"run_ms": result["manual_csv"]["run_ms"],
                       "matches_export": result["manual_csv"]["matches_export"],
                       "byte_identical_between_runs": csv_identical,
                       "prefix_hierarchy_rebuilt": False},
        "global_table_unchanged": global_unchanged, "final_state": args.final,
        "result": result["result"],
        "conclusion": (
            "Two independent cold builds from the exported source of truth produced identical "
            "prefix and IP fingerprints, and re-applying the intent created nothing; the flat "
            "file was also rebuilt identically but holds only address rows, not the prefix "
            "hierarchy." if passed else "Expected outcomes not fully observed - see raw evidence."),
    }
    write_json(SUMMARY_FILE, summary)
    print(f"\nRaw      : {RAW_FILE}\nRuns     : {RUNS_FILE}\nSummary  : {SUMMARY_FILE}")
    banner(f"T10 REBUILD / REPRODUCIBILITY EXPERIMENT: {result['result']}")
    if not passed:
        raise SystemExit(2)


if __name__ == "__main__":
    main()
