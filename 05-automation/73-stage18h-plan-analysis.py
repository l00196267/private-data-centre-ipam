"""
Stage 18H-A13 - analysis of the REAL saved Terraform plan (terraform/aws-vpc-ipam/18h-a.tfplan, git-ignored binary).

`terraform show -json` reads the saved plan locally (no AWS call, no state). Policy (fail closed):
  DESTROY = 0, UPDATE / REPLACE of existing AWS resources = 0, UNEXPECTED resource types = 0,
  ADD-only, limited to the project resource family, VPC count <= 1 (0 by default),
  top-level pool CIDR == NetBox-reserved child from the intent, never the hybrid parent,
  only the generic academic tags, IPAM tier advanced, no drift on existing objects.

Drift (18I-0B): resource_drift is classified by hybrid_drift_policy - an explicit allowlist of semantically empty map
attributes; everything else stays strict.

Modes (18H-B): --plan <file> analyses another saved plan; --expect create (default, ADD-only policy above, optionally
--match-approved compares the resource set with the 18H-A approved plan analysis) or --expect noop (post-apply idempotency:
every managed resource no-op, 0 add / change / destroy).

Evidence is redacted: only resource addresses, types, actions and project values (CIDRs, tags) are recorded; no
account ID, ARN or provider configuration is written. The plan binary itself is never committed.
"""
import argparse
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import hybrid_drift_policy as P  # noqa: E402

PROJECT = HERE.parent
ROOT = PROJECT / "terraform/aws-vpc-ipam"
PLAN = ROOT / "18h-a.tfplan"
INTENT = PROJECT / "terraform/intent/hybrid-ipam-intent.json"
RAW = PROJECT / "07-testing/raw/stage18h"
ALLOWED_TYPES = {"aws_vpc_ipam", "aws_vpc_ipam_pool", "aws_vpc_ipam_pool_cidr", "aws_vpc"}
EXPECTED_TAGS = {"Project": "Private-Data-Centre-IPAM", "Environment": "simulated-lab", "ManagedBy": "Terraform",
                 "SourceOfTruth": "NetBox", "Purpose": "hybrid-ipam-research", "Stage": "18H"}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--plan", default=PLAN.name, help="saved plan file in terraform/aws-vpc-ipam/")
    ap.add_argument("--expect", choices=["create", "noop"], default="create")
    ap.add_argument("--match-approved", action="store_true", help="resource set must equal the 18H-A approved plan analysis")
    ap.add_argument("--label", default="18h-a-plan-analysis")
    a = ap.parse_args()
    plan_path = ROOT / a.plan
    if not plan_path.exists():
        print(f"STOP: no saved plan {a.plan}")
        return 2
    r = subprocess.run(["terraform", "show", "-json", plan_path.name], cwd=ROOT, capture_output=True, text=True, encoding="utf-8")
    if r.returncode != 0:
        print("STOP: terraform show failed")
        return 2
    plan = json.loads(r.stdout)
    intent = json.loads(INTENT.read_text(encoding="utf-8"))
    rows, counts = [], {"create": 0, "update": 0, "delete": 0, "replace": 0, "read": 0, "no-op": 0}
    managed = [rc for rc in plan.get("resource_changes", []) if rc.get("mode") == "managed"]
    for rc in plan.get("resource_changes", []):
        acts = rc["change"]["actions"]
        key = "replace" if set(acts) == {"delete", "create"} else acts[0]
        counts[key] = counts.get(key, 0) + 1
        if rc.get("mode") == "managed":
            after = rc["change"].get("after") or {}
            rows.append({"address": rc["address"], "type": rc["type"], "actions": acts,
                         "cidr": after.get("cidr"), "tier": after.get("tier"), "locale": after.get("locale"),
                         "netmask_length": after.get("netmask_length") or after.get("ipv4_netmask_length"),
                         "tags_all": after.get("tags_all")})
    types = sorted({rc["type"] for rc in managed})
    unexpected = sorted(t for t in types if t not in ALLOWED_TYPES)
    top = next((x for x in rows if x["address"] == "aws_vpc_ipam_pool_cidr.top_level"), {})
    ipam = next((x for x in rows if x["type"] == "aws_vpc_ipam"), {})
    tag_rows = [x for x in rows if x["tags_all"] is not None]
    # Drift classification (Stage 18I-0B, hybrid_drift_policy): null <-> {} is benign ONLY for the explicitly allowlisted
    # empty-map attributes observed in 18H-B (`tags`, `allocation_resource_tags`), ONLY when both sides are empty and
    # Terraform plans no action for the resource. Any other difference is MATERIAL drift and fails the check.
    drift = P.classify_plan_drift(plan)
    material = [x for x in drift if x["classification"] == P.MATERIAL]
    if a.expect == "noop":
        checks = {
            "managed_resources_present": bool(managed),
            "all_managed_no_op": all(rc["change"]["actions"] == ["no-op"] for rc in managed),
            "adds_zero": counts["create"] == 0, "changes_zero": counts["update"] == 0,
            "destroys_zero": counts["delete"] == 0, "replaces_zero": counts["replace"] == 0,
            "unexpected_resource_types_zero": not unexpected,
            "vpc_count_zero": sum(1 for x in rows if x["type"] == "aws_vpc") == 0,
            "top_level_pool_is_netbox_reserved_child": top.get("cidr") == intent["aws_allocation"]["cidr"],
            "no_material_drift_on_managed_objects": not material,
        }
        return finish(a, plan, counts, types, unexpected, rows, checks, drift)
    checks = {
        "plan_has_changes": bool(managed),
        "destroy_zero": counts["delete"] == 0,
        "replace_zero": counts["replace"] == 0,
        "modify_existing_zero": counts["update"] == 0,
        "add_only": all(rc["change"]["actions"] == ["create"] for rc in managed),
        "unexpected_resource_types_zero": not unexpected,
        "vpc_count_at_most_one": sum(1 for x in rows if x["type"] == "aws_vpc") <= 1,
        "top_level_pool_is_netbox_reserved_child": top.get("cidr") == intent["aws_allocation"]["cidr"]
        and intent["aws_allocation"].get("netbox_state") == "reserved",
        "hybrid_parent_never_delegated": all(x.get("cidr") != intent["hybrid_parent"]["prefix"] for x in rows),
        "ipam_tier_advanced": ipam.get("tier") == "advanced",
        "only_generic_academic_tags": bool(tag_rows) and all(
            {k: v for k, v in x["tags_all"].items() if k != "Name"} == EXPECTED_TAGS for x in tag_rows),
        "no_drift_on_existing_objects": not plan.get("resource_drift"),
    }
    if a.match_approved:
        appr = sorted(RAW.glob("18h-a-plan-analysis-*.json"))
        aj = json.loads(appr[0].read_text(encoding="utf-8")) if appr else {}
        approved = sorted((x["address"], tuple(x["actions"]), x["cidr"]) for x in aj.get("resources", []))
        checks["matches_approved_18h_a_plan"] = bool(aj) and aj.get("result") == "PASS" and             approved == sorted((x["address"], tuple(x["actions"]), x["cidr"]) for x in rows)
    return finish(a, plan, counts, types, unexpected, rows, checks, drift)


