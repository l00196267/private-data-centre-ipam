"""
Stage 18H-A5..A8 - authoritative NetBox reservation of the AWS hybrid child (the ONLY NetBox write permitted in 18H-A).

    NetBox parent -> candidate -> validation -> NetBox child reservation -> read-back -> intent export -> Terraform -> AWS

Change reference: CHG-18H-A-AWS-IPAM-RESERVATION. One object: prefix 10.100.0.0/20, status reserved, role hybrid, global
table, inside 10.100.0.0/16, existing governance fields only (owner, scope, custom fields environment, automation_owner,
terraform_managed, change_ticket, aws_sync_state). No new schema. No DELETE (refused by the engine). No PATCH: if the prefix
exists with different semantics the run STOPS.

Modes (gate order):
  discover   live parent / candidate / occupancy, nothing written
  plan       desired object and the expected write count
  precheck   18G safety checks (exporter validate_and_select, every VRF) + protected invariants; must PASS
  dry-run    precheck + the exact payload that apply would send; nothing written
  apply      precheck, then at most ONE POST with authoritative read-back GET + postcondition; invariants after
  verify     read-back + validation of the reservation + invariants (no write)
  idempotency  apply again: must perform 0 writes

Baseline evolution (A8): the immutable 18D-r2 baseline is not rewritten. The approved addition is declared in
config/authorised-baseline-changes.json; the protected hash minus that exact addition must still equal the baseline. A
post-reservation baseline record is written to 07-testing/raw/stage18h/ by `verify`.
"""
import argparse
import importlib.util
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import stage18c_engine as E  # noqa: E402
import stage18d_engine as D  # noqa: E402,F401  (installs the 18D-r2 protected definition + authorised-change overlay)

PROJECT = HERE.parent
RAW = PROJECT / "07-testing/raw/stage18h"
LOGS = PROJECT / "08-evidence/logs/stage18h"
POLICY = yaml.safe_load((HERE / "config/stage18g-hybrid-intent.yaml").read_text(encoding="utf-8"))
REGISTER = json.loads((HERE / "config/authorised-baseline-changes.json").read_text(encoding="utf-8"))
CHG = "CHG-18H-A-AWS-IPAM-RESERVATION"
SPEC = next(c for c in REGISTER["changes"] if c["change_reference"] == CHG)["semantic"]
CHILD, PARENT = SPEC["prefix"], "10.100.0.0/16"

_spec = importlib.util.spec_from_file_location("exporter", HERE / "69-stage18g-hybrid-intent-export.py")
X = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(X)

LOG = []


def out(s=""):
    LOG.append(str(s))
    print(s)


def find_child():
    r = E.get("ipam/prefixes/", prefix=CHILD, vrf_id="null")["results"]
    return r


def desired(L, parent):
    role = next(r["id"] for r in E.get_all("ipam/roles/") if r["slug"] == SPEC["role_slug"])  # IPAM role (not device role)
    return {
        "prefix": CHILD, "status": SPEC["status"], "role": role, "vrf": None, "tenant": None,
        "scope_type": parent["scope_type"], "scope_id": parent["scope_id"],
        "owner": (parent.get("owner") or {}).get("id"), "is_pool": SPEC["is_pool"], "mark_utilized": SPEC["mark_utilized"],
        "description": "AWS hybrid IPAM allocation (eu-west-1) - reserved in NetBox; AWS not yet provisioned",
        "comments": ("Source of truth: NetBox. Purpose: AWS hybrid IPAM allocation. Environment: simulated_lab. "
                     "AWS provisioning: not yet provisioned (Stage 18H-A preflight and plan only; no AWS apply). "
                     f"Approved change {CHG}."),
        "custom_fields": {"environment": "simulated_lab", "automation_owner": "python", "terraform_managed": False,
                          "change_ticket": CHG, "aws_sync_state": "pending"},
    }


def safety(prefixes, ranges, ips, aggregates):
    checks, det, intent = X.validate_and_select(POLICY, prefixes, ranges, ips, aggregates)
    return checks, det, intent


def invariant_checks(base, now):
    return {
        "t01_t10_canonical_unchanged": E.t_ok(now) and now["canonical_address_set_sha256"] == base["canonical_address_set_sha256"],
        "delete_count_unchanged": now["changelog_deletes"] == base["changelog_deletes"],
        "ip_count_unchanged": now["ip_address_count"] == base["ip_address_count"],
        "preexisting_ips_unchanged": now["preexisting_ips_sha256"] == base["preexisting_ips_sha256"],
        "brownfield_unchanged": now["brownfield_sha256"] == base["brownfield_sha256"],
        "protected_unchanged_vs_r2_baseline_minus_authorised": now["protected_sha256"] == D.baseline_r2()[1],
        "cable_count_unchanged": now["cable_count"] == base["cable_count"],
    }


