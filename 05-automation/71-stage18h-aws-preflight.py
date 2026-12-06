#!/usr/bin/env python3
"""Stage 18H-A1/A2/A3 - AWS read-only identity, discovery and cost preflight.

Read-only by construction: only AWS CLI verbs in READ_ONLY_VERBS are allowed (get-*/describe-*). Uses the
normal local AWS credential chain; no credential is read, printed or stored by this script.

Public evidence is redacted: no account ID, ARN, profile detail, resource ID or owner ID is written.
Only counts, CIDRs (address space, not identifiers) and pass/fail results are recorded.

Pricing comes from the official AWS Price List API (service AmazonVPC, usage type IPAM-Active-IP, EU (Ireland))
at execution time. Cost = active IP addresses x hourly rate (ESTIMATE). It is NOT computed from the size of the /20:
an empty pool or an empty VPC has no active IP addresses.
"""
import argparse
import ipaddress
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[1]
RAW = PROJECT / "07-testing/raw/stage18h"
INTENT = PROJECT / "terraform/intent/hybrid-ipam-intent.json"
REGION = "eu-west-1"
PROJECT_TAG = "Private-Data-Centre-IPAM"
PRICING_LOCATION = "EU (Ireland)"
READ_ONLY_VERBS = {"get-caller-identity", "describe-vpcs", "describe-subnets", "describe-network-interfaces",
                   "describe-ipams", "describe-ipam-pools", "describe-ipam-scopes", "describe-addresses", "get-products", "get-ipam-pool-cidrs"}
# 18H-B: resources tagged Project=Private-Data-Centre-IPAM are this project's own IPAM/pools; they are excluded from the
# overlap basis (their CIDR IS the governed child) and checked separately in the post-apply phase.
# Materiality threshold for the 30-day estimate (USD). Above it: STOP before any AWS create.
MATERIAL_30D_USD = 10.0


PROFILE = []   # ["--profile", <name>] when --profile is given (local credential_process profile; name is generic)


def aws(service, verb, *args, region=REGION):
    if verb not in READ_ONLY_VERBS:
        raise SystemExit(f"refused non-read-only AWS call: {service} {verb}")
    cmd = ["aws", service, verb, "--region", region, "--output", "json", "--no-cli-pager", *PROFILE, *args]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        return None, (r.stderr or "").strip().splitlines()[-1:] or ["error"]
    return json.loads(r.stdout or "{}"), None