def finish(a, plan, counts, types, unexpected, rows, checks, drift=()):
    ok = all(checks.values())
    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    stage = "18H-A13" if a.label.startswith("18h-a") else ("18I" if a.label.startswith("18i") else
                                                          ("18J" if a.label.startswith("18j") else "18H-B"))
    ev = {"stage": stage, "timestamp_utc": ts, "result": "PASS" if ok else "STOP",
          "expect": a.expect,
          "plan_file": f"terraform/aws-vpc-ipam/{a.plan} (local only, git-ignored)",
          "terraform_version": plan.get("terraform_version"), "summary": {
              "adds": counts["create"], "changes": counts["update"], "destroys": counts["delete"],
              "replaces": counts["replace"], "data_reads": counts["read"]},
          "resource_types": types, "unexpected_resource_types": unexpected,
          "planned_vpc_count": sum(1 for x in rows if x["type"] == "aws_vpc"), "resources": rows, "checks": checks,
          "drift": {"policy": "hybrid_drift_policy (explicit allowlist)",
                    "semantic_empty_map_attributes": sorted(P.SEMANTIC_EMPTY_MAP_ATTRIBUTES), "entries": list(drift),
                    "benign_provider_normalisation": [x["address"] for x in drift if x["classification"] == P.BENIGN],
                    "material": [x["address"] for x in drift if x["classification"] == P.MATERIAL]},
          "redaction": "no account ID, ARN or provider configuration recorded",
          "note": "analysis of a saved plan; the analysis itself makes no AWS call"}
    raw = RAW.parent / f"stage{a.label[:3]}" if a.label.startswith(("18i", "18j")) else RAW
    raw.mkdir(parents=True, exist_ok=True)
    p = raw / f"{a.label}-{ts}.json"
    p.write_text(json.dumps(ev, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    for k, v in checks.items():
        print(f"  {'PASS' if v else 'FAIL'}  {k}")
    print(f"adds={counts['create']} changes={counts['update']} destroys={counts['delete']} types={types} "
          f"vpcs={ev['planned_vpc_count']}")
    print(f"RESULT: {ev['result']}")
    print(f"Evidence: {p.relative_to(PROJECT).as_posix()}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