def slim(inv):
    keep = ("canonical_address_set_sha256", "canonical_count", "canonical_matches_baseline", "prefix14_utilisation",
            "ip_address_count", "cable_count", "changelog_total", "changelog_deletes", "brownfield_sha256", "protected_sha256",
            "protected_component_sha256", "preexisting_ips_sha256", "authorised_baseline_additions", "prefixes_semantic_raw_sha256")
    return {k: inv.get(k) for k in keep}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=["discover", "plan", "precheck", "dry-run", "apply", "verify", "idempotency"])
    a = ap.parse_args()
    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    real = E.nb.session.request
    writable = a.mode in ("apply", "idempotency")

    def guard(method, url, *ar, **kw):     # read-only modes: GET/HEAD/OPTIONS only; apply: additionally ONE endpoint, POST only
        m = method.upper()
        if m in ("GET", "HEAD", "OPTIONS") or (writable and m == "POST" and url.rstrip("/").endswith("/api/ipam/prefixes")):
            return real(method, url, *ar, **kw)
        raise RuntimeError(f"Stage 18H-A guard: {method} {url} refused in mode {a.mode}")

    E.nb.session.request = guard
    out("=" * 96)
    out(f"Stage 18H-A | NetBox child reservation {CHILD} under {PARENT} | {CHG} | mode={a.mode} | {ts}")
    out("=" * 96)

    L = E.load()
    inv0 = E.invariants(L)
    aggregates = E.get_all("ipam/aggregates/")
    parent = next((p for p in L["prefixes"] if p["prefix"] == PARENT and p.get("vrf") is None), None)
    existing = find_child()
    checks, det, intent = safety(L["prefixes"], L["ranges"], L["ips"], aggregates)
    want = desired(L, parent) if parent else None
    ev = {"stage": "18H-A", "mode": a.mode, "timestamp_utc": ts, "change_reference": CHG, "child": CHILD, "parent": PARENT,
          "safety_checks": checks, "safety_details": det, "existing_child_ids": [p["id"] for p in existing],
          "invariants_before": slim(inv0), "writes": 0, "operations": []}
    gate = {}

    if existing:
        diff = E.postcondition(want, existing[0]) if len(existing) == 1 else {"_count": len(existing)}
        gate["child_exists_with_desired_semantics"] = not diff
        ev["existing_child_diff"] = diff
        gate["safety_checks_pass_in_reservation_mode"] = all(checks.values()) and det.get("mode") == "netbox_reservation"
    else:
        gate["parent_exists_unique_reserved_hybrid"] = all(checks[k] for k in (
            "parent_exists_and_unique", "parent_status_appropriate", "parent_intended_for_hybrid_cloud",
            "parent_environment_matches_policy", "parent_inside_governed_aggregate", "parent_valid_cidr"))
        gate["safety_checks_all_pass"] = all(checks.values())
        gate["candidate_mode"] = det.get("mode") == "candidate"
        gate["policy_selects_exactly_the_approved_child"] = det.get("selected_child") == CHILD
        gate["child_inside_parent_and_aligned"] = checks.get("child_strictly_inside_parent", False) and det.get("selected_child") == CHILD
        gate["child_free_no_overlap_any_vrf"] = checks.get("child_overlaps_no_existing_allocation", False)
        gate["protected_classes_unaffected"] = checks.get("child_overlaps_no_protected_class", False)
    gate["protected_state_equals_r2_baseline"] = inv0["protected_sha256"] == D.baseline_r2()[1]
    gate["t01_t10_canonical_ok"] = E.t_ok(inv0)
    ev["gate"] = gate
    for k, v in gate.items():
        out(f"  {'PASS' if v else 'FAIL'}  {k}")
    out(f"mode={det.get('mode')} selected={det.get('selected_child')} existing={[p['id'] for p in existing]}")

    expected_writes = 0 if existing else 1
    ev["expected_writes"] = expected_writes
    ok = all(gate.values())

    if a.mode in ("plan", "dry-run"):
        ev["desired"] = want
        out(f"expected writes: {expected_writes}")
        out(json.dumps(want, indent=2, sort_keys=True))
    if a.mode in ("apply", "idempotency") and ok:
        if existing:
            out("child already in desired state -> 0 writes")
        else:
            op = {"kind": "create", "endpoint": "ipam/prefixes/", "target": f"prefix|{CHILD}", "payload": want,
                  "reason": f"{CHG}: authoritative NetBox reservation of the AWS hybrid child before any AWS consumption"}
            rec = E.execute_op(op)
            ev["operations"].append(rec)
            ev["writes"] = 1 if rec.get("http_status") in (200, 201) else 0
            out(f"POST ipam/prefixes/ -> {rec.get('http_status')} outcome={rec['outcome']} id={rec.get('object_id')}")
            ok = ok and rec["outcome"] == E.HTTP_SUCCESS_AND_CONVERGED
        if a.mode == "idempotency":
            gate["second_apply_zero_writes"] = ev["writes"] == 0
            ok = ok and ev["writes"] == 0

    if a.mode in ("apply", "verify", "idempotency"):
        L2 = E.load()
        inv1 = E.invariants(L2)
        ev["invariants_after"] = slim(inv1)
        post = invariant_checks(inv0, inv1)
        now_child = find_child()
        post["child_present_exactly_once"] = len(now_child) == 1
        if now_child:
            rb = E.get(f"ipam/prefixes/{now_child[0]['id']}/")
            post["read_back_matches_desired"] = not E.postcondition(desired(L2, parent), rb)
            post["read_back_is_authorised_addition"] = any(x["id"] == rb["id"] for x in inv1["authorised_baseline_additions"])
            ev["read_back"] = {k: rb.get(k) for k in ("id", "prefix", "status", "role", "vrf", "scope_type", "scope_id",
                                                      "owner", "description", "custom_fields", "is_pool", "mark_utilized")}
        c2, d2, _ = safety(L2["prefixes"], L2["ranges"], L2["ips"], E.get_all("ipam/aggregates/"))
        post["safety_checks_pass_reservation_mode"] = all(c2.values()) and d2.get("mode") == "netbox_reservation"
        post["changelog_delta_equals_writes"] = inv1["changelog_total"] - inv0["changelog_total"] == ev["writes"]
        ev["post_checks"] = post
        ev["post_safety_checks"] = c2
        for k, v in post.items():
            out(f"  {'PASS' if v else 'FAIL'}  {k}")
        ok = ok and all(post.values())
        if a.mode == "verify" and ok:
            base = {"record": "post-reservation approved NetBox baseline (Stage 18H-A)", "timestamp_utc": ts,
                    "evolves_from": {"artifact": D.baseline_r2()[2], "protected_sha256": D.baseline_r2()[1],
                                     "note": "immutable; not rewritten"},
                    "approved_change": CHG, "authorised_additions": inv1["authorised_baseline_additions"],
                    "protected_sha256_minus_authorised": inv1["protected_sha256"],
                    "prefixes_semantic_raw_sha256": inv1["prefixes_semantic_raw_sha256"],
                    "prefix_count": len(L2["prefixes"]), "changelog_total": inv1["changelog_total"],
                    "changelog_deletes": inv1["changelog_deletes"], "ip_address_count": inv1["ip_address_count"],
                    "canonical_address_set_sha256": inv1["canonical_address_set_sha256"],
                    "brownfield_sha256": inv1["brownfield_sha256"]}
            RAW.mkdir(parents=True, exist_ok=True)
            (RAW / f"18h-a-post-reservation-baseline-{ts}.json").write_text(json.dumps(base, indent=2, sort_keys=True) + "\n",
                                                                           encoding="utf-8")
            out(f"post-reservation baseline: 07-testing/raw/stage18h/18h-a-post-reservation-baseline-{ts}.json")

    ev["result"] = "PASS" if ok else "FAIL"
    out(f"writes={ev['writes']}  RESULT: {ev['result']}")
    RAW.mkdir(parents=True, exist_ok=True)
    LOGS.mkdir(parents=True, exist_ok=True)
    name = f"18h-a-reservation-{a.mode}-{ts}"
    (RAW / f"{name}.json").write_text(json.dumps(ev, indent=2, sort_keys=True, default=str) + "\n", encoding="utf-8")
    (LOGS / f"{name}.txt").write_text("\n".join(LOG) + "\n", encoding="utf-8")
    out(f"Evidence: 07-testing/raw/stage18h/{name}.json")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
