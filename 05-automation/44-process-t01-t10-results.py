"""
44 - Freeze and process T01-T10 results (READ-ONLY with respect to NetBox,
the canonical CSV and all existing raw evidence).

Reads ONLY the files that the executed experiments actually produced:
    07-testing/raw/*            (run-level CSVs and result JSONs)
    07-testing/processed/t0*/t1* summaries
    08-evidence/logs/t0*/t1*    (indexed and hashed, not parsed for numbers)

Produces (new or regenerated derived files only):
    07-testing/processed/t01-t10-master-results.csv
    07-testing/processed/t01-t10-master-results.json
    07-testing/processed/t01-t10-statistical-summary.json
    07-testing/evidence-freeze-manifest.json   SHA256 of every evidence file
    07-testing/EVIDENCE-INDEX.md
    08-evidence/charts/*.png + *.pdf  (and chart source data in data/*.csv)

Statistical policy:
    - descriptive statistics for every timed method with n >= 2
    - paired inferential statistics only where the design is paired and
      n >= 10 per method (T01, T02, T06, T07, T08, T09): exact Wilcoxon
      signed-rank (normal approximation if |d| ties), paired bootstrap 95 %
      CI of the median difference, share of pairs in which CSV was faster,
      ratio of medians; Holm adjustment across the family of comparisons
    - T03 (5 batches): descriptive only
    - T04/T05 (one observation per method): single values, no statistics
    - T10 (one observation per phase by design): descriptive values only
PASS/FAIL and capability outcomes are reported as categorical results,
never converted into numeric scores.

Every statistic is recomputed from the raw runs and cross-checked against
the summary the experiment script wrote at run time.
"""

import csv
import hashlib
import json
import math
import random
import statistics
import sys
from datetime import datetime, timezone
from pathlib import Path

PROJECT = Path(__file__).resolve().parent.parent
RAW = PROJECT / "07-testing" / "raw"
PROC = PROJECT / "07-testing" / "processed"
LOGS = PROJECT / "08-evidence" / "logs"
CHARTS = PROJECT / "08-evidence" / "charts"
CHART_DATA = CHARTS / "data"
SCRIPTS = PROJECT / "05-automation"

MASTER_CSV = PROC / "t01-t10-master-results.csv"
MASTER_JSON = PROC / "t01-t10-master-results.json"
STATS_JSON = PROC / "t01-t10-statistical-summary.json"
MANIFEST = PROJECT / "07-testing" / "evidence-freeze-manifest.json"
INDEX_MD = PROJECT / "07-testing" / "EVIDENCE-INDEX.md"

SEED = 20261203
BOOT_REPS = 10_000
MIN_N_INFERENTIAL = 10

MASTER_FIELDS = [
    "test_id", "test_name", "method", "scenario", "n", "success", "success_count",
    "records_processed", "expected_result", "observed_result", "elapsed_ms",
    "mean_ms", "median_ms", "min_ms", "max_ms", "stdev_ms", "conflict_prevention",
    "detection_stage", "state_equivalence", "traceability", "reproducibility",
    "evidence_source", "academic_interpretation",
]

FILES_READ = []
INCONSISTENCIES = []
CONSISTENCY_CHECKS = []


# ---------------------------------------------------------------- I/O
def rel(path):
    return Path(path).relative_to(PROJECT).as_posix()


def need(path):
    path = Path(path)
    if not path.exists():
        print(f"ERROR: required evidence missing: {rel(path)}")
        sys.exit(1)
    FILES_READ.append(rel(path))
    return path


def load_json(path):
    return json.loads(need(path).read_text(encoding="utf-8"))


