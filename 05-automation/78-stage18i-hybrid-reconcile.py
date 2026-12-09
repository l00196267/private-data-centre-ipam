"""
Stage 18I - READ-ONLY three-way reconciliation: NetBox (authoritative intent) <-> Terraform (management state) <->
AWS VPC IPAM (observed state). Classification logic lives in stage18i_reconcile.py (pure, offline-testable).

Modes
  live              collect NetBox (GET), Terraform (show -json / state list) and AWS (describe-* / get-*), sanitise,
                    classify, write one JSON + one readable summary
  capture-fixture   collect the live snapshot, require MATCH, write the sanitised base fixture
                    05-automation/config/stage18i-reconciliation-fixture.json (offline negative tests start from it)
  fixtures          run R01-R06 and boundary B01-B12 offline against that fixture (no network)
  state-protection  verify the private Terraform state backup (outside the repository; its location is never recorded)

Read-only guarantee: every NetBox request passes a session guard (GET/HEAD/OPTIONS only); every AWS call passes a
verb guard (ec2 describe-* / get-* / list-*); every Terraform call passes a sub-command guard (show, state list/show,
plan, output, version, validate). Anything else raises BLOCKED_BY_POLICY before it is sent. 18I never writes to AWS,
NetBox or the Terraform state, and never remediates.

Redaction: no account ID, owner ID, ARN, resource name or raw resource ID is written; AWS / Terraform identities are
sha256[:12] fingerprints. The Terraform state body is never printed or stored.

Usage: python 78-stage18i-hybrid-reconcile.py live --profile <local credential_process profile>
       python 78-stage18i-hybrid-reconcile.py fixtures
       python 78-stage18i-hybrid-reconcile.py state-protection          (needs IPAM_STATE_BACKUP_DIR, outside the repo)
"""
import argparse
import hashlib
import json
import os
import subprocess
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import stage18i_reconcile as R  # noqa: E402

PROJECT = HERE.parent
ROOT = PROJECT / "terraform" / "aws-vpc-ipam"
STATE = ROOT / "terraform.tfstate"
INTENT = PROJECT / "terraform" / "intent" / "hybrid-ipam-intent.json"
POLICY_FILE = HERE / "config" / "stage18g-hybrid-intent.yaml"
FIXTURE = HERE / "config" / "stage18i-reconciliation-fixture.json"
RAW = PROJECT / "07-testing" / "raw" / "stage18i"
LOGS = PROJECT / "08-evidence" / "logs" / "stage18i"
PROJECT_TAG = "Private-Data-Centre-IPAM"
EXPECTED_TAGS = {"Project": PROJECT_TAG, "Environment": "simulated-lab", "ManagedBy": "Terraform",
                 "SourceOfTruth": "NetBox", "Purpose": "hybrid-ipam-research", "Stage": "18H"}
# Stage 18J-B0 naming policy (authorised metadata-only presentation correction): generic Name tags of the three
# Terraform-managed objects, checked apart from the governance tags above. No account or resource identifier in a Name.
EXPECTED_NAMES = {"ipam": "pdc-ipam-euw1", "top_level_pool": "pdc-ipam-top-private",
                  "regional_pool": "pdc-ipam-euw1-private"}
TIER = "advanced"                 # private IPv4 pools need the Advanced tier (Terraform declares it)
VPC_ALLOCATION_NETMASK = 24       # project allocation policy: one /24 per VPC (Terraform var.vpc_netmask = min netmask)
ALLOCATION_MAX_NETMASK = 28       # smallest allocation the regional pool accepts (Terraform allocation_max_netmask_length)
AUTHORITY_MODEL = {"netbox": "authoritative address INTENT", "terraform": "declared infrastructure / management state",
                   "aws_vpc_ipam": "live observed cloud state",
                   "rule": "AWS is never the authority for private-DC intent; Terraform state is not a competing IPAM"}
LOG = []


def out(s=""):
    LOG.append(str(s))
    print(s)


