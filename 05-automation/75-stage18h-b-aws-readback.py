"""
Stage 18H-B3/B4/B6 - live READ-ONLY read-back of the applied AWS VPC IPAM and bounded NetBox <-> AWS comparison.

AWS calls are restricted to get-*/describe-* verbs (local credential_process profile, outside the repository).
NetBox calls are GET-only (session guard). Terraform is only read (`output -json`, `state list`).

Redaction: AWS account IDs, ARNs, owner IDs and credentials are never written. AWS resource IDs are not written either;
each is recorded as a short sha256 fingerprint so the live objects can be correlated with the Terraform state without
publishing the identifier.

This is a bounded deployment verification, not the Stage 18I reconciliation engine.
"""
import argparse
import hashlib
import ipaddress
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parent
ROOT = PROJECT / "terraform/aws-vpc-ipam"
INTENT = PROJECT / "terraform/intent/hybrid-ipam-intent.json"
RAW = PROJECT / "07-testing/raw/stage18h"
READ_ONLY = {"describe-ipams", "describe-ipam-scopes", "describe-ipam-pools", "get-ipam-pool-cidrs", "describe-vpcs"}
EXPECTED_TAGS = {"Project": "Private-Data-Centre-IPAM", "Environment": "simulated-lab", "ManagedBy": "Terraform",
                 "SourceOfTruth": "NetBox", "Purpose": "hybrid-ipam-research", "Stage": "18H"}
EXPECTED_STATE = sorted(["aws_vpc_ipam.hybrid", "aws_vpc_ipam_pool.top_level", "aws_vpc_ipam_pool.regional",
                         "aws_vpc_ipam_pool_cidr.top_level", "aws_vpc_ipam_pool_cidr.regional",
                         "data.aws_region.current"])   # module.intent is provider-less (no state entries)


def fp(x):
    return hashlib.sha256(str(x).encode()).hexdigest()[:12] if x else None