def overlaps(cidrs, target):
    t = ipaddress.ip_network(target)
    return sorted(c for c in cidrs if ipaddress.ip_network(c).overlaps(t))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--target", default=None, help="CIDR to check (default: intent aws_allocation.cidr)")
    ap.add_argument("--profile", default=None, help="local AWS CLI profile (e.g. the credential_process profile used by Terraform)")
    ap.add_argument("--label", default="", help="evidence label, e.g. pre-plan / post-plan")
    ap.add_argument("--phase", choices=["pre-apply", "post-apply"], default="pre-apply",
                    help="18H-B: post-apply expects exactly one project IPAM (tag Project=Private-Data-Centre-IPAM)")
    a = ap.parse_args()
    if a.profile:
        PROFILE[:] = ["--profile", a.profile]
    target = a.target or json.loads(INTENT.read_text(encoding="utf-8"))["aws_allocation"]["cidr"]
    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    checks, errors = {}, {}

    # A1 identity (values discarded; only validity recorded)
    ident, err = aws("sts", "get-caller-identity")
    identity_ok = bool(ident and ident.get("Account") and ident.get("Arn"))
    if err:
        errors["identity"] = "call failed (detail withheld)"
    ident = None  # never kept
    checks["credentials_available"] = identity_ok
    checks["identity_validated"] = identity_ok
    auth = {"mechanism": ("AWS CLI short-lived credentials via credential_process (local profile, outside the repository)"
                          if a.profile else "AWS CLI login session (default credential chain)"),
            "profile_kind": "credential_process" if a.profile else "default",
            "process_profile_valid": identity_ok if a.profile else None,
            "credentials_stored_in_repository": False}
    if not identity_ok:
        out = {"stage": "18H-A1", "result": "STOP", "reason": "no valid AWS credentials via the local chain",
               "credentials_available": False, "identity_validated": False, "region": REGION}
        write(ts, out)
        return 2

    # A2 discovery
    vpcs, e1 = aws("ec2", "describe-vpcs")
    subnets, e2 = aws("ec2", "describe-subnets")
    enis, e3 = aws("ec2", "describe-network-interfaces")
    ipams, e4 = aws("ec2", "describe-ipams")
    pools, e5 = aws("ec2", "describe-ipam-pools")
    eips, e6 = aws("ec2", "describe-addresses")
    for k, e in {"vpcs": e1, "subnets": e2, "enis": e3, "ipams": e4, "pools": e5, "eips": e6}.items():
        if e:
            errors[k] = "call failed (detail withheld)"
    if errors:
        write(ts, {"stage": "18H-A2", "result": "STOP", "reason": "discovery incomplete", "failed_calls": sorted(errors)})
        return 2
    vpc_list = vpcs.get("Vpcs", [])
    vpc_cidrs = sorted({c["CidrBlock"] for v in vpc_list for c in v.get("CidrBlockAssociationSet", [])
                        if c.get("CidrBlockState", {}).get("State") in ("associated", "associating")} |
                       {v["CidrBlock"] for v in vpc_list})
    subnet_cidrs = sorted({s["CidrBlock"] for s in subnets.get("Subnets", []) if s.get("CidrBlock")})
    eni_list = enis.get("NetworkInterfaces", [])
    attached = [n for n in eni_list if n.get("Status") == "in-use" and n.get("Attachment")]
    private_ips_all = sum(len(n.get("PrivateIpAddresses", [])) for n in eni_list)
    active_private_ips = sum(len(n.get("PrivateIpAddresses", [])) for n in attached)
    active_prefixes = sum(len(n.get("Ipv4Prefixes", [])) for n in attached)
    is_project = lambda o: any(t.get("Key") == "Project" and t.get("Value") == PROJECT_TAG for t in o.get("Tags") or [])  # noqa: E731
    pool_cidrs, project_pool_cidrs = [], []
    for pl in pools.get("IpamPools", []):
        pc, e = aws("ec2", "get-ipam-pool-cidrs", "--ipam-pool-id", pl["IpamPoolId"])
        if e:
            write(ts, {"stage": "18H-A2", "result": "STOP", "reason": "pool CIDR discovery failed"})
            raise SystemExit(2)
        (project_pool_cidrs if is_project(pl) else pool_cidrs).extend(
            c["Cidr"] for c in pc.get("IpamPoolCidrs", []) if c.get("Cidr"))
    disc = {
        "region": REGION,
        "default_vpc_present": any(v.get("IsDefault") for v in vpc_list),
        "vpc_count": len(vpc_list), "subnet_count": len(subnets.get("Subnets", [])),
        "eni_count": len(eni_list), "eni_attached_in_use_count": len(attached),
        "private_ipv4_on_all_enis": private_ips_all,
        "active_private_ipv4_count": active_private_ips, "active_ipv4_prefix_delegations": active_prefixes,
        "elastic_ip_count": len(eips.get("Addresses", [])),
        "ipam_count": len(ipams.get("Ipams", [])),
        "ipam_tiers": sorted({i.get("Tier", "unknown") for i in ipams.get("Ipams", [])}),
        "ipam_pool_count": len(pools.get("IpamPools", [])),
        "vpc_cidrs": vpc_cidrs, "subnet_cidrs": subnet_cidrs,
    }
    aws_overlap = sorted(set(overlaps(vpc_cidrs, target)) | set(overlaps(subnet_cidrs, target)) |
                         set(overlaps(pool_cidrs, target)))
    disc["ipam_pool_cidrs"] = sorted(set(pool_cidrs))                    # non-project pools (overlap basis)
    disc["project_ipam_count"] = sum(1 for i in ipams.get("Ipams", []) if is_project(i))
    disc["project_ipam_pool_count"] = sum(1 for p in pools.get("IpamPools", []) if is_project(p))
    disc["project_ipam_pool_cidrs"] = sorted(set(project_pool_cidrs))
    disc["non_project_ipam_count"] = disc["ipam_count"] - disc["project_ipam_count"]
    checks["aws_overlap_check"] = "PASS" if not aws_overlap else "FAIL"
    if a.phase == "pre-apply":
        checks["existing_ipam_none"] = disc["ipam_count"] == 0
    else:
        checks["non_project_ipam_none"] = disc["non_project_ipam_count"] == 0
        checks["exactly_one_project_ipam"] = disc["project_ipam_count"] == 1
        checks["project_pool_cidrs_only_governed_child"] = set(disc["project_ipam_pool_cidrs"]) == {target}

    # A3 pricing (official Price List API, at execution time)
    pr, e7 = aws("pricing", "get-products", "--service-code", "AmazonVPC", "--filters",
                 f"Type=TERM_MATCH,Field=location,Value={PRICING_LOCATION}", region="us-east-1")
    rate, rate_desc = None, None
    for p in (pr or {}).get("PriceList", []):
        j = json.loads(p)
        attrs = j["product"]["attributes"]
        if attrs.get("operation") == "IPAM-Active-IP":
            for t in j["terms"].get("OnDemand", {}).values():
                for d in t["priceDimensions"].values():
                    rate, rate_desc = float(d["pricePerUnit"]["USD"]), d["description"]
    if rate is None:
        write(ts, {"stage": "18H-A3", "result": "STOP", "reason": "official IPAM price not retrieved", "checks": checks,
                   "discovery": disc})
        return 2
    billable = active_private_ips + active_prefixes
    hourly = billable * rate
    cost = {
        "label": "ESTIMATE",
        "tier": "IPAM Advanced Tier (required for private IPv4 management)",
        "pricing_source": "AWS Price List API, service AmazonVPC, operation IPAM-Active-IP, location EU (Ireland); "
                          "cross-checked with https://aws.amazon.com/vpc/pricing/ (IPAM tab)",
        "pricing_description": rate_desc, "usd_per_active_ip_hour": rate,
        "billable_active_ip_basis": billable,
        "basis_note": ("active = IP address or prefix on an ENI attached to a resource (IPAM monitors all VPCs in its "
                       "operating region, not only pool allocations); unattached ENIs and empty pools/VPCs are not billed; "
                       "the 4096 addresses of the /20 are NOT the basis"),
        "estimated_hourly_usd": round(hourly, 6), "estimated_daily_usd": round(hourly * 24, 4),
        "estimated_30_day_usd": round(hourly * 24 * 30, 4),
        "materiality_threshold_30_day_usd": MATERIAL_30D_USD,
        "planned_design_adds_active_ips": 0,
    }
    checks["cost_within_threshold"] = cost["estimated_30_day_usd"] <= MATERIAL_30D_USD
    ok = all(v in (True, "PASS") for v in checks.values())
    out = {"stage": "18H-A1/A2/A3" if a.phase == "pre-apply" else "18H-B6", "timestamp_utc": ts,
           "result": "PASS" if ok else "STOP", "label": a.label, "phase": a.phase,
           "authentication": auth,
           "redaction": "account ID, ARNs, profile details, owner IDs and resource IDs are not recorded",
           "target_cidr": target, "checks": checks, "aws_overlapping_cidrs": aws_overlap,
           "discovery": disc, "cost": cost, "this_script_aws_calls": "read-only (get-*/describe-*)"}
    write(ts, out)
    return 0 if ok else 1


def write(ts, out):
    RAW.mkdir(parents=True, exist_ok=True)
    p = RAW / f"18h-aws-preflight-{ts}.json"
    p.write_text(json.dumps(out, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(out, indent=2, sort_keys=True))
    print(f"Wrote {p.relative_to(PROJECT).as_posix()}")


if __name__ == "__main__":
    sys.exit(main())