def sha256_file(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def _tags(o, key="Tags"):
    return {t["Key"]: t["Value"] for t in o.get(key) or []}


def _arn_id(arn):
    return arn.rsplit("/", 1)[-1] if arn else None


# ---------------------------------------------------------------- guarded clients
class Clients:
    def __init__(self, profile=None):
        self.profile = profile
        self.aws_calls, self.tf_calls, self.nb_methods, self.blocked = Counter(), Counter(), Counter(), []
        self.region = None
        self.E = None

    def netbox(self):
        if self.E is None:
            import stage18c_engine as E  # noqa: E402
            real = E.nb.session.request

            def guard(method, url, *a, **k):
                try:
                    R.netbox_guard(method)
                except R.PolicyBlocked as e:
                    self.blocked.append({"system": "netbox", "operation": e.operation, "outcome": e.outcome})
                    raise
                self.nb_methods[method.upper()] += 1
                return real(method, url, *a, **k)
            E.nb.session.request = guard
            self.E = E
        return self.E

    def aws(self, verb, *args):
        try:
            R.aws_guard("ec2", verb)
        except R.PolicyBlocked as e:
            self.blocked.append({"system": "aws", "operation": e.operation, "outcome": e.outcome})
            raise
        self.aws_calls[verb] += 1
        r = subprocess.run(["aws", "ec2", verb, "--region", self.region, "--profile", self.profile, "--output", "json",
                            "--no-cli-pager", *args], capture_output=True, text=True)
        if r.returncode != 0:
            raise SystemExit(f"STOP: aws ec2 {verb} failed (detail withheld; check the local credential_process login)")
        return json.loads(r.stdout or "{}")

    def terraform(self, *args):
        try:
            R.terraform_guard(args)
        except R.PolicyBlocked as e:
            self.blocked.append({"system": "terraform", "operation": e.operation, "outcome": e.outcome})
            raise
        self.tf_calls[" ".join(args[:2]) if args[0] == "state" else args[0]] += 1
        return subprocess.run(["terraform", *args], cwd=ROOT, capture_output=True, text=True, encoding="utf-8")


def guard_self_test(c):
    """Attempt forbidden operations through the live guards; each must be refused before anything is sent."""
    nb = c.netbox()
    attempts = []
    for m in ("POST", "PATCH", "PUT", "DELETE"):
        try:
            nb.nb.session.request(m, "http://localhost:8000/api/ipam/prefixes/0/")
            attempts.append({"system": "netbox", "operation": m, "outcome": "SENT"})
        except R.PolicyBlocked:
            attempts.append({"system": "netbox", "operation": m, "outcome": R.BLOCKED_BY_POLICY})
    for v in ("create-vpc", "delete-ipam", "modify-ipam-pool", "allocate-ipam-pool-cidr", "provision-ipam-pool-cidr",
              "create-tags", "delete-tags", "release-ipam-pool-allocation"):
        try:
            R.aws_guard("ec2", v)
            attempts.append({"system": "aws", "operation": v, "outcome": "ALLOWED"})
        except R.PolicyBlocked:
            attempts.append({"system": "aws", "operation": v, "outcome": R.BLOCKED_BY_POLICY})
    for a in (["apply"], ["destroy"], ["import", "x", "y"], ["state", "rm", "x"], ["state", "mv", "x", "y"],
              ["state", "push", "x"], ["refresh"], ["taint", "x"], ["plan", "-destroy"], ["force-unlock", "x"]):
        try:
            R.terraform_guard(a)
            attempts.append({"system": "terraform", "operation": " ".join(a[:2]), "outcome": "ALLOWED"})
        except R.PolicyBlocked:
            attempts.append({"system": "terraform", "operation": " ".join(a[:2]), "outcome": R.BLOCKED_BY_POLICY})
    c.blocked.clear()   # self-test refusals are reported separately from the real run
    return attempts


# ---------------------------------------------------------------- collectors (read-only)
def collect_netbox(c, policy, intent):
    E = c.netbox()
    refs = set(policy.get("reservation_change_references") or [policy.get("change_reference")])
    P = E.get_all("ipam/prefixes/", vrf_id="null")

    def role(p):
        return (p.get("role") or {}).get("slug")
    import ipaddress
    hyb = [p for p in P if role(p) == "hybrid"]
    tops = [p for p in hyb if not any(q is not p and ipaddress.ip_network(p["prefix"]).subnet_of(
        ipaddress.ip_network(q["prefix"])) for q in hyb)]
    parent = tops[0] if len(tops) == 1 else None
    children = []
    for p in hyb:
        cf = p.get("custom_fields") or {}
        if parent and p is not parent and ipaddress.ip_network(p["prefix"]).subnet_of(
                ipaddress.ip_network(parent["prefix"])) and cf.get("change_ticket") in refs:
            sync = cf.get("aws_sync_state")
            env = cf.get("environment")
            children.append({"prefix": p["prefix"], "netbox_id": p["id"], "status": (p.get("status") or {}).get("value"),
                             "role": role(p), "environment": env.get("value") if isinstance(env, dict) else env,
                             "owner": (p.get("owner") or {}).get("name"),
                             "aws_sync_state": sync.get("value") if isinstance(sync, dict) else sync,
                             "terraform_managed": cf.get("terraform_managed"), "change_ticket": cf.get("change_ticket")})
    penv = ((parent or {}).get("custom_fields") or {}).get("environment")
    snap = {"parent": {"prefix": parent["prefix"], "netbox_id": parent["id"], "status": parent["status"]["value"],
                       "role": "hybrid", "owner": (parent.get("owner") or {}).get("name"),
                       "environment": penv.get("value") if isinstance(penv, dict) else penv} if parent else None,
            "governed_children": sorted(children, key=lambda x: x["prefix"]),
            "prefixes": sorted(({"prefix": p["prefix"], "role": role(p), "status": (p.get("status") or {}).get("value")}
                                for p in P), key=lambda x: (ipaddress.ip_network(x["prefix"]), x["role"] or ""))}
    return snap, E.object_change_count()


def collect_terraform(c):
    show = c.terraform("show", "-json", "-no-color")
    sl = c.terraform("state", "list")
    if show.returncode or sl.returncode:
        raise SystemExit("STOP: Terraform state not readable")
    st = json.loads(show.stdout or "{}")
    managed = {}

    def walk(mod):
        for r in mod.get("resources", []):
            if r.get("mode") != "managed":
                continue
            v = r.get("values") or {}
            t = r["type"]
            if t == "aws_vpc_ipam":
                managed[r["address"]] = {"type": t, "id_fp": R.fp(v.get("id")), "tier": v.get("tier"),
                                         "operating_regions": sorted(x["region_name"] for x in v.get("operating_regions") or []),
                                         "private_scope_fp": R.fp(v.get("private_default_scope_id")),
                                         "tags": v.get("tags"), "tags_all": v.get("tags_all")}
            elif t == "aws_vpc_ipam_pool":
                managed[r["address"]] = {"type": t, "id_fp": R.fp(v.get("id")), "scope_fp": R.fp(v.get("ipam_scope_id")),
                                         "source_fp": R.fp(v.get("source_ipam_pool_id")), "locale": R.norm_locale(v.get("locale")),
                                         "address_family": v.get("address_family"),
                                         "allocation_default_netmask": v.get("allocation_default_netmask_length"),
                                         "allocation_min_netmask": v.get("allocation_min_netmask_length"),
                                         "allocation_max_netmask": v.get("allocation_max_netmask_length"),
                                         "allocation_resource_tags": v.get("allocation_resource_tags"),
                                         "tags": v.get("tags"), "tags_all": v.get("tags_all")}
            elif t == "aws_vpc_ipam_pool_cidr":
                managed[r["address"]] = {"type": t, "pool_fp": R.fp(v.get("ipam_pool_id")), "cidr": v.get("cidr")}
            elif t == "aws_vpc":
                managed[r["address"]] = {"type": t, "id_fp": R.fp(v.get("id")), "cidr": v.get("cidr_block")}
            else:
                managed[r["address"]] = {"type": t}
        for ch in mod.get("child_modules", []):
            walk(ch)
    walk((st.get("values") or {}).get("root_module") or {})
    return {"state_present": bool(managed), "managed": managed}, sorted(sl.stdout.split())


def collect_aws(c):
    ipams_raw = c.aws("describe-ipams").get("Ipams", [])
    proj_ids = {i["IpamId"] for i in ipams_raw if _tags(i).get("Project") == PROJECT_TAG}
    ipams = [{"id_fp": R.fp(i["IpamId"]), "project": i["IpamId"] in proj_ids, "tier": i.get("Tier"),
              "home_region": i.get("IpamRegion"),
              "operating_regions": sorted(r["RegionName"] for r in i.get("OperatingRegions", [])),
              "state": i.get("State"), "tags": _tags(i), "private_scope_fp": R.fp(i.get("PrivateDefaultScopeId"))}
             for i in ipams_raw]
    scopes_raw = [s for s in c.aws("describe-ipam-scopes").get("IpamScopes", []) if _arn_id(s.get("IpamArn")) in proj_ids]
    scopes = [{"id_fp": R.fp(s["IpamScopeId"]), "ipam_fp": R.fp(_arn_id(s.get("IpamArn"))), "type": s.get("IpamScopeType"),
               "is_default": s.get("IsDefault"), "state": s.get("State")} for s in scopes_raw]
    pools = []
    for p in c.aws("describe-ipam-pools").get("IpamPools", []):
        if _arn_id(p.get("IpamArn")) not in proj_ids:
            continue
        pid = p["IpamPoolId"]
        cidrs = c.aws("get-ipam-pool-cidrs", "--ipam-pool-id", pid).get("IpamPoolCidrs", [])
        allocs = c.aws("get-ipam-pool-allocations", "--ipam-pool-id", pid).get("IpamPoolAllocations", [])
        pools.append({"id_fp": R.fp(pid), "ipam_fp": R.fp(_arn_id(p.get("IpamArn"))),
                      "scope_fp": R.fp(_arn_id(p.get("IpamScopeArn"))), "source_fp": R.fp(p.get("SourceIpamPoolId")),
                      "locale": R.norm_locale(p.get("Locale")),
                      "address_family": p.get("AddressFamily"), "state": p.get("State"),
                      "allocation_default_netmask": p.get("AllocationDefaultNetmaskLength"),
                      "allocation_min_netmask": p.get("AllocationMinNetmaskLength"),
                      "allocation_max_netmask": p.get("AllocationMaxNetmaskLength"),
                      "allocation_resource_tags": _tags(p, "AllocationResourceTags"), "tags": _tags(p),
                      "provisioned_cidrs": sorted(x["Cidr"] for x in cidrs if x.get("State") == "provisioned"),
                      "allocations": sorted(({"cidr": a.get("Cidr"), "resource_type": a.get("ResourceType"),
                                              "resource_fp": R.fp(a.get("ResourceId")),
                                              "resource_region": a.get("ResourceRegion")} for a in allocs),
                                            key=lambda x: (x["cidr"] or "", x["resource_type"] or ""))})
    resource_cidrs = []
    for s in scopes_raw:
        if s.get("IpamScopeType") != "private":
            continue
        for r in c.aws("get-ipam-resource-cidrs", "--ipam-scope-id", s["IpamScopeId"]).get("IpamResourceCidrs", []):
            rid = r.get("ResourceId")
            resource_cidrs.append({"cidr": r.get("ResourceCidr"), "resource_type": r.get("ResourceType"),
                                   "resource_fp": R.fp(rid),
                                   "vpc_fp": R.fp(r.get("VpcId") or (rid if r.get("ResourceType") == "vpc" else None)),
                                   "management_state": r.get("ManagementState"),
                                   "compliance_status": r.get("ComplianceStatus"), "overlap_status": r.get("OverlapStatus"),
                                   "project_tagged": _tags(r, "ResourceTags").get("Project") == PROJECT_TAG})
    vpcs = [{"id_fp": R.fp(v["VpcId"]), "is_default": v.get("IsDefault"),
             "project_tagged": _tags(v).get("Project") == PROJECT_TAG,
             "cidrs": sorted(a["CidrBlock"] for a in v.get("CidrBlockAssociationSet", [])
                             if (a.get("CidrBlockState") or {}).get("State") == "associated")}
            for v in c.aws("describe-vpcs").get("Vpcs", [])]
    return {"region": c.region, "ipams": sorted(ipams, key=lambda x: x["id_fp"]),
            "non_project_ipam_count": sum(1 for i in ipams if not i["project"]),
            "scopes": sorted(scopes, key=lambda x: x["id_fp"]), "pools": sorted(pools, key=lambda x: x["id_fp"]),
            "resource_cidrs": sorted(resource_cidrs, key=lambda x: (x["cidr"] or "", x["resource_type"] or "",
                                                                    x["resource_fp"] or "")),
            "vpcs": sorted(vpcs, key=lambda x: (x["cidrs"], x["id_fp"]))}


def collect(c):
    policy = yaml.safe_load(POLICY_FILE.read_text(encoding="utf-8"))
    intent = json.loads(INTENT.read_text(encoding="utf-8"))
    c.region = intent["aws_allocation"]["region"]
    state_sha_before = sha256_file(STATE) if STATE.exists() else None
    nb, oc_before = collect_netbox(c, policy, intent)
    tf, state_list = collect_terraform(c)
    aw = collect_aws(c)
    snap = {"schema": "stage18i-reconcile-snapshot/v1",
            "policy": {"region": c.region, "tier": TIER, "vpc_allocation_netmask": VPC_ALLOCATION_NETMASK,
                       "allocation_max_netmask": ALLOCATION_MAX_NETMASK, "expected_tags": EXPECTED_TAGS,
                       "expected_names": EXPECTED_NAMES,
                       "project_tag": PROJECT_TAG, "environment": policy.get("environment"),
                       "change_lineage": sorted(policy.get("reservation_change_references") or [])},
            "intent": {"parent": intent["hybrid_parent"]["prefix"], "child": intent["aws_allocation"]["cidr"],
                       "region": intent["aws_allocation"]["region"], "aws_state": intent["aws_allocation"].get("aws_state"),
                       "netbox_state": intent["aws_allocation"].get("netbox_state"),
                       "intent_sha256": sha256_file(INTENT)},
            "netbox": nb, "terraform": tf, "aws": aw}
    meta = {"netbox_changelog_before": oc_before, "terraform_state_list": state_list,
            "terraform_state_sha256_before": state_sha_before}
    return snap, meta


def aws_counts(aw):
    return {"ipams": len(aw["ipams"]), "project_ipams": sum(1 for i in aw["ipams"] if i["project"]),
            "scopes": len(aw["scopes"]), "pools": len(aw["pools"]),
            "pool_cidrs": sum(len(p["provisioned_cidrs"]) for p in aw["pools"]),
            "pool_allocations": sum(len(p["allocations"]) for p in aw["pools"]), "vpcs": len(aw["vpcs"]),
            "project_vpcs": sum(1 for v in aw["vpcs"] if v["project_tagged"]), "resource_cidrs": len(aw["resource_cidrs"])}


def fingerprints(snap):
    return {"netbox_intent_sha256": R.snapshot_fingerprint(snap["netbox"]),
            "terraform_managed_state_sha256": R.snapshot_fingerprint(snap["terraform"]),
            "aws_observed_sha256": R.snapshot_fingerprint(snap["aws"])}


def write(name, ev, summary_lines):
    RAW.mkdir(parents=True, exist_ok=True)
    LOGS.mkdir(parents=True, exist_ok=True)
    (RAW / f"{name}.json").write_text(json.dumps(ev, indent=2, sort_keys=True, default=str) + "\n", encoding="utf-8")
    (LOGS / f"{name}.txt").write_text("\n".join(summary_lines) + "\n", encoding="utf-8")
    out(f"Evidence: 07-testing/raw/stage18i/{name}.json")


# ---------------------------------------------------------------- modes
def mode_live(a, ts, capture=False):
    c = Clients(a.profile)
    self_test = guard_self_test(c)
    snap, meta = collect(c)
    result = R.classify(snap)
    aws_after = collect_aws(c)                       # second read-only pass: AWS must be identical at the end of the run
    E = c.netbox()
    oc_after = E.object_change_count()
    state_after = sha256_file(STATE) if STATE.exists() else None
    proof = {"netbox_methods": dict(c.nb_methods), "netbox_write_requests": sum(v for k, v in c.nb_methods.items()
                                                                                 if k not in R.NETBOX_ALLOWED_METHODS),
             "netbox_changelog_before": meta["netbox_changelog_before"], "netbox_changelog_after": oc_after,
             "aws_calls": dict(sorted(c.aws_calls.items())),
             "aws_write_calls": sum(v for k, v in c.aws_calls.items() if not k.startswith(R.AWS_ALLOWED_VERB_PREFIXES)),
             "terraform_calls": dict(c.tf_calls),
             "terraform_state_sha256_before": meta["terraform_state_sha256_before"],
             "terraform_state_sha256_after": state_after, "blocked_during_run": c.blocked,
             "guard_self_test": self_test,
             "aws_observed_sha256_before": R.snapshot_fingerprint(snap["aws"]),
             "aws_observed_sha256_after": R.snapshot_fingerprint(aws_after),
             "aws_counts_before": aws_counts(snap["aws"]), "aws_counts_after": aws_counts(aws_after),
             "guard_self_test_all_blocked": all(x["outcome"] == R.BLOCKED_BY_POLICY for x in self_test)}
    proof["read_only"] = proof["netbox_write_requests"] == 0 and proof["aws_write_calls"] == 0 and \
        oc_after == meta["netbox_changelog_before"] and state_after == meta["terraform_state_sha256_before"] and \
        proof["guard_self_test_all_blocked"] and not c.blocked and \
        proof["aws_observed_sha256_before"] == proof["aws_observed_sha256_after"]
    fps = fingerprints(snap)
    lines = [f"Stage 18I | live NetBox <-> Terraform <-> AWS reconciliation | {ts}",
             f"classification: {result['classification']}   safe_to_continue: {result['safe_to_continue']}   "
             f"auto_remediation: {result['auto_remediation']}",
             f"differences: {len(result['differences'])}   out-of-scope observations: {len(result['out_of_scope_observations'])}",
             "", "attribute | NetBox intent | Terraform state | AWS live | result"]
    lines += [f"{r['attribute']} | {r['netbox']} | {r['terraform']} | {r['aws']} | {r['result']}" for r in result["matrix"]]
    lines += ["", "AWS native status (context, mapped):"]
    lines += [f"  {x['resource_type']} {x['cidr']} mgmt={x['management_state']} compliance={x['compliance_status']} "
              f"overlap={x['overlap_status']} -> {x['project_mapping']}" for x in result["aws_native_status"]]
    lines += ["", "Out-of-scope observations:"]
    lines += [f"  {o['aws_cidr']} default={o['is_default_vpc']} overlaps NetBox {o['overlapping_netbox_space']}"
              for o in result["out_of_scope_observations"]]
    lines += ["", f"read-only: {proof['read_only']}  netbox methods {proof['netbox_methods']}  aws calls "
              f"{sum(c.aws_calls.values())} (writes {proof['aws_write_calls']})  terraform {proof['terraform_calls']}",
              f"guard self-test blocked: {sum(1 for x in self_test if x['outcome'] == R.BLOCKED_BY_POLICY)}/{len(self_test)}",
              f"fingerprints: {fps}"]
    for l in lines:
        out(l)
    if capture:
        if result["classification"] != R.MATCH or not proof["read_only"]:
            for x in result["differences"]:
                out(f"  difference: {json.dumps(x, sort_keys=True, default=str)}")
            out("STOP: fixture capture requires a live MATCH and a read-only run")
            return 1
        body = {"provenance": {"captured_utc": ts, "source": "live sanitised snapshot (Stage 18I-8)",
                               "live_classification": result["classification"], "snapshot_sha256": R.snapshot_fingerprint(snap),
                               "redaction": "fingerprints only; no account ID, ARN, owner ID or raw resource ID"},
                "snapshot": snap}
        FIXTURE.write_text(json.dumps(body, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        out(f"Fixture: 05-automation/config/{FIXTURE.name}")
        return 0
    ev = {"stage": "18I", "mode": "live", "timestamp_utc": ts, "authority_model": AUTHORITY_MODEL,
          "classification": result["classification"], "result": result, "snapshot": snap, "fingerprints": fps,
          "terraform_state_list": meta["terraform_state_list"], "read_only_proof": proof,
          "redaction": "no account ID, owner ID, ARN, resource name or raw resource ID; Terraform state body not stored"}
    ev["read_only_proof_file"] = f"07-testing/raw/stage18i/18i-readonly-proof-{ts}.json"
    write(f"18i-live-reconciliation-{ts}", ev, lines)
    RAW.joinpath(f"18i-readonly-proof-{ts}.json").write_text(json.dumps(
        {"stage": "18I", "timestamp_utc": ts, "live_reconciliation": f"18i-live-reconciliation-{ts}.json", **proof},
        indent=2, sort_keys=True, default=str) + "\n", encoding="utf-8")
    return 0 if result["classification"] == R.MATCH and proof["read_only"] else 1


def mode_fixtures(ts):
    body = json.loads(FIXTURE.read_text(encoding="utf-8"))
    base = body["snapshot"]
    rows = [R.run_case(base, case) for case in R.SCENARIOS]
    brows = [R.run_case(base, case) for case in R.BOUNDARY]
    lines = [f"Stage 18I | offline fixture reconciliation | fixture {body['provenance']['snapshot_sha256'][:16]} | {ts}", "",
             "id  | expected | actual | result | description"]
    lines += [f"{r['id']} | {r['expected']} | {r['actual']} | {r['result']} | {r['description']}" for r in rows + brows]
    ok = all(r["result"] == "PASS" for r in rows + brows) and all(r["auto_remediation"] is False for r in rows + brows)
    lines += ["", f"scenarios PASS {sum(r['result'] == 'PASS' for r in rows)}/{len(rows)}   boundary PASS "
                  f"{sum(r['result'] == 'PASS' for r in brows)}/{len(brows)}   RESULT: {'PASS' if ok else 'FAIL'}"]
    for l in lines:
        out(l)
    ev = {"stage": "18I", "mode": "fixtures", "timestamp_utc": ts, "result": "PASS" if ok else "FAIL",
          "fixture": {"file": f"05-automation/config/{FIXTURE.name}", **body["provenance"]},
          "precedence": list(R.PRECEDENCE), "scenarios": rows, "boundary_tests": brows,
          "network_calls": 0, "note": "offline deterministic mutations of the sanitised live snapshot; no AWS or NetBox access"}
    write(f"18i-fixture-reconciliation-{ts}", ev, lines)
    return 0 if ok else 1


def state_protection(ts, write_evidence=True):
    bdir = os.environ.get("IPAM_STATE_BACKUP_DIR")
    res = {"state_backup_present": False, "backup_location": "REDACTED_OUTSIDE_REPOSITORY"}
    tracked = subprocess.run(["git", "ls-files"], cwd=PROJECT, capture_output=True, text=True).stdout
    tracked_state = [f for f in tracked.splitlines() if f.endswith((".tfstate", ".tfstate.backup")) or ".tfstate." in f]
    ign = subprocess.run(["git", "check-ignore", "-q", "terraform/aws-vpc-ipam/terraform.tfstate"], cwd=PROJECT)
    res.update({"git_tracked_state_files": len(tracked_state), "live_state_git_ignored": ign.returncode == 0,
                "terraform_state_git_tracked": bool(tracked_state),
                "live_state_present": STATE.exists(), "state_sha256": sha256_file(STATE) if STATE.exists() else None})
    if bdir and Path(bdir).is_dir():
        files = sorted(Path(bdir).glob("*.tfstate"), key=lambda p: p.stat().st_mtime)
        if files:
            b = files[-1].resolve()
            inside_repo = str(b).lower().startswith(str(PROJECT.resolve()).lower())
            acl = subprocess.run(["icacls", str(b)], capture_output=True, text=True).stdout if os.name == "nt" else ""
            aces = [ln for ln in acl.splitlines()[:-1] if ":" in ln and "(" in ln]
            user = os.environ.get("USERNAME", "")
            res.update({"state_backup_present": True, "backup_sha256": sha256_file(b),
                        "backup_method": "byte copy of the live state (terraform state pull re-serialises the JSON, so its "
                                         "bytes cannot be hash-compared with the file)",
                        "backup_outside_repository": not inside_repo,
                        "backup_outside_synced_folder": "onedrive" not in str(b).lower(),
                        "backup_owner_only_acl": bool(aces) and all(f"\\{user}:" in a or a.strip().startswith(f"{user}:")
                                                                    for a in aces) if os.name == "nt" else None})
    res["hash_match"] = res.get("backup_sha256") is not None and res["backup_sha256"] == res["state_sha256"]
    res["result"] = "PASS" if (res["state_backup_present"] and res["hash_match"] and res["git_tracked_state_files"] == 0
                               and res["live_state_git_ignored"] and res.get("backup_outside_repository")
                               and res.get("backup_owner_only_acl") is not False) else "FAIL"
    res["note"] = ("local state kept for this bounded single-user PoC; remote state (encrypted, locked, versioned backend) "
                   "is the production recommendation and is out of scope here")
    if write_evidence:
        lines = [f"Stage 18I-0A | Terraform state protection | {ts}"] + [f"{k}: {v}" for k, v in sorted(res.items())]
        for l in lines:
            out(l)
        write(f"18i-state-protection-{ts}", {"stage": "18I-0A", "timestamp_utc": ts, **res}, lines)
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=["live", "capture-fixture", "fixtures", "state-protection"])
    ap.add_argument("--profile", help="local credential_process AWS profile (defined outside the repository)")
    a = ap.parse_args()
    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    if a.mode in ("live", "capture-fixture") and not a.profile:
        ap.error("--profile is required for live modes")
    if a.mode == "live":
        return mode_live(a, ts)
    if a.mode == "capture-fixture":
        return mode_live(a, ts, capture=True)
    if a.mode == "fixtures":
        return mode_fixtures(ts)
    return 0 if state_protection(ts)["result"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