def tags(obj):
    return {t["Key"]: t["Value"] for t in obj.get("Tags") or []}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--profile", required=True)
    a = ap.parse_args()

    def aws(verb, *args):
        if verb not in READ_ONLY:
            raise SystemExit(f"refused non-read-only AWS call: {verb}")
        r = subprocess.run(["aws", "ec2", verb, "--region", region, "--profile", a.profile, "--output", "json",
                            "--no-cli-pager", *args], capture_output=True, text=True)
        if r.returncode != 0:
            raise SystemExit(f"STOP: aws ec2 {verb} failed (detail withheld)")
        return json.loads(r.stdout or "{}")

    intent = json.loads(INTENT.read_text(encoding="utf-8"))
    region = intent["aws_allocation"]["region"]
    child = intent["aws_allocation"]["cidr"]
    parent = intent["hybrid_parent"]["prefix"]

    # ---- Terraform (read only)
    o = subprocess.run(["terraform", "output", "-json"], cwd=ROOT, capture_output=True, text=True, encoding="utf-8")
    sl = subprocess.run(["terraform", "state", "list"], cwd=ROOT, capture_output=True, text=True, encoding="utf-8")
    if o.returncode or sl.returncode:
        raise SystemExit("STOP: terraform output/state not readable")
    out = {k: v["value"] for k, v in json.loads(o.stdout).items()}
    state = sorted(sl.stdout.split())
    ipam_id = out["ipam_id"]
    top_id, reg_id = out["top_level_pool"]["id"], out["regional_pool"]["id"]

    # ---- AWS live read-back
    ipams = aws("describe-ipams", "--ipam-ids", ipam_id)["Ipams"]
    ipam = ipams[0] if len(ipams) == 1 else {}
    scope_id = ipam.get("PrivateDefaultScopeId")
    scopes = aws("describe-ipam-scopes", "--ipam-scope-ids", scope_id)["IpamScopes"] if scope_id else []
    scope = scopes[0] if len(scopes) == 1 else {}
    pools = {p["IpamPoolId"]: p for p in aws("describe-ipam-pools", "--ipam-pool-ids", top_id, reg_id)["IpamPools"]}
    top, reg = pools.get(top_id, {}), pools.get(reg_id, {})
    top_c = [c for c in aws("get-ipam-pool-cidrs", "--ipam-pool-id", top_id)["IpamPoolCidrs"] if c.get("State") == "provisioned"]
    reg_c = [c for c in aws("get-ipam-pool-cidrs", "--ipam-pool-id", reg_id)["IpamPoolCidrs"] if c.get("State") == "provisioned"]
    stage_vpcs = aws("describe-vpcs", "--filters", "Name=tag:Project,Values=Private-Data-Centre-IPAM")["Vpcs"]
    all_ipams_in_scope = [i for i in aws("describe-ipams")["Ipams"] if tags(i).get("Project") == "Private-Data-Centre-IPAM"]

    live = {
        "ipam": {"fingerprint": fp(ipam.get("IpamId")), "tier": ipam.get("Tier"), "home_region": ipam.get("IpamRegion"),
                 "operating_regions": sorted(r["RegionName"] for r in ipam.get("OperatingRegions", [])),
                 "state": ipam.get("State"), "tags": tags(ipam)},
        "private_scope": {"fingerprint": fp(scope.get("IpamScopeId")), "type": scope.get("IpamScopeType"),
                          "is_default": scope.get("IsDefault"), "state": scope.get("State")},
        "top_level_pool": {"fingerprint": fp(top.get("IpamPoolId")), "state": top.get("State"), "locale": top.get("Locale"),
                           "address_family": top.get("AddressFamily"), "source_pool": fp(top.get("SourceIpamPoolId")),
                           "scope": fp(top.get("IpamScopeArn", "").split("/")[-1]) if top.get("IpamScopeArn") else None,
                           "provisioned_cidrs": sorted(c["Cidr"] for c in top_c), "tags": tags(top)},
        "regional_pool": {"fingerprint": fp(reg.get("IpamPoolId")), "state": reg.get("State"), "locale": reg.get("Locale"),
                          "address_family": reg.get("AddressFamily"), "source_pool": fp(reg.get("SourceIpamPoolId")),
                          "allocation_default_netmask": reg.get("AllocationDefaultNetmaskLength"),
                          "provisioned_cidrs": sorted(c["Cidr"] for c in reg_c), "tags": tags(reg)},
        "project_vpcs": len(stage_vpcs), "project_ipams": len(all_ipams_in_scope),
    }
    gen = lambda t: {k: v for k, v in t.items() if k != "Name"}  # noqa: E731
    checks = {
        "terraform_state_exactly_the_approved_resources": state == EXPECTED_STATE,
        "ipam_exists_single_project_ipam": bool(ipam) and live["project_ipams"] == 1,
        "ipam_tier_advanced": ipam.get("Tier") == "advanced",
        "ipam_home_and_operating_region": ipam.get("IpamRegion") == region and live["ipam"]["operating_regions"] == [region],
        "ipam_state_create_complete": ipam.get("State") == "create-complete",
        "private_scope_exists": scope.get("IpamScopeType") == "private" and scope.get("IsDefault") is True,
        "top_level_pool_in_private_scope": bool(top) and bool(scope) and top.get("IpamScopeArn", "").endswith(scope_id or "-"),
        "top_level_pool_cidr_is_child": [c["Cidr"] for c in top_c] == [child],
        "hybrid_parent_not_delegated": parent not in [c["Cidr"] for c in top_c + reg_c],
        "regional_pool_locale": reg.get("Locale") == region,
        "regional_pool_sourced_from_top": reg.get("SourceIpamPoolId") == top_id,
        "regional_cidr_inside_child": bool(reg_c) and all(
            ipaddress.ip_network(c["Cidr"]).subnet_of(ipaddress.ip_network(child)) for c in reg_c),
        "pools_state_create_complete": top.get("State") == "create-complete" and reg.get("State") == "create-complete",
        "generic_academic_tags_present": gen(tags(ipam)) == EXPECTED_TAGS and gen(tags(top)) == EXPECTED_TAGS
        and gen(tags(reg)) == EXPECTED_TAGS,
        "zero_vpcs_created": live["project_vpcs"] == 0 and not any(s.startswith("aws_vpc.") for s in sl.stdout.split()),
    }

    # ---- NetBox (GET only) bounded comparison
    sys.path.insert(0, str(HERE))
    import stage18c_engine as E  # noqa: E402
    real = E.nb.session.request
    E.nb.session.request = lambda m, u, *x, **k: (_ for _ in ()).throw(RuntimeError(f"{m} refused")) \
        if m.upper() not in ("GET", "HEAD", "OPTIONS") else real(m, u, *x, **k)
    nb_parent = E.get("ipam/prefixes/", prefix=parent, vrf_id="null")["results"]
    nb_child = E.get("ipam/prefixes/", prefix=child, vrf_id="null")["results"]
    c0 = nb_child[0] if len(nb_child) == 1 else {}
    netbox = {"parent": parent, "parent_status": nb_parent[0]["status"]["value"] if len(nb_parent) == 1 else None,
              "child": child, "child_id": c0.get("id"), "child_status": (c0.get("status") or {}).get("value"),
              "aws_sync_state": ((c0.get("custom_fields") or {}).get("aws_sync_state") or {}).get("value"),
              "terraform_managed": (c0.get("custom_fields") or {}).get("terraform_managed")}
    comparison = {
        "netbox_parent_reserved": netbox["parent_status"] == "reserved",
        "netbox_child_unique_reserved": len(nb_child) == 1 and netbox["child_status"] == "reserved",
        "netbox_child_id_equals_intent": netbox["child_id"] == intent["aws_allocation"].get("netbox_id"),
        "aws_ipam_space_equals_netbox_child": [c["Cidr"] for c in top_c] == [netbox["child"]],
        "aws_region_equals_intent": live["regional_pool"]["locale"] == region,
    }
    match = all(comparison.values())
    checks["netbox_aws_bounded_match"] = match
    ok = all(checks.values())
    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    ev = {"stage": "18H-B3/B4", "timestamp_utc": ts, "result": "PASS" if ok else "FAIL",
          "netbox_aws": "MATCH" if match else "FAIL", "terraform_state_resources": state, "live": live, "netbox": netbox,
          "comparison": comparison, "checks": checks,
          "redaction": "no account ID, ARN, owner ID or raw AWS resource ID recorded (sha256 fingerprints only)"}
    RAW.mkdir(parents=True, exist_ok=True)
    p = RAW / f"18h-b-aws-readback-{ts}.json"
    p.write_text(json.dumps(ev, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    for k, v in {**checks, **{f"cmp_{k}": v for k, v in comparison.items()}}.items():
        print(f"  {'PASS' if v else 'FAIL'}  {k}")
    print(f"NetBox <-> AWS: {ev['netbox_aws']}   RESULT: {ev['result']}")
    print(f"Evidence: {p.relative_to(PROJECT).as_posix()}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
