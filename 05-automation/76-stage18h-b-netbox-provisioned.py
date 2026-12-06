"""
Stage 18H-B7 - NetBox lifecycle metadata of the approved AWS child after the AWS VPC IPAM apply.

NetBox stays the authoritative source of address intent. This changes ONLY lifecycle metadata of the existing reservation
10.100.0.0/20 (NetBox id 90), using the existing field model (no new schema):

    custom_fields.aws_sync_state : pending -> synced      (exported as aws_state: not_provisioned -> provisioned)
    custom_fields.terraform_managed : false -> true
    custom_fields.change_ticket  : CHG-18H-A-AWS-IPAM-RESERVATION -> CHG-18H-B-AWS-IPAM-PROVISIONED
    description / comments       : "AWS not yet provisioned" -> provisioned in AWS VPC IPAM

The CIDR, status (reserved), role, VRF, scope, owner and tenant are NOT touched (they are not in the payload, and the
postcondition plus the protected-state invariant prove they are unchanged). No DELETE, no POST: the session guard allows
GET/HEAD/OPTIONS, plus PATCH to ipam/prefixes/<id>/ in apply modes only.

Gate: the change is allowed only when the live AWS read-back (75) is PASS with NetBox <-> AWS MATCH and the post-apply
Terraform plan is a no-op (73 --expect noop) - the metadata must describe real, verified state.

Modes: plan | precheck | dry-run | apply | verify | idempotency
"""
import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import stage18c_engine as E  # noqa: E402
import stage18d_engine as D  # noqa: E402,F401  (18D-r2 protected definition + authorised-change overlay)

PROJECT = HERE.parent
RAW = PROJECT / "07-testing/raw/stage18h"
LOGS = PROJECT / "08-evidence/logs/stage18h"
CHG = "CHG-18H-B-AWS-IPAM-PROVISIONED"
CHILD = "10.100.0.0/20"
LOG = []

DESIRED = {
    "description": "AWS hybrid IPAM allocation (eu-west-1) - reserved in NetBox; provisioned in AWS VPC IPAM",
    "comments": ("Source of truth: NetBox. Purpose: AWS hybrid IPAM allocation. Environment: simulated_lab. "
                 "AWS provisioning: provisioned as the top-level pool CIDR of the project AWS VPC IPAM (Advanced tier, "
                 "private scope, regional pool eu-west-1; 0 VPCs) by Terraform from the validated NetBox intent "
                 f"(Stage 18H-B). Reserved under CHG-18H-A-AWS-IPAM-RESERVATION; lifecycle updated under {CHG}."),
    "custom_fields": {"aws_sync_state": "synced", "terraform_managed": True, "change_ticket": CHG},
}
UNCHANGED = ("prefix", "status", "role", "vrf", "scope_type", "scope_id", "owner", "tenant", "is_pool", "mark_utilized")


def out(s=""):
    LOG.append(str(s))
    print(s)


def latest(glob):
    f = sorted(RAW.glob(glob))
    return (json.loads(f[-1].read_text(encoding="utf-8")), f[-1].name) if f else (None, None)