def load_csv(path):
    with need(path).open(encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def truthy(value):
    return str(value).strip().lower() == "true"


def gap_ms(end_iso, start_iso):
    """Wall-clock gap between two recorded ISO timestamps, in ms (descriptive only)."""
    return round((datetime.fromisoformat(start_iso) - datetime.fromisoformat(end_iso))
                 .total_seconds() * 1000, 3)


# ---------------------------------------------------------------- statistics
def describe(values):
    values = [float(v) for v in values]
    if not values:
        return {}
    return {"n": len(values), "mean_ms": statistics.mean(values),
            "median_ms": statistics.median(values), "min_ms": min(values),
            "max_ms": max(values),
            "stdev_ms": statistics.stdev(values) if len(values) > 1 else None}


def wilcoxon_signed_rank(diffs):
    """Two-sided Wilcoxon signed-rank test for paired differences."""
    d = [x for x in diffs if x != 0]
    n = len(d)
    if n == 0:
        return {"n": 0, "W_plus": 0.0, "p_value": 1.0, "method": "all differences zero"}
    order = sorted(range(n), key=lambda i: abs(d[i]))
    ranks = [0.0] * n
    i, ties = 0, False
    while i < n:
        j = i
        while j + 1 < n and abs(d[order[j + 1]]) == abs(d[order[i]]):
            j += 1
        if j > i:
            ties = True
        for k in range(i, j + 1):
            ranks[order[k]] = (i + j + 2) / 2
        i = j + 1
    w_plus = sum(r for r, x in zip(ranks, d) if x > 0)
    if not ties:
        total = n * (n + 1) // 2
        counts = [0] * (total + 1)
        counts[0] = 1
        for r in range(1, n + 1):
            for s in range(total, r - 1, -1):
                counts[s] += counts[s - r]
        denom = 2 ** n
        w = int(round(w_plus))
        lower = sum(counts[: w + 1]) / denom
        upper = sum(counts[w:]) / denom
        p = min(1.0, 2 * min(lower, upper))
        method = "exact"
    else:
        mean = n * (n + 1) / 4
        sd = math.sqrt(n * (n + 1) * (2 * n + 1) / 24)
        z = (w_plus - mean) / sd
        p = math.erfc(abs(z) / math.sqrt(2))
        method = "normal approximation (tied |d|)"
    return {"n": n, "W_plus": w_plus, "p_value": p, "method": method}


def sign_test(diffs):
    """Exact two-sided sign test (robust check: no symmetry assumption)."""
    d = [x for x in diffs if x != 0]
    n, k = len(d), sum(1 for x in d if x > 0)
    tail = sum(math.comb(n, i) for i in range(0, min(k, n - k) + 1)) / 2 ** n
    return {"role": "robustness/sensitivity check only - not Holm-adjusted, not a substitute "
                    "for the primary Wilcoxon test",
            "n": n, "positive_differences": k, "p_value": min(1.0, 2 * tail)}


def bootstrap_median_ci(diffs, reps=BOOT_REPS, seed=SEED):
    rng = random.Random(seed)
    meds = sorted(statistics.median(rng.choices(diffs, k=len(diffs))) for _ in range(reps))
    return [meds[int(0.025 * reps)], meds[int(0.975 * reps) - 1]]


def paired_comparison(label, csv_values, nb_values, nb_label, pairing_key):
    """csv_values / nb_values are dicts keyed by pairing key."""
    keys = sorted(set(csv_values) & set(nb_values), key=lambda k: (str(type(k)), k))
    if len(keys) != len(csv_values) or len(keys) != len(nb_values):
        INCONSISTENCIES.append(f"{label}: unpaired observations present")
    diffs = [nb_values[k] - csv_values[k] for k in keys]
    a = [csv_values[k] for k in keys]
    b = [nb_values[k] for k in keys]
    out = {"comparison": label, "netbox_method": nb_label, "pairs": len(keys),
           "design": "paired", "pairing_key": pairing_key,
           "difference_definition": "NetBox elapsed_ms - CSV elapsed_ms, per pair",
           "csv": describe(a), "netbox": describe(b),
           "median_of_paired_differences_ms": statistics.median(diffs),
           "bootstrap_95ci_median_difference_ms": bootstrap_median_ci(diffs),
           "ratio_of_medians_netbox_over_csv":
               statistics.median(b) / statistics.median(a),
           "share_of_pairs_csv_faster": sum(1 for d in diffs if d > 0) / len(diffs),
           "wilcoxon_signed_rank": wilcoxon_signed_rank(diffs),
           "sign_test": sign_test(diffs)}
    return out


def holm(comparisons):
    ordered = sorted(range(len(comparisons)),
                     key=lambda i: comparisons[i]["wilcoxon_signed_rank"]["p_value"])
    m, running = len(comparisons), 0.0
    for rank, i in enumerate(ordered):
        p = comparisons[i]["wilcoxon_signed_rank"]["p_value"]
        running = max(running, min(1.0, (m - rank) * p))
        comparisons[i]["wilcoxon_signed_rank"]["p_holm"] = running


def cross_check(label, recomputed, stored, tol=1e-6):
    for key in ("n", "mean_ms", "median_ms", "min_ms", "max_ms", "stdev_ms"):
        if key not in stored or stored[key] is None:
            continue
        ok = abs(float(recomputed[key]) - float(stored[key])) <= tol * max(1, abs(float(stored[key])))
        CONSISTENCY_CHECKS.append({"check": f"{label} {key}", "recomputed": recomputed[key],
                                   "stored": stored[key], "match": ok})
        if not ok:
            INCONSISTENCIES.append(f"{label} {key}: recomputed {recomputed[key]} != stored {stored[key]}")


def stat_fields(desc):
    return {k: desc.get(k) for k in ("mean_ms", "median_ms", "min_ms", "max_ms", "stdev_ms")}


# ---------------------------------------------------------------- per-test builders
MASTER = []
COMPARISONS = []
DESCRIPTIVE_ONLY = {}
CHART_SERIES = {}


def row(**kw):
    base = {k: "" for k in MASTER_FIELDS}
    base.update({k: ("" if v is None else v) for k, v in kw.items()})
    MASTER.append(base)


def t01():
    runs = load_csv(RAW / "t01-next-available-ip-runs.csv")
    summ = load_json(PROC / "t01-next-available-ip-summary.json")
    src = "07-testing/raw/t01-next-available-ip-runs.csv; 07-testing/processed/t01-next-available-ip-summary.json"
    by = {}
    for r in runs:
        by.setdefault(r["method"], []).append(r)
    series = {}
    for method, stored_key in (("manual_csv_baseline", "csv_baseline"), ("netbox_api", "netbox_api")):
        rs = by[method]
        vals = [float(r["elapsed_ms"]) for r in rs]
        d = describe(vals)
        cross_check(f"T01 {method}", d, summ[stored_key])
        correct = sum(1 for r in rs if r["answer"] == r["expected_answer"] and truthy(r["success"]))
        series[method] = {int(r["run_number"]): float(r["elapsed_ms"]) for r in rs}
        row(test_id="T01", test_name="Find next available IP", method=method,
            scenario="50-record fixture, window 10.20.30.100-199, 3 warm-up", n=d["n"],
            success="PASS" if correct == d["n"] else "FAIL", success_count=f"{correct}/{d['n']}",
            records_processed=rs[0]["records_processed"], expected_result=summ["expected_answer"],
            observed_result=f"{correct}/{d['n']} runs returned {summ['expected_answer']}",
            **stat_fields(d), state_equivalence="fixture CSV == NetBox (SHA256 211f972d...)",
            evidence_source=src,
            academic_interpretation=("Local flat-file lookup has far lower raw latency; the API "
                                     "path pays HTTP/DB overhead for the same correct answer."))
    COMPARISONS.append(paired_comparison("T01 next-available lookup",
                                         series["manual_csv_baseline"], series["netbox_api"], "netbox_api", "run_number"))
    CHART_SERIES["T01\nlookup"] = (list(series["manual_csv_baseline"].values()),
                                   list(series["netbox_api"].values()))


def t02():
    runs = load_csv(RAW / "t02-single-ip-allocation-runs.csv")
    summ = load_json(PROC / "t02-single-ip-allocation-summary.json")
    src = "07-testing/raw/t02-single-ip-allocation-runs.csv; 07-testing/processed/t02-single-ip-allocation-summary.json"
    by, series = {}, {}
    for r in runs:
        by.setdefault(r["method"], []).append(r)
    for method, stored_key in (("manual_csv_baseline", "csv_baseline"), ("netbox_api", "netbox_api")):
        rs = by[method]
        d = describe([float(r["elapsed_ms"]) for r in rs])
        cross_check(f"T02 {method}", d, summ[stored_key])
        ok = sum(1 for r in rs if truthy(r["success"]) and r["address"] == r["expected_address"])
        series[method] = {int(r["run_number"]): float(r["elapsed_ms"]) for r in rs}
        row(test_id="T02", test_name="Allocate one IP", method=method,
            scenario="20 paired single allocations 10.20.30.150-169, order alternated", n=d["n"],
            success="PASS" if ok == d["n"] else "FAIL", success_count=f"{ok}/{d['n']}",
            records_processed="1 per run", expected_result="address allocated == expected address",
            observed_result=f"{ok}/{d['n']} allocations correct",
            **stat_fields(d),
            state_equivalence=f"final_state_equal={summ['final_state_equal']} (70 allocations)",
            evidence_source=src,
            academic_interpretation=("CSV append is faster in raw latency; NetBox POST adds "
                                     "API/database overhead but writes to an authoritative, "
                                     "validated and logged store."))
    COMPARISONS.append(paired_comparison("T02 single allocation",
                                         series["manual_csv_baseline"], series["netbox_api"], "netbox_api", "run_number"))
    CHART_SERIES["T02\nallocate 1"] = (list(series["manual_csv_baseline"].values()),
                                       list(series["netbox_api"].values()))


def t03():
    runs = load_csv(RAW / "t03-bulk-allocation-runs.csv")
    summ = load_json(PROC / "t03-bulk-allocation-summary.json")
    src = "07-testing/raw/t03-bulk-allocation-runs.csv; 07-testing/processed/t03-bulk-allocation-summary.json"
    out = {}
    for method, stored_key in (("manual_csv_bulk", "csv_bulk"), ("netbox_bulk_api", "netbox_bulk_api")):
        rs = [r for r in runs if r["method"] == method]
        vals = [float(r["elapsed_ms"]) for r in rs]
        d = describe(vals)
        s = summ[stored_key]
        cross_check(f"T03 {method}", d, {"n": s["n_batches"], "mean_ms": s["mean_batch_ms"],
                                          "median_ms": s["median_batch_ms"], "min_ms": s["min_batch_ms"],
                                          "max_ms": s["max_batch_ms"], "stdev_ms": s["stdev_batch_ms"]})
        ok = sum(1 for r in rs if truthy(r["success"]))
        recs = sum(int(r["records_processed"]) for r in rs)
        out[method] = vals
        row(test_id="T03", test_name="Bulk allocation (50 IPs in 10-IP batches)", method=method,
            scenario="5 paired batches of 10, 10.20.30.170-219, order alternated", n=d["n"],
            success="PASS" if ok == d["n"] else "FAIL", success_count=f"{ok}/{d['n']} batches",
            records_processed=recs, expected_result="50 addresses allocated, states equal",
            observed_result=f"{recs} addresses allocated; per-record mean {statistics.mean(vals) / 10:.4f} ms",
            **stat_fields(d),
            state_equivalence=f"final_state_equal={summ['final_state_equal']} (120 allocations)",
            evidence_source=src,
            academic_interpretation=("Times are per 10-record batch. n=5 batches: descriptive only. "
                                     "Bulk API amortises per-request overhead but remains slower "
                                     "than a local append."))
    DESCRIPTIVE_ONLY["T03"] = {"reason": "5 batches per method - descriptive statistics only",
                               "manual_csv_bulk": describe(out["manual_csv_bulk"]),
                               "netbox_bulk_api": describe(out["netbox_bulk_api"])}
    CHART_SERIES["T03\nbatch of 10"] = (out["manual_csv_bulk"], out["netbox_bulk_api"])


def t04():
    res = load_json(RAW / "t04-duplicate-detection-result.json")
    load_json(PROC / "t04-duplicate-detection-summary.json")
    src = "07-testing/raw/t04-duplicate-detection-result.json; 07-testing/processed/t04-duplicate-detection-summary.json; 08-evidence/logs/t04-global-unique-setting.txt"
    m, nb = res["manual_csv"], res["netbox"]
    if m["detection_start_timestamp"] == m["detection_end_timestamp"]:
        INCONSISTENCIES.append("T04 manual detection start/end wall-clock timestamps are identical "
                               "while detection_elapsed_ms=0.2934 (perf_counter resolution vs "
                               "wall-clock resolution; elapsed value is the authoritative one)")
    gap = gap_ms(m["write_end_timestamp"], m["detection_start_timestamp"])
    seg_sum = round(m["write_elapsed_ms"] + m["detection_elapsed_ms"], 4)
    row(test_id="T04", test_name="Duplicate IP attempt", method="manual_csv",
        scenario=(f"append duplicate {res['duplicate_candidate']} to isolated CSV copy; "
                  "elapsed_ms = SUM OF TWO TIMED SEGMENTS (write + in-memory duplicate scan), "
                  "not end-to-end"), n=1,
        success="PASS (expected behaviour observed)", success_count="1/1",
        records_processed=res["baseline_count"] + 1,
        expected_result="flat file accepts duplicate; found only by post-write check",
        observed_result=(f"write accepted; duplicate count {m['duplicate_count_after_write']}; "
                         f"detected post-write. write {m['write_elapsed_ms']} ms + detection "
                         f"{m['detection_elapsed_ms']} ms = {seg_sum} ms; untimed file re-read "
                         f"between segments ~{gap} ms (wall clock) excluded"),
        elapsed_ms=seg_sum,
        conflict_prevention="No", detection_stage=m["detection_stage"],
        state_equivalence="production CSV unchanged (isolated copy)",
        evidence_source=src,
        academic_interpretation=("Single observation. The flat file has no intrinsic uniqueness "
                                 "control; the value is a segment sum, not an end-to-end time."))
    for comp, value, what in (("write", m["write_elapsed_ms"], "open + append row + flush"),
                              ("post-write detection", m["detection_elapsed_ms"],
                               "in-memory duplicate scan of already-parsed rows")):
        row(test_id="T04", test_name="Duplicate IP attempt", method="manual_csv",
            scenario=f"component: {comp} ({what})", n=1, elapsed_ms=value,
            evidence_source="07-testing/raw/t04-duplicate-detection-result.json (manual_csv)",
            academic_interpretation="Raw component timing as recorded at run time.")
    row(test_id="T04", test_name="Duplicate IP attempt", method="netbox_api",
        scenario=("POST duplicate with ENFORCE_GLOBAL_UNIQUE=True; elapsed_ms = single POST "
                  "round trip (session already used for earlier GETs)"), n=1,
        success="PASS (expected behaviour observed)", success_count="1/1",
        records_processed=1, expected_result="duplicate rejected before commit",
        observed_result=f"HTTP {nb['http_status']}: {nb['error_response']['address'][0]}",
        elapsed_ms=nb["elapsed_ms"], conflict_prevention="Yes", detection_stage=nb["detection_stage"],
        state_equivalence=f"NetBox count {nb['allocation_count_before']} -> {nb['allocation_count_after']}",
        evidence_source=src,
        academic_interpretation="Single observation. Conflict prevented by the platform itself at write time.")
    DESCRIPTIVE_ONLY["T04"] = {"reason": "one observation per method - no statistics",
                               "manual_csv_ms": {"write": m["write_elapsed_ms"], "detection": m["detection_elapsed_ms"]},
                               "netbox_ms": nb["elapsed_ms"]}


def t05():
    res = load_json(RAW / "t05-invalid-subnet-result.json")
    load_json(PROC / "t05-invalid-subnet-summary.json")
    src = "07-testing/raw/t05-invalid-subnet-result.json; 07-testing/processed/t05-invalid-subnet-summary.json; 08-evidence/logs/t05-post-run-verification.txt"
    m, c = res["manual_csv"], res["centralised_workflow"]
    gap = gap_ms(m["write_end_timestamp"], m["detection_start_timestamp"])
    seg_sum = round(m["write_elapsed_ms"] + m["detection_elapsed_ms"], 4)
    row(test_id="T05", test_name="Invalid subnet allocation", method="manual_csv",
        scenario=(f"append {res['invalid_candidate']} declared in {res['authoritative_prefix']} to "
                  "isolated copy; elapsed_ms = SUM OF TWO TIMED SEGMENTS (write + membership "
                  "validation), not end-to-end"),
        n=1, success="PASS (expected behaviour observed)", success_count="1/1",
        records_processed=res["baseline_count"] + 1,
        expected_result="row accepted; mismatch found only by post-write validation",
        observed_result=(f"write accepted; {len(m['mismatches_found'])} mismatch detected post-write. "
                         f"write {m['write_elapsed_ms']} ms + validation {m['detection_elapsed_ms']} ms "
                         f"= {seg_sum} ms; untimed file re-read between segments ~{gap} ms "
                         "(wall clock) excluded"),
        elapsed_ms=seg_sum,
        conflict_prevention="No", detection_stage=m["detection_stage"],
        state_equivalence="production CSV unchanged (isolated copy)", evidence_source=src,
        academic_interpretation="Single observation; the value is a segment sum, not an end-to-end time.")
    for comp, value, what in (("write", m["write_elapsed_ms"], "open + append row"),
                              ("post-write validation", m["detection_elapsed_ms"],
                               "address-in-declared-prefix check over all parsed rows")):
        row(test_id="T05", test_name="Invalid subnet allocation", method="manual_csv",
            scenario=f"component: {comp} ({what})", n=1, elapsed_ms=value,
            evidence_source="07-testing/raw/t05-invalid-subnet-result.json (manual_csv)",
            academic_interpretation="Raw component timing as recorded at run time.")
    row(test_id="T05", test_name="Invalid subnet allocation", method="netbox_workflow",
        scenario=("retrieve authoritative Prefix 14, membership check, block before POST; "
                  f"elapsed_ms = prefix GET ({c['prefix_lookup_elapsed_ms']} ms) + local "
                  "membership check (session already used for earlier GETs)"), n=1,
        success="PASS (expected behaviour observed)", success_count="1/1", records_processed=1,
        expected_result="candidate blocked before any API write",
        observed_result=f"member={c['candidate_is_member']}; POST attempted={c['netbox_post_attempted']}",
        elapsed_ms=c["lookup_and_validation_elapsed_ms"], conflict_prevention="Yes (workflow)",
        detection_stage=c["detection_stage"],
        state_equivalence=f"NetBox unchanged={res['integrity']['netbox_unchanged']}",
        evidence_source=src,
        academic_interpretation=("Single observation. Prevention is enforced by the automation "
                                 "workflow using NetBox as the authoritative source, not by NetBox "
                                 "rejecting out-of-prefix IP objects."))
    DESCRIPTIVE_ONLY["T05"] = {"reason": "one observation per method - no statistics",
                               "manual_csv_ms": {"write": m["write_elapsed_ms"], "detection": m["detection_elapsed_ms"]},
                               "netbox_workflow_ms": c["lookup_and_validation_elapsed_ms"]}


def t06():
    runs = load_csv(RAW / "t06-owner-lookup-runs.csv")
    res = load_json(RAW / "t06-owner-lookup-result.json")
    load_json(PROC / "t06-owner-lookup-summary.json")
    src = "07-testing/raw/t06-owner-lookup-runs.csv; 07-testing/raw/t06-owner-lookup-result.json"
    probe = res["part_b_brownfield_probe"]
    ctx = probe["netbox_context"]
    series = {}
    for method in ("manual_csv", "netbox_api"):
        rs = [r for r in runs if r["method"] == method]
        d = describe([float(r["elapsed_ms"]) for r in rs])
        cross_check(f"T06 {method}", d, res["part_a_controlled"][method]["timing"])
        ok = sum(truthy(r["correct"]) for r in rs)
        series[method] = {r["target"]: float(r["elapsed_ms"]) for r in rs}
        row(test_id="T06", test_name="Identify owner / asset of an IP", method=method,
            scenario="25 seeded lookups (20 allocated, 5 free), 3 warm-up", n=d["n"],
            success="PASS" if ok == d["n"] else "FAIL", success_count=f"{ok}/{d['n']}",
            records_processed="1 lookup per run", expected_result="found / not-found as seeded",
            observed_result=f"{ok}/{d['n']} correct", **stat_fields(d),
            traceability=("brownfield 10.10.30.10 resolved to "
                          f"{ctx.get('interface')} / {ctx.get('device')} / {ctx.get('rack')} / "
                          f"{ctx.get('location')}; operational_owner empty"
                          if method == "netbox_api" else "brownfield address not present in CSV"),
            evidence_source=src,
            academic_interpretation=("Both correct on the controlled set; CSV faster. Only NetBox "
                                     "links an address to interface, device, rack and site."))
    COMPARISONS.append(paired_comparison("T06 owner lookup", series["manual_csv"],
                                         series["netbox_api"], "netbox_api", "target"))
    CHART_SERIES["T06\nowner"] = (list(series["manual_csv"].values()),
                                         list(series["netbox_api"].values()))


def t07():
    runs = load_csv(RAW / "t07-utilisation-runs.csv")
    res = load_json(RAW / "t07-utilisation-result.json")
    load_json(PROC / "t07-utilisation-summary.json")
    src = "07-testing/raw/t07-utilisation-runs.csv; 07-testing/raw/t07-utilisation-result.json"
    series = {}
    labels = {"manual_csv": "unique in-prefix addresses / 254",
              "netbox_api": "GET prefix + child-IP count (2 requests)",
              "netbox_api_available": "GET available-ips?limit=0 (1 request)"}
    for method in ("manual_csv", "netbox_api", "netbox_api_available"):
        rs = [r for r in runs if r["method"] == method]
        d = describe([float(r["elapsed_ms"]) for r in rs])
        cross_check(f"T07 {method}", d, res["part_a_controlled"][method]["timing"])
        ok = sum(truthy(r["correct"]) for r in rs)
        series[method] = {int(r["run"]): float(r["elapsed_ms"]) for r in rs}
        row(test_id="T07", test_name="Determine subnet utilisation", method=method,
            scenario=labels[method] + "; 20 runs, 6 order permutations", n=d["n"],
            success="PASS" if ok == d["n"] else "FAIL", success_count=f"{ok}/{d['n']}",
            records_processed=120, expected_result=f"{res['expected_utilisation_pct']} % (120/254)",
            observed_result=f"{ok}/{d['n']} returned {res['expected_utilisation_pct']} %",
            **stat_fields(d), evidence_source=src,
            academic_interpretation=("All methods correct on clean data; latency depends strongly on "
                                     "which NetBox endpoint is used."))
    for name, info in res["part_b_data_quality_sensitivity"].items():
        for formula in ("countif_declared_prefix", "rows_with_address_in_prefix", "unique_addresses_in_prefix"):
            f = info[formula]
            row(test_id="T07", test_name="Determine subnet utilisation", method="manual_csv",
                scenario=f"data-quality sensitivity: {name} file, formula {formula}", n=1,
                success="correct" if f["correct"] else "incorrect",
                records_processed=info["rows"], expected_result=f"{res['expected_utilisation_pct']} %",
                observed_result=f"{f['allocated']}/254 = {f['utilisation_pct']} %",
                evidence_source="07-testing/raw/t07-utilisation-result.json (part_b)",
                academic_interpretation="Untimed. Flat-file accuracy depends on formula and data hygiene.")
    pc, pd = res["part_c_api_pagination_pitfall"], res["part_d_netbox_native"]
    row(test_id="T07", test_name="Determine subnet utilisation", method="netbox_api",
        scenario="API pitfall: available-ips without limit=0", n=1,
        success="correct" if pc.get("naive_correct") else "incorrect", records_processed=pc.get("returned_available"),
        expected_result=f"{res['expected_utilisation_pct']} %",
        observed_result=f"{pc.get('naive_allocated')}/254 = {pc.get('naive_utilisation_pct')} % (page truncated to 50)",
        evidence_source="07-testing/raw/t07-utilisation-result.json (part_c)",
        academic_interpretation="Untimed. Client-side pagination error, not a NetBox calculation error.")
    row(test_id="T07", test_name="Determine subnet utilisation", method="netbox_native_orm",
        scenario="Prefix.get_utilization() via nbshell", n=1,
        success="correct" if pd.get("matches_ground_truth") else "incorrect",
        expected_result=f"{res['expected_utilisation_pct']} %",
        observed_result=f"{pd.get('native_utilisation_pct')} %",
        evidence_source="07-testing/raw/t07-utilisation-result.json (part_d)",
        academic_interpretation="Untimed. NetBox's own utilisation definition matches the ground truth.")
    COMPARISONS.append(paired_comparison("T07 utilisation (child-IP count)", series["manual_csv"],
                                         series["netbox_api"], "netbox_api", "run"))
    COMPARISONS.append(paired_comparison("T07 utilisation (available-ips)", series["manual_csv"],
                                         series["netbox_api_available"], "netbox_api_available", "run"))
    CHART_SERIES["T07 util.\ncount"] = (list(series["manual_csv"].values()),
                                        list(series["netbox_api"].values()))
    CHART_SERIES["T07 util.\navail-ips"] = (list(series["manual_csv"].values()),
                                              list(series["netbox_api_available"].values()))
    return res


def t08():
    runs = load_csv(RAW / "t08-release-runs.csv")
    res = load_json(RAW / "t08-release-result.json")
    load_json(PROC / "t08-release-summary.json")
    src = "07-testing/raw/t08-release-runs.csv; 07-testing/raw/t08-release-result.json"
    series = {}
    for method in ("manual_csv", "netbox_api"):
        rs = [r for r in runs if r["method"] == method]
        d = describe([float(r["elapsed_ms"]) for r in rs])
        cross_check(f"T08 {method}", d, res[method]["timing"])
        ok = sum(truthy(r["success"]) for r in rs)
        eq = all(truthy(r["state_equal_after_pair"]) for r in rs)
        series[method] = {r["address"]: float(r["elapsed_ms"]) for r in rs}
        tr = res["traceability"]
        row(test_id="T08", test_name="Release an IP", method=method,
            scenario="10 paired releases 10.20.30.160-169" + (" (GET + DELETE)" if method == "netbox_api" else " (read + atomic rewrite)"),
            n=d["n"], success="PASS" if ok == d["n"] and eq else "FAIL", success_count=f"{ok}/{d['n']}",
            records_processed="1 per run", expected_result="110 addresses remain, states equal",
            observed_result=f"{ok}/{d['n']} released; final {res['final_allocations']}",
            **stat_fields(d), state_equivalence=f"equal after every pair = {eq}",
            traceability=(f"{tr['netbox_delete_records_with_snapshot']}/10 delete records with pre-change snapshot"
                          if method == "netbox_api" else "no history retained (rows removed; backup only)"),
            evidence_source=src,
            academic_interpretation=("CSV faster; NetBox exposes released space immediately "
                                     "(available-ips, 43.3071 %) and keeps an auditable change log."))
    nb_del = describe([float(r["write_ms"]) for r in runs if r["method"] == "netbox_api"])
    row(test_id="T08", test_name="Release an IP", method="netbox_api",
        scenario="component: DELETE request only", n=nb_del["n"], **stat_fields(nb_del),
        evidence_source="07-testing/raw/t08-release-runs.csv (write_ms)",
        academic_interpretation="Component timing of the API release path.")
    COMPARISONS.append(paired_comparison("T08 release", series["manual_csv"], series["netbox_api"], "netbox_api", "address"))
    CHART_SERIES["T08\nrelease"] = (list(series["manual_csv"].values()), list(series["netbox_api"].values()))


def t09():
    runs = load_csv(RAW / "t09-reallocation-runs.csv")
    res = load_json(RAW / "t09-reallocation-result.json")
    load_json(PROC / "t09-reallocation-summary.json")
    src = "07-testing/raw/t09-reallocation-runs.csv; 07-testing/raw/t09-reallocation-result.json"
    series = {}
    for method in ("manual_csv", "netbox_api"):
        rs = [r for r in runs if r["method"] == method]
        d = describe([float(r["elapsed_ms"]) for r in rs])
        cross_check(f"T09 {method}", d, res[method]["total"])
        ok = sum(truthy(r["lifecycle_correct"]) for r in rs)
        series[method] = {r["expected_address"]: float(r["elapsed_ms"]) for r in rs}
        row(test_id="T09", test_name="Reallocate released IP", method=method,
            scenario="10 paired discover+allocate in window 10.20.30.100-254", n=d["n"],
            success="PASS" if ok == d["n"] else "FAIL", success_count=f"{ok}/{d['n']}",
            records_processed="1 per run", expected_result="re-use .160-.169 in order; closure hash c01f9570...",
            observed_result=(f"{ok}/{d['n']} lifecycle-correct; closure hash match = "
                             f"{res['lifecycle_closure_hash_matches_baseline']}"),
            **stat_fields(d), state_equivalence=f"equal after every pair = {res['all_pairs_equal']}",
            traceability=("create -> delete -> create history for 10/10 addresses"
                          if method == "netbox_api" and res["netbox_full_history_all_addresses"]
                          else "current rows only"),
            reproducibility=f"CSV file byte-identical to pre-T08 = {res['csv_file_byte_identical_to_pre_t08']}"
                            if method == "manual_csv" else "",
            evidence_source=src,
            academic_interpretation=("Both methods re-used released space correctly; NetBox time is "
                                     "dominated by reading the prefix population (discovery)."))
    for comp in ("discover", "allocate"):
        d = describe([float(r[f"{comp}_ms"]) for r in runs if r["method"] == "netbox_api"])
        row(test_id="T09", test_name="Reallocate released IP", method="netbox_api",
            scenario=f"component: {comp}", n=d["n"], **stat_fields(d),
            evidence_source=f"07-testing/raw/t09-reallocation-runs.csv ({comp}_ms)",
            academic_interpretation="Component timing of the API path.")
    COMPARISONS.append(paired_comparison("T09 re-allocation", series["manual_csv"], series["netbox_api"], "netbox_api", "expected_address"))
    CHART_SERIES["T09\nre-allocate"] = (list(series["manual_csv"].values()), list(series["netbox_api"].values()))


def t10():
    runs = load_csv(RAW / "t10-rebuild-runs.csv")
    res = load_json(RAW / "t10-rebuild-result.json")
    load_json(PROC / "t10-rebuild-summary.json")
    export = load_json(RAW / "t10-source-of-truth-export.json")
    src = "07-testing/raw/t10-rebuild-runs.csv; 07-testing/raw/t10-rebuild-result.json; 08-evidence/logs/t10-post-run-verification.txt"
    phases = []
    for r in runs:
        created = f"{r['prefixes_created'] or 0} prefixes / {r['ips_created'] or 0} IPs created" \
            if r["method"] == "netbox_api" and r["phase"] != "" and "teardown" not in r["phase"] else ""
        deleted = f"{r['prefixes_deleted']} prefixes / {r['ips_deleted']} IPs deleted" if "teardown" in r["phase"] else ""
        phases.append({"method": r["method"], "phase": r["phase"], "elapsed_ms": float(r["elapsed_ms"])})
        row(test_id="T10", test_name="Rebuild environment / reproducibility", method=r["method"],
            scenario=r["phase"], n=1, success="matches export" if truthy(r.get("matches_export")) else
            ("n/a" if "teardown" in r["phase"] else "does not match"),
            records_processed=(r["ips_total"] or r["ips_created"] or r["ips_deleted"]),
            expected_result=("fingerprint == export; re-apply creates 0" if r["method"] == "netbox_api"
                             else "address set and rows == export"),
            observed_result=created or deleted or f"matches_export={r['matches_export']}",
            elapsed_ms=float(r["elapsed_ms"]),
            reproducibility=("build #1 == build #2 == export" if r["phase"].startswith("cold_build")
                             and res["netbox_api"]["build_2_identical_to_build_1"] else
                             ("idempotent (0 created)" if r["phase"] == "reapply" and res["netbox_api"]["idempotent_reapply"] else
                              ("byte-identical between runs" if r["method"] == "manual_csv"
                               and res["manual_csv"]["byte_identical_between_runs"] else ""))),
            state_equivalence=f"global table unchanged = {res['global_table_unchanged']}",
            evidence_source=src,
            academic_interpretation=("One observation per phase by design: descriptive value only. "
                                     + ("NetBox rebuild includes the 18-prefix hierarchy."
                                        if r["method"] == "netbox_api" else
                                        "Flat file holds 120 address rows, no prefix hierarchy.")))
    DESCRIPTIVE_ONLY["T10"] = {"reason": "one observation per phase by design - descriptive values only",
                               "phases": phases, "export": {k: export[k] for k in ("prefix_count", "ip_count",
                                                                                     "prefix_fingerprint", "ip_fingerprint")}}
    return phases


# ---------------------------------------------------------------- charts
def charts(t07_result, t10_phases):
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError:
        print("matplotlib not installed - charts skipped")
        return []
    CHARTS.mkdir(parents=True, exist_ok=True)
    CHART_DATA.mkdir(parents=True, exist_ok=True)
    plt.rcParams.update({"font.family": "serif", "font.size": 8, "axes.spines.top": False,
                         "axes.spines.right": False, "savefig.dpi": 300})
    produced = []
    C_CSV, C_NB = "#4C72B0", "#C44E52"

    def save(fig, name):
        for ext in ("png", "pdf"):
            path = CHARTS / f"{name}.{ext}"
            fig.savefig(path, bbox_inches="tight", metadata={"CreationDate": None} if ext == "pdf" else None)
            produced.append(rel(path))
        plt.close(fig)

    # Fig 1 - latency per operation (log scale), every observation shown.
    labels = list(CHART_SERIES)
    with (CHART_DATA / "fig1-latency.csv").open("w", newline="", encoding="utf-8") as h:
        w = csv.writer(h)
        w.writerow(["operation", "method", "elapsed_ms"])
        for lab in labels:
            for meth, vals in zip(("csv", "netbox"), CHART_SERIES[lab]):
                for v in vals:
                    w.writerow([lab.replace("\n", " "), meth, v])
    produced.append(rel(CHART_DATA / "fig1-latency.csv"))
    fig, ax = plt.subplots(figsize=(7.16, 3.2))
    rng = random.Random(SEED)
    for i, lab in enumerate(labels):
        for off, vals, col in ((-0.18, CHART_SERIES[lab][0], C_CSV), (0.18, CHART_SERIES[lab][1], C_NB)):
            bp = ax.boxplot(vals, positions=[i + off], widths=0.3, showfliers=False, patch_artist=True)
            for patch in bp["boxes"]:
                patch.set(facecolor=col, alpha=0.25, edgecolor=col)
            for part in ("whiskers", "caps", "medians"):
                for line in bp[part]:
                    line.set(color=col)
            ax.scatter([i + off + rng.uniform(-0.07, 0.07) for _ in vals], vals, s=5, color=col, zorder=3)
    ax.set_yscale("log")
    ax.set_xticks(range(len(labels)))
    ax.set_xticklabels([f"{l}\n(n={len(CHART_SERIES[l][0])})" for l in labels])
    ax.set_ylabel("Elapsed time per operation (ms, log scale)")
    ax.scatter([], [], color=C_CSV, label="Flat-file CSV baseline")
    ax.scatter([], [], color=C_NB, label="NetBox REST API")
    ax.legend(frameon=False, loc="lower center", bbox_to_anchor=(0.5, 1.0), ncol=2)
    ax.set_title("Fig. 1  Operation latency, CSV baseline vs NetBox API (T03 = per 10-IP batch)", pad=18)
    save(fig, "fig1-latency-csv-vs-netbox")

    # Fig 2 - T07 flat-file formula sensitivity (quantitative, untimed).
    part_b = t07_result["part_b_data_quality_sensitivity"]
    files = list(part_b)
    formulas = [("countif_declared_prefix", "COUNTIF on declared prefix column"),
                ("rows_with_address_in_prefix", "rows with address in prefix"),
                ("unique_addresses_in_prefix", "unique addresses in prefix")]
    with (CHART_DATA / "fig2-t07-sensitivity.csv").open("w", newline="", encoding="utf-8") as h:
        w = csv.writer(h)
        w.writerow(["file", "formula", "allocated", "utilisation_pct"])
        for f in files:
            for key, _ in formulas:
                w.writerow([f, key, part_b[f][key]["allocated"], part_b[f][key]["utilisation_pct"]])
    produced.append(rel(CHART_DATA / "fig2-t07-sensitivity.csv"))
    fig, ax = plt.subplots(figsize=(3.5, 2.8))
    markers, faces = ["s", "o", "^"], ["black", "white", "#999999"]
    for j, (key, lab) in enumerate(formulas):
        xs = [i + (j - 1) * 0.22 for i in range(len(files))]
        ys = [part_b[f][key]["utilisation_pct"] for f in files]
        ax.scatter(xs, ys, marker=markers[j], s=22, edgecolors="black", facecolors=faces[j],
                   label=lab, zorder=3)
        for x, f in zip(xs, files):
            ax.annotate(f"{part_b[f][key]['allocated']}", (x, part_b[f][key]["utilisation_pct"]),
                        textcoords="offset points", xytext=(0, 5), ha="center", fontsize=5.5)
    truth = t07_result["expected_utilisation_pct"]
    ax.axhline(truth, color=C_NB, linewidth=0.8, linestyle="--",
               label=f"ground truth = NetBox native ({truth} %, 120/254)")
    ax.set_ylim(47.1, 47.8)
    ax.set_xticks(range(len(files)))
    ax.set_xticklabels(["canonical", "T04 copy\n(duplicate row)", "T05 copy\n(out-of-subnet row)"])
    ax.set_ylabel("Reported utilisation (%)")
    ax.legend(frameon=False, fontsize=5.5, loc="upper center", bbox_to_anchor=(0.5, -0.22), ncol=1)
    ax.set_title("Fig. 2  T07 flat-file utilisation by formula\n(labels = counted addresses out of 254)",
                 fontsize=6.5)
    save(fig, "fig2-t07-utilisation-sensitivity")

    # Fig 3 - T10 phase timings (descriptive, one observation each).
    with (CHART_DATA / "fig3-t10-phases.csv").open("w", newline="", encoding="utf-8") as h:
        w = csv.writer(h)
        w.writerow(["method", "phase", "elapsed_ms"])
        for p in t10_phases:
            w.writerow([p["method"], p["phase"], p["elapsed_ms"]])
    produced.append(rel(CHART_DATA / "fig3-t10-phases.csv"))
    fig, ax = plt.subplots(figsize=(3.5, 2.4))
    names = [f"{'CSV' if p['method'] == 'manual_csv' else 'NetBox'}\n{p['phase']}" for p in t10_phases]
    vals = [p["elapsed_ms"] / 1000 for p in t10_phases]
    cols = [C_CSV if p["method"] == "manual_csv" else C_NB for p in t10_phases]
    ax.barh(range(len(vals)), vals, color=cols)
    for i, v in enumerate(vals):
        ax.text(v, i, f" {v:.3f} s", va="center", fontsize=6)
    ax.set_yticks(range(len(vals)))
    ax.set_yticklabels(names, fontsize=6)
    ax.invert_yaxis()
    ax.set_xlabel("Elapsed time (s); one observation per phase")
    ax.set_title("Fig. 3  T10 rebuild phases (descriptive)", fontsize=7)
    save(fig, "fig3-t10-rebuild-phases")
    return produced


# ---------------------------------------------------------------- manifest / index
TEST_FILES = {
    "T01": ("31-t01-preflight.py, 32-create-t01-controlled-fixture.py, 33-measure-t01-next-available.py", "t01"),
    "T02": ("34-measure-t02-single-ip-allocation.py", "t02"),
    "T03": ("35-measure-t03-bulk-allocation.py", "t03"),
    "T04": ("36-t04-duplicate-detection-precheck.py, 37-run-t04-duplicate-detection.py", "t04"),
    "T05": ("38-t05-invalid-subnet-precheck.py, 39-run-t05-invalid-subnet.py", "t05"),
    "T06": ("40-t06-owner-lookup-precheck.py, 41-run-t06-owner-lookup.py", "t06"),
    "T07": ("42-t07-utilisation-precheck.py, 43-run-t07-utilisation.py", "t07"),
    "T08": ("46-t08-release-precheck.py, 47-run-t08-release-ip.py", "t08"),
    "T09": ("48-t09-reallocate-precheck.py, 49-run-t09-reallocate-ip.py", "t09"),
    "T10": ("50-t10-rebuild-precheck.py, 51-run-t10-rebuild-reproducibility.py", "t10"),
}


def encoding_of(path):
    head = Path(path).read_bytes()[:4]
    if head[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return "UTF-16"
    if head[:3] == b"\xef\xbb\xbf":
        return "UTF-8 BOM"
    return "UTF-8"


def manifest_and_index(generated_at):
    entries = {}
    for tid, (scripts, prefix) in TEST_FILES.items():
        files = sorted((p for p in list(RAW.glob(f"{prefix}-*")) + list(PROC.glob(f"{prefix}-*"))
                        + list(LOGS.glob(f"{prefix}-*"))
                        if not p.name.startswith("t01-t10-")),   # cross-test outputs: see "derived"
                       key=lambda p: rel(p))
        entries[tid] = {"scripts": [f"05-automation/{s.strip()}" for s in scripts.split(",")],
                        "files": [{"path": rel(p), "bytes": p.stat().st_size, "sha256": sha256(p),
                                   **({"encoding": encoding_of(p)} if p.suffix == ".txt" else {})}
                                  for p in files]}
        for s in entries[tid]["scripts"]:
            if not (PROJECT / s).exists():
                INCONSISTENCIES.append(f"{tid}: script listed in index not found: {s}")
    lines =["# T01–T10 Evidence Index", "",
             f"Report source: `05-automation/44-process-t01-t10-results.py` (run {generated_at}).",
             "SHA256 hashes of every file are frozen in `07-testing/evidence-freeze-manifest.json`.",
             "Logs of T01–T05 were captured by PowerShell `Tee-Object` and are UTF-16; later logs are UTF-8.",
             "", "| Test | Scripts | Raw evidence | Processed | Logs |", "|---|---|---|---|---|"]
    for tid, e in entries.items():
        def pick(folder):
            return "<br>".join(f"`{Path(f['path']).name}`" for f in e["files"] if f["path"].startswith(folder)) or "—"
        lines.append(f"| {tid} | " + "<br>".join(f"`{Path(s).name}`" for s in e["scripts"]) +
                     f" | {pick('07-testing/raw')} | {pick('07-testing/processed')} | {pick('08-evidence/logs')} |")
    lines += ["", "## Cross-test outputs", "",
              "- `07-testing/processed/t01-t10-master-results.csv` / `.json` — master results dataset",
              "- `07-testing/processed/t01-t10-statistical-summary.json` — statistics, consistency checks, inconsistencies",
              "- `08-evidence/charts/` — paper figures (PNG 300 dpi + PDF) with source data in `charts/data/`",
              "- `09-paper/results-t01-t10.md` — Results synthesis (result / interpretation / limitation)",
              "", "## Notes", "",
              "- `08-evidence/logs/t08-release-precheck-attempt1-format-error.txt` is a preserved failed attempt "
              "(script formatting bug, no writes, no evidence produced).",
              "- T04 also relies on `08-evidence/logs/t04-global-unique-setting.txt` (ENFORCE_GLOBAL_UNIQUE=True).",
              "- T05 and T10 have independent read-only verification logs (`*-post-run-verification.txt`)."]
    INDEX_MD.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return entries


def write_manifest(generated_at, entries, produced):
    """Written last, so every hashed file is already in its final form."""
    derived = [MASTER_CSV, MASTER_JSON, STATS_JSON, INDEX_MD] + [PROJECT / p for p in produced]
    MANIFEST.write_text(json.dumps({
        "generated_at": generated_at,
        "purpose": "Freeze of T01-T10 experiment evidence (SHA256 per file)",
        "tests": entries,
        "derived_outputs": [{"path": rel(p), "bytes": p.stat().st_size, "sha256": sha256(p)}
                            for p in derived],
        "not_hashed": ["07-testing/evidence-freeze-manifest.json (this file)",
                       "08-evidence/logs/t01-t10-processing-run.txt (console log of this run, "
                       "written after the script exits)"],
    }, indent=2), encoding="utf-8")


# ---------------------------------------------------------------- main
def main():
    generated_at = datetime.now(timezone.utc).isoformat()
    print("=" * 104)
    print("44 - FREEZE AND PROCESS T01-T10 RESULTS (read-only: no NetBox, no canonical CSV writes)")
    print("=" * 104)
    t01(); t02(); t03(); t04(); t05(); t06()
    t07_result = t07()
    t08(); t09()
    t10_phases = t10()
    holm(COMPARISONS)

    PROC.mkdir(parents=True, exist_ok=True)
    with MASTER_CSV.open("w", newline="", encoding="utf-8") as h:
        w = csv.DictWriter(h, fieldnames=MASTER_FIELDS)
        w.writeheader()
        for r in MASTER:
            w.writerow({k: (round(v, 4) if isinstance(v, float) else v) for k, v in r.items()})
    MASTER_JSON.write_text(json.dumps({"generated_at": generated_at, "fields": MASTER_FIELDS,
                                       "rows": MASTER}, indent=2, default=str), encoding="utf-8")

    produced = charts(t07_result, t10_phases)
    entries = manifest_and_index(generated_at)

    STATS_JSON.write_text(json.dumps({
        "generated_at": generated_at,
        "policy": {"status": ("EXPLORATORY BENCHMARKING ANALYSIS of one single-host lab environment; "
                              "not a universal performance claim"),
                   "inferential_min_n_per_method": MIN_N_INFERENTIAL,
                   "primary_test": ("two-sided Wilcoxon signed-rank on paired differences "
                                    "d = NetBox - CSV (exact null distribution when |d| has no ties)"),
                   "pairing": "each comparison records its pairing_key (raw CSV column)",
                   "assumption_notes": ("Wilcoxon assumes independent pairs and differences symmetric "
                                        "about their median; runs were sequential on one host and the "
                                        "NetBox tail is right-skewed, so the exact sign test (no symmetry "
                                        "assumption) is reported as a robustness check."),
                   "multiplicity": ("Holm step-down adjustment applied to the primary Wilcoxon p-values "
                                    "only, family = the 7 paired latency comparisons (T01, T02, T06, "
                                    "T07 count, T07 available-ips, T08, T09). The two T07 comparisons "
                                    "share the same CSV sample. Sign-test p-values are not adjusted "
                                    "and not mixed into this family."),
                   "robustness_test": "exact two-sided sign test on the same paired differences",
                   "bootstrap": (f"percentile bootstrap 95 % CI of the median paired difference "
                                 f"(NetBox - CSV): pairs resampled with replacement, {BOOT_REPS} "
                                 f"resamples, seed {SEED}, 2.5th/97.5th percentiles"),
                   "descriptive_only": "T03 (n=5 batches), T04/T05 (n=1), T10 (n=1 per phase)"},
        "paired_comparisons": COMPARISONS,
        "descriptive_only": DESCRIPTIVE_ONLY,
        "consistency_checks": CONSISTENCY_CHECKS,
        "inconsistencies": INCONSISTENCIES,
        "files_read": sorted(set(FILES_READ)),
        "charts": produced,
    }, indent=2, default=str), encoding="utf-8")
    write_manifest(generated_at, entries, produced)

    print(f"\nFiles read ({len(set(FILES_READ))}):")
    for f in sorted(set(FILES_READ)):
        print(f"  {f}")
    print(f"\nMaster rows: {len(MASTER)}")
    print("\nPaired comparisons (n >= 10):")
    for c in COMPARISONS:
        wsr = c["wilcoxon_signed_rank"]
        print(f"  {c['comparison']:<34} pairs={c['pairs']:<3} CSV med {c['csv']['median_ms']:.3f} ms | "
              f"NetBox med {c['netbox']['median_ms']:.3f} ms | ratio {c['ratio_of_medians_netbox_over_csv']:.1f}x | "
              f"CSV faster {c['share_of_pairs_csv_faster']:.0%} | "
              f"95% CI diff [{c['bootstrap_95ci_median_difference_ms'][0]:.2f}, "
              f"{c['bootstrap_95ci_median_difference_ms'][1]:.2f}] | "
              f"key={c['pairing_key']} | Wilcoxon p={wsr['p_value']:.2e} ({wsr['method']}) "
              f"p_holm={wsr['p_holm']:.2e} | sign-test p={c['sign_test']['p_value']:.2e} (robustness)")
    ok = sum(1 for c in CONSISTENCY_CHECKS if c["match"])
    print(f"\nConsistency checks (recomputed vs stored): {ok}/{len(CONSISTENCY_CHECKS)} match")
    print(f"Inconsistencies: {len(INCONSISTENCIES)}")
    for i in INCONSISTENCIES:
        print(f"  - {i}")
    print(f"\nCharts: {len(produced)}")
    for p in produced:
        print(f"  {p}")
    for p in (MASTER_CSV, MASTER_JSON, STATS_JSON, MANIFEST, INDEX_MD):
        print(f"Wrote {rel(p)}")
    print("=" * 104)


if __name__ == "__main__":
    main()