def ident(p):
    return {k: (p.get(k) or {}).get("id", (p.get(k) or {}).get("value")) if isinstance(p.get(k), dict) else p.get(k)
            for k in UNCHANGED}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=["plan", "precheck", "dry-run", "apply", "verify", "idempotency"])
    a = ap.parse_args()
    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    real = E.nb.session.request
    writable = a.mode in ("apply", "idempotency")
    target = {}

    def guard(method, url, *ar, **kw):
        m = method.upper()
        if m in ("GET", "HEAD", "OPTIONS") or (writable and m == "PATCH" and target.get("id")
                                               and url.rstrip("/").endswith(f"/api/ipam/prefixes/{target['id']}")):
            return real(method, url, *ar, **kw)
        raise RuntimeError(f"Stage 18H-B guard: {method} {url} refused in mode {a.mode}")

    E.nb.session.request = guard
    out("=" * 96)
    out(f"Stage 18H-B | NetBox lifecycle metadata of {CHILD} | {CHG} | mode={a.mode} | {ts}")
    out("=" * 96)

    L = E.load()
    inv0 = E.invariants(L)
    found = E.get("ipam/prefixes/", prefix=CHILD, vrf_id="null")["results"]
    child = found[0] if len(found) == 1 else None
    target["id"] = child["id"] if child else None
    rb, rb_name = latest("18h-b-aws-readback-*.json")
    noop, noop_name = latest("18h-b-postapply-plan-analysis-*.json")
    gate = {
        "child_exists_exactly_once": child is not None,
        "child_is_approved_reservation_90": bool(child) and child["id"] == 90 and child["status"]["value"] == "reserved"
        and (child.get("role") or {}).get("slug") == "hybrid" and child.get("vrf") is None,
        "aws_readback_pass_and_match": bool(rb) and rb["result"] == "PASS" and rb["netbox_aws"] == "MATCH",
        "terraform_post_apply_plan_noop": bool(noop) and noop["result"] == "PASS" and noop.get("expect") == "noop",
        "protected_state_equals_r2_baseline_minus_authorised": inv0["protected_sha256"] == D.baseline_r2()[1],
        "t01_t10_canonical_ok": E.t_ok(inv0),
    }
    diff = E.postcondition(DESIRED, child) if child else {"_": "missing"}
    expected_writes = 1 if diff else 0
    ev = {"stage": "18H-B7", "mode": a.mode, "timestamp_utc": ts, "change_reference": CHG, "child": CHILD,
          "child_id": target["id"], "gate": gate, "evidence_used": {"aws_readback": rb_name, "post_apply_plan": noop_name},
          "diff_before": diff, "expected_writes": expected_writes, "writes": 0, "operations": [],
          "identity_before": ident(child) if child else None}
    for k, v in gate.items():
        out(f"  {'PASS' if v else 'FAIL'}  {k}")
    out(f"expected writes: {expected_writes}")
    ok = all(gate.values())
    if a.mode in ("plan", "dry-run"):
        ev["desired"] = DESIRED
        out(json.dumps(DESIRED, indent=2, sort_keys=True))
    if writable and ok:
        if not diff:
            out("already in desired state -> 0 writes")
        else:
            op = {"kind": "update", "endpoint": "ipam/prefixes/", "object_id": child["id"], "target": f"prefix|{CHILD}",
                  "payload": DESIRED, "current": {k: child.get(k) for k in ("description", "comments", "custom_fields")},
                  "reason": f"{CHG}: lifecycle metadata after verified AWS VPC IPAM provisioning"}
            rec = E.execute_op(op)
            ev["operations"].append(rec)
            ev["writes"] = 1 if rec.get("http_status") in (200, 201) else 0
            out(f"PATCH ipam/prefixes/{child['id']}/ -> {rec.get('http_status')} outcome={rec['outcome']}")
            ok = ok and rec["outcome"] in (E.HTTP_SUCCESS_AND_CONVERGED, E.ALREADY_DESIRED_STATE)
        if a.mode == "idempotency":
            gate["second_apply_zero_writes"] = ev["writes"] == 0
            ok = ok and ev["writes"] == 0
    if a.mode in ("apply", "verify", "idempotency"):
        L2 = E.load()
        inv1 = E.invariants(L2)
        now = E.get(f"ipam/prefixes/{target['id']}/") if target["id"] else {}
        post = {
            "read_back_matches_desired": bool(now) and not E.postcondition(DESIRED, now),
            "address_identity_unchanged": bool(now) and ident(now) == ev["identity_before"],
            "t01_t10_canonical_unchanged": E.t_ok(inv1) and inv1["canonical_address_set_sha256"] == inv0["canonical_address_set_sha256"],
            "delete_count_unchanged": inv1["changelog_deletes"] == inv0["changelog_deletes"],
            "preexisting_ips_unchanged": inv1["preexisting_ips_sha256"] == inv0["preexisting_ips_sha256"],
            "brownfield_unchanged": inv1["brownfield_sha256"] == inv0["brownfield_sha256"],
            "protected_unchanged_vs_r2_baseline_minus_authorised": inv1["protected_sha256"] == D.baseline_r2()[1],
            "authorised_addition_still_exact": [x["id"] for x in inv1["authorised_baseline_additions"]] == [target["id"]],
            "changelog_delta_equals_writes": inv1["changelog_total"] - inv0["changelog_total"] == ev["writes"],
        }
        ev["post_checks"] = post
        ev["read_back"] = {k: now.get(k) for k in ("id", "prefix", "status", "role", "vrf", "description", "custom_fields")} if now else None
        for k, v in post.items():
            out(f"  {'PASS' if v else 'FAIL'}  {k}")
        ok = ok and all(post.values())
        if a.mode == "verify" and ok:
            base = {"record": "post-provisioning approved NetBox baseline (Stage 18H-B)", "timestamp_utc": ts,
                    "evolves_from": "07-testing/raw/stage18h/18h-a-post-reservation-baseline-*.json (immutable)",
                    "approved_changes": ["CHG-18H-A-AWS-IPAM-RESERVATION", CHG],
                    "authorised_additions": inv1["authorised_baseline_additions"],
                    "protected_sha256_minus_authorised": inv1["protected_sha256"], "prefix_count": len(L2["prefixes"]),
                    "changelog_total": inv1["changelog_total"], "changelog_deletes": inv1["changelog_deletes"],
                    "ip_address_count": inv1["ip_address_count"],
                    "canonical_address_set_sha256": inv1["canonical_address_set_sha256"],
                    "brownfield_sha256": inv1["brownfield_sha256"]}
            (RAW / f"18h-b-post-provisioning-baseline-{ts}.json").write_text(json.dumps(base, indent=2, sort_keys=True) + "\n",
                                                                            encoding="utf-8")
            out(f"post-provisioning baseline: 07-testing/raw/stage18h/18h-b-post-provisioning-baseline-{ts}.json")
    ev["result"] = "PASS" if ok else "FAIL"
    out(f"writes={ev['writes']}  RESULT: {ev['result']}")
    RAW.mkdir(parents=True, exist_ok=True)
    LOGS.mkdir(parents=True, exist_ok=True)
    name = f"18h-b-netbox-provisioned-{a.mode}-{ts}"
    (RAW / f"{name}.json").write_text(json.dumps(ev, indent=2, sort_keys=True, default=str) + "\n", encoding="utf-8")
    (LOGS / f"{name}.txt").write_text("\n".join(LOG) + "\n", encoding="utf-8")
    out(f"Evidence: 07-testing/raw/stage18h/{name}.json")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
