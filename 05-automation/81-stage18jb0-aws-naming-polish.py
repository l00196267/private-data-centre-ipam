"""
Stage 18J-B0 - authorised metadata-only presentation correction of the project AWS VPC IPAM objects, made only through
Terraform from a saved, policy-checked plan.

Owner authorisation (08 Dec 2026): the three Terraform-managed Stage 18H-B objects receive generic Name tags
(pdc-ipam-euw1, pdc-ipam-top-private, pdc-ipam-euw1-private) and plain descriptions. Nothing else changes: no CIDR,
scope, region, tier or allocation policy; no resource added, destroyed or replaced; existing out-of-scope resources and
AWS defaults are not touched. This is not an architecture change and adds no infrastructure.

Modes
  discover    read-only inventory (ec2 describe-* / get-* through the Stage 18I guards). Every observed object is
              classified PROJECT_OWNED (Terraform-managed 18H-B VPC IPAM objects and the scopes AWS created with that
              IPAM), OUT_OF_SCOPE_EXISTING (resources that pre-date and are unrelated to this project) or AWS_DEFAULT
              (default VPC and its default subnets, route table and gateway). Out-of-scope and default objects are
              recorded as counts, CIDRs and a sha256 fingerprint only: no names, no identifiers.
  plan-check  terraform plan -out=18jb0-metadata.tfplan, then the 18J-B0 plan policy on `terraform show -json`:
              0 add / 0 destroy / 0 replace; in-place update only on aws_vpc_ipam.hybrid and the two aws_vpc_ipam_pool
              objects; changed attributes only description / tags / tags_all with exactly the authorised values; the
              governance tags unchanged; both aws_vpc_ipam_pool_cidr objects no-op. Also records the read-only live
              reconciliation before the change (expected: METADATA_DRIFT resource_name only, under the new naming policy).
  apply       requires the plan-check PASS evidence for the exact plan file (--plan-sha256) and an unchanged state;
              byte-copies the live state to the private backup directory (IPAM_STATE_BACKUP_DIR, outside the
              repository and outside synchronised folders) before and after; applies ONLY the saved plan; then verifies
              the post-apply plan is a no-op (73 --expect noop), the live Stage 18I reconciliation is MATCH, AWS project
              counts and every non-Name attribute are unchanged, the out-of-scope and default fingerprints are
              unchanged, and NetBox received 0 writes (changelog unchanged).
  verify      after apply, read-only: Terraform's own terraform.tfstate.backup (re-serialised prior state, git-ignored)
              is compared with the private pre-apply byte copy (nothing is moved or deleted); then every post-apply
              check runs again (plan no-op, live MATCH, names, counts, fingerprints
              against the 18I fixture and the discover evidence, NetBox unchanged, state backup hash match).

Redaction: no account ID, ARN, resource ID, out-of-scope name, customer gateway address or VPN configuration is
written; identities are sha256[:12] fingerprints; every evidence text is checked against the identifiers seen in the run.
Usage: python 81-stage18jb0-aws-naming-polish.py discover|plan-check --profile <local credential_process profile>
       python 81-stage18jb0-aws-naming-polish.py apply --profile <profile> --plan-sha256 <sha256 from plan-check>
       python 81-stage18jb0-aws-naming-polish.py verify --profile <profile>
"""
import argparse
import hashlib
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import hybrid_drift_policy as DP  # noqa: E402
import stage18i_reconcile as R  # noqa: E402

PROJECT = HERE.parent
ROOT = PROJECT / "terraform" / "aws-vpc-ipam"
STATE = ROOT / "terraform.tfstate"
INTENT = PROJECT / "terraform" / "intent" / "hybrid-ipam-intent.json"
RAW = PROJECT / "07-testing" / "raw" / "stage18j"
LOGS = PROJECT / "08-evidence" / "logs" / "stage18j"
FIXTURE = HERE / "config" / "stage18i-reconciliation-fixture.json"
I18_READONLY_PROOF = PROJECT / "07-testing" / "raw" / "stage18i" / "18i-readonly-proof-20261207T073451Z.json"
PLAN = "18jb0-metadata.tfplan"
POST_PLAN = "18jb0-postapply.tfplan"
AUTHORISED = {
    "aws_vpc_ipam.hybrid": {"role": "ipam", "Name": "pdc-ipam-euw1",
                            "description": "Private data-centre hybrid IPAM research environment governed by NetBox."},
    "aws_vpc_ipam_pool.top_level": {"role": "top_level_pool", "Name": "pdc-ipam-top-private",
                                    "description": "Top-level private hybrid address pool governed by NetBox intent."},
    "aws_vpc_ipam_pool.regional": {"role": "regional_pool", "Name": "pdc-ipam-euw1-private",
                                   "description": "Regional private address pool for eu-west-1 governed by NetBox intent."},
}
NOOP_ADDRESSES = {"aws_vpc_ipam_pool_cidr.top_level", "aws_vpc_ipam_pool_cidr.regional"}
METADATA_ATTRIBUTES = {"description", "tags", "tags_all"}
ID_RX = re.compile(r"(?i)arn:aws[\w:/.+=,@-]*|\b(ipam|ipam-pool|ipam-scope|ipam-res-disco|vpc|subnet|rtb|rtbassoc|igw|"
                   r"vgw|cgw|vpn|tgw|eni|sg|acl|dopt)-[0-9a-f]{8,17}\b")
LOG = []


def load_module(name, file):
    spec = importlib.util.spec_from_file_location(name, HERE / file)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


RC = load_module("recon78", "78-stage18i-hybrid-reconcile.py")
assert {v["role"]: v["Name"] for v in AUTHORISED.values()} == RC.EXPECTED_NAMES, "naming policy out of step with 78"


def out(s=""):
    LOG.append(str(s))
    print(s)


def sha256_file(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def redact(text):
    return ID_RX.sub("<redacted>", text)


def stamp_now():
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def write(name, ev, forbidden):
    """Write one JSON + one readable log, refusing if any identifier seen in this run would be written."""
    text = json.dumps(ev, indent=2, sort_keys=True, default=str) + "\n"
    log = "\n".join(LOG) + "\n"
    leaks = sorted({x for x in forbidden if x and (x in text or x in log)}) + ID_RX.findall(text + log)
    if leaks:
        raise SystemExit(f"STOP: redaction check failed ({len(leaks)} identifier(s)); evidence not written")
    RAW.mkdir(parents=True, exist_ok=True)
    LOGS.mkdir(parents=True, exist_ok=True)
    (RAW / f"{name}.json").write_text(text, encoding="utf-8")
    (LOGS / f"{name}.txt").write_text(log, encoding="utf-8")
    print(f"Evidence: 07-testing/raw/stage18j/{name}.json")


def latest(pattern):
    files = sorted(RAW.glob(pattern))
    return (json.loads(files[-1].read_text(encoding="utf-8")), files[-1].name) if files else (None, None)


def tf(args, timeout=900):
    R.terraform_guard(args)                       # plan / show / state list only - never apply here
    return subprocess.run(["terraform", *args], cwd=ROOT, capture_output=True, text=True, encoding="utf-8",
                          timeout=timeout)


def plan_args(profile, out_file):
    return ["plan", "-input=false", "-no-color", "-detailed-exitcode", "-var-file=example.tfvars",
            f"-var=aws_profile={profile}", f"-out={out_file}"]


# ---------------------------------------------------------------- read-only inventory and ownership classes
def _tags(o, key="Tags"):
    return {t["Key"]: t["Value"] for t in o.get(key) or []}


def _arn_id(arn):
    return arn.rsplit("/", 1)[-1] if arn else None


def _keep(o, keys):
    return {k: o.get(k) for k in keys if o.get(k) is not None}


def inventory(c, tfm):
    """Classify every observed object; returns (record, fingerprints, identifiers-seen)."""
    vpn_query = ("VpnConnections[?State!='deleted'].{VpnConnectionId:VpnConnectionId,CustomerGatewayId:CustomerGatewayId,"
                 "VpnGatewayId:VpnGatewayId,TransitGatewayId:TransitGatewayId,Type:Type,State:State,Tags:Tags,"
                 "StaticRoutesOnly:Options.StaticRoutesOnly,Routes:Routes}")  # never the tunnel or gateway configuration
    raw = {"ipams": c.aws("describe-ipams").get("Ipams", []),
           "scopes": c.aws("describe-ipam-scopes").get("IpamScopes", []),
           "pools": c.aws("describe-ipam-pools").get("IpamPools", []),
           "vpcs": c.aws("describe-vpcs").get("Vpcs", []),
           "subnets": c.aws("describe-subnets").get("Subnets", []),
           "route_tables": c.aws("describe-route-tables").get("RouteTables", []),
           "internet_gateways": c.aws("describe-internet-gateways").get("InternetGateways", []),
           "vpn_gateways": [g for g in c.aws("describe-vpn-gateways").get("VpnGateways", []) if g.get("State") != "deleted"],
           "customer_gateways": [g for g in c.aws("describe-customer-gateways").get("CustomerGateways", [])
                                 if g.get("State") != "deleted"],
           "vpn_connections": c.aws("describe-vpn-connections", "--query", vpn_query) or [],
           "transit_gateways": [g for g in c.aws("describe-transit-gateways").get("TransitGateways", [])
                                if g.get("State") != "deleted"]}
    seen = set()
    for objs in raw.values():
        for o in objs:
            for k, v in o.items():
                if isinstance(v, str) and (k.endswith(("Id", "Arn")) or k in ("OwnerId", "IpAddress")):
                    seen.add(v)
    tf_fp = {v.get("id_fp"): addr for addr, v in tfm.items() if v.get("id_fp")}
    proj_ipams = {i["IpamId"] for i in raw["ipams"] if R.fp(i["IpamId"]) in tf_fp}
    rows = []

    def add(kind, cls, oid, canon, **kw):
        rows.append({"type": kind, "class": cls, "fp": R.fp(oid), "_canon": canon, **kw})

    for i in raw["ipams"]:
        cls = "PROJECT_OWNED" if i["IpamId"] in proj_ipams else "OUT_OF_SCOPE_EXISTING"
        extra = {"address": tf_fp.get(R.fp(i["IpamId"])), "name": _tags(i).get("Name"), "description": i.get("Description"),
                 "tier": i.get("Tier"), "home_region": i.get("IpamRegion")} if cls == "PROJECT_OWNED" else {}
        add("ipam", cls, i["IpamId"], _keep(i, ("IpamId", "Tier", "IpamRegion", "Tags", "Description")), **extra)
    for s in raw["scopes"]:
        mine = _arn_id(s.get("IpamArn")) in proj_ipams
        add("ipam_scope", "PROJECT_OWNED" if mine else "OUT_OF_SCOPE_EXISTING", s["IpamScopeId"],
            _keep(s, ("IpamScopeId", "IpamScopeType", "IsDefault", "Tags", "Description")),
            **({"scope_type": s.get("IpamScopeType"), "is_default": s.get("IsDefault"),
                "note": "created by AWS with the project IPAM; not renamed"} if mine else {}))
    for p in raw["pools"]:
        addr = tf_fp.get(R.fp(p["IpamPoolId"]))
        cls = "PROJECT_OWNED" if addr else ("PROJECT_UNMANAGED_POOL" if _arn_id(p.get("IpamArn")) in proj_ipams
                                            else "OUT_OF_SCOPE_EXISTING")
        extra = {"address": addr, "name": _tags(p).get("Name"), "description": p.get("Description"),
                 "locale": R.norm_locale(p.get("Locale"))} if addr else {}
        add("ipam_pool", cls, p["IpamPoolId"], _keep(p, ("IpamPoolId", "Locale", "Tags", "Description", "AddressFamily",
                                                         "SourceIpamPoolId", "AllocationDefaultNetmaskLength")), **extra)
    vpc_cls = {}
    for v in raw["vpcs"]:
        cls = "AWS_DEFAULT" if v.get("IsDefault") else (
            "PROJECT_OWNED" if R.fp(v["VpcId"]) in tf_fp else "OUT_OF_SCOPE_EXISTING")
        vpc_cls[v["VpcId"]] = cls
        add("vpc", cls, v["VpcId"], {**_keep(v, ("VpcId", "CidrBlock", "IsDefault", "Tags", "DhcpOptionsId",
                                                   "InstanceTenancy")),
                                      "cidrs": sorted(a["CidrBlock"] for a in v.get("CidrBlockAssociationSet", []))},
            cidr=v.get("CidrBlock"), has_name_tag="Name" in _tags(v),
            project_tagged=_tags(v).get("Project") == RC.PROJECT_TAG)
    for s in raw["subnets"]:
        add("subnet", vpc_cls.get(s.get("VpcId"), "OUT_OF_SCOPE_EXISTING"), s["SubnetId"],
            _keep(s, ("SubnetId", "VpcId", "CidrBlock", "AvailabilityZone", "DefaultForAz", "MapPublicIpOnLaunch", "Tags")),
            cidr=s.get("CidrBlock"), has_name_tag="Name" in _tags(s))
    for t in raw["route_tables"]:
        routes = sorted((_keep(r, ("DestinationCidrBlock", "DestinationPrefixListId", "GatewayId", "NatGatewayId",
                                   "TransitGatewayId", "VpcPeeringConnectionId", "NetworkInterfaceId", "Origin"))
                         for r in t.get("Routes", [])), key=lambda r: json.dumps(r, sort_keys=True))
        assoc = sorted((_keep(a, ("SubnetId", "Main", "GatewayId")) for a in t.get("Associations", [])),
                       key=lambda r: json.dumps(r, sort_keys=True))
        add("route_table", vpc_cls.get(t.get("VpcId"), "OUT_OF_SCOPE_EXISTING"), t["RouteTableId"],
            {**_keep(t, ("RouteTableId", "VpcId", "Tags")), "routes": routes, "associations": assoc},
            main=any(a.get("Main") for a in t.get("Associations", [])), routes=len(routes),
            has_name_tag="Name" in _tags(t))
    for g in raw["internet_gateways"]:
        vpcs = [a.get("VpcId") for a in g.get("Attachments", [])]
        add("internet_gateway", vpc_cls.get(vpcs[0], "OUT_OF_SCOPE_EXISTING") if vpcs else "OUT_OF_SCOPE_EXISTING",
            g["InternetGatewayId"], {**_keep(g, ("InternetGatewayId", "Tags")), "vpcs": sorted(vpcs)})
    for g in raw["vpn_gateways"]:
        vpcs = [a.get("VpcId") for a in g.get("VpcAttachments", []) if a.get("State") == "attached"]
        add("vpn_gateway", vpc_cls.get(vpcs[0], "OUT_OF_SCOPE_EXISTING") if vpcs else "OUT_OF_SCOPE_EXISTING",
            g["VpnGatewayId"], {**_keep(g, ("VpnGatewayId", "Type", "AmazonSideAsn", "State", "Tags")), "vpcs": sorted(vpcs)})
    for g in raw["customer_gateways"]:
        add("customer_gateway", "OUT_OF_SCOPE_EXISTING", g["CustomerGatewayId"],
            _keep(g, ("CustomerGatewayId", "BgpAsn", "IpAddress", "Type", "State", "Tags")))
    for v in raw["vpn_connections"]:
        add("vpn_connection", "OUT_OF_SCOPE_EXISTING", v["VpnConnectionId"], v)
    for g in raw["transit_gateways"]:
        add("transit_gateway", "OUT_OF_SCOPE_EXISTING", g["TransitGatewayId"],
            _keep(g, ("TransitGatewayId", "State", "Tags", "Description")))

    def fp_class(cls):
        canon = sorted((r["type"], json.dumps(r["_canon"], sort_keys=True, default=str)) for r in rows if r["class"] == cls)
        return hashlib.sha256(json.dumps(canon).encode()).hexdigest()

    classes = sorted({r["class"] for r in rows})
    rec = {"counts": {cls: {} for cls in classes}, "project_owned": [], "out_of_scope_existing": [], "aws_default": []}
    for r in rows:
        rec["counts"][r["class"]][r["type"]] = rec["counts"][r["class"]].get(r["type"], 0) + 1
        pub = {k: v for k, v in r.items() if k not in ("_canon",)}
        if r["class"] == "PROJECT_OWNED":
            rec["project_owned"].append(pub)
        else:
            pub = {k: pub[k] for k in ("type", "class", "cidr", "main", "routes", "has_name_tag", "project_tagged")
                   if k in pub}                              # no names, no fingerprints of unrelated resources
            rec["out_of_scope_existing" if r["class"] != "AWS_DEFAULT" else "aws_default"].append(pub)
    for k in ("project_owned", "out_of_scope_existing", "aws_default"):
        rec[k].sort(key=lambda x: (x["type"], x.get("address") or "", x.get("cidr") or ""))
    fps = {"out_of_scope_existing_sha256": fp_class("OUT_OF_SCOPE_EXISTING"),
           "aws_default_sha256": fp_class("AWS_DEFAULT")}
    rec["unexpected"] = [r["type"] for r in rows if r["class"] == "PROJECT_UNMANAGED_POOL"] + \
        [r["type"] for r in rows if r["type"] == "vpc" and r.get("project_tagged") and r["class"] != "PROJECT_OWNED"]
    return rec, fps, seen


COMPLETED_OPERATION_STATES = {"create-complete", "modify-complete"}


def metadata_normalised(part):
    """Copy of a Stage 18I snapshot part ('aws' or 'terraform') with the resource Name tag removed, the allowlisted
    empty-map provider normalisation (hybrid_drift_policy) applied, and the IPAM / pool lifecycle state reduced to
    'operation-complete' when it is create-complete or modify-complete (AWS records that the last completed operation
    was the authorised metadata modify; any other state - in progress, failed, deleting, isolated - is kept and fails
    the comparison). Used to prove that the authorised 18J-B0 change altered nothing but Name tags: every other
    observed or managed attribute must keep its Stage 18I fingerprint."""
    def strip(o):
        if not isinstance(o, dict):
            return o
        o = dict(o)
        for k in ("tags", "tags_all"):
            if isinstance(o.get(k), dict):
                o[k] = {kk: vv for kk, vv in o[k].items() if kk != "Name"}
        for k in DP.SEMANTIC_EMPTY_MAP_ATTRIBUTES:
            if k in o and (o[k] is None or o[k] == {}):
                o[k] = None
        if o.get("state") in COMPLETED_OPERATION_STATES:
            o["state"] = "operation-complete"
        return o
    p = json.loads(json.dumps(part))
    if "managed" in p:
        p["managed"] = {a: strip(v) for a, v in p["managed"].items()}
    for k in ("ipams", "pools"):
        if k in p:
            p[k] = [strip(x) for x in p[k]]
    return p


def normalised_fingerprints(snap):
    return {"aws_observed_excluding_name_sha256": R.snapshot_fingerprint(metadata_normalised(snap["aws"])),
            "terraform_managed_excluding_name_sha256": R.snapshot_fingerprint(metadata_normalised(snap["terraform"]))}


def fixture_normalised_fingerprints():
    return normalised_fingerprints(json.loads(FIXTURE.read_text(encoding="utf-8"))["snapshot"])


def live(c):
    snap, meta = RC.collect(c)
    result = R.classify(snap)
    return snap, meta, result


def summarise(result):
    return {"classification": result["classification"], "auto_remediation": result["auto_remediation"],
            "differences": [{k: v for k, v in d.items()} for d in result["differences"]]}


def clients(profile):
    c = RC.Clients(profile)
    c.region = json.loads(INTENT.read_text(encoding="utf-8"))["aws_allocation"]["region"]
    return c, RC.guard_self_test(c)


def proof(c, oc_before, oc_after):
    return {"netbox_methods": dict(c.nb_methods),
            "netbox_write_requests": sum(v for k, v in c.nb_methods.items() if k not in R.NETBOX_ALLOWED_METHODS),
            "netbox_changelog_before": oc_before, "netbox_changelog_after": oc_after,
            "aws_calls": dict(sorted(c.aws_calls.items())),
            "aws_write_calls_outside_terraform": sum(v for k, v in c.aws_calls.items()
                                                     if not k.startswith(R.AWS_ALLOWED_VERB_PREFIXES)),
            "terraform_guarded_calls": dict(c.tf_calls), "blocked_during_run": c.blocked}


# ---------------------------------------------------------------- modes
def mode_discover(a, stamp):
    c, st = clients(a.profile)
    E = c.netbox()
    oc0 = E.object_change_count()
    tfp, _ = RC.collect_terraform(c)
    rec, fps, seen = inventory(c, tfp["managed"])
    counts = RC.aws_counts(RC.collect_aws(c))
    oc1 = E.object_change_count()
    pr = proof(c, oc0, oc1)
    checks = {"guard_self_test_all_blocked": all(x["outcome"] == R.BLOCKED_BY_POLICY for x in st),
              "read_only": pr["netbox_write_requests"] == 0 and pr["aws_write_calls_outside_terraform"] == 0 and oc0 == oc1,
              "project_owned_is_terraform_managed_ipam_only": sorted(
                  r["address"] for r in rec["project_owned"] if r.get("address")) == sorted(AUTHORISED),
              "no_unexpected_project_objects": not rec["unexpected"],
              "default_vpc_classified_aws_default": rec["counts"].get("AWS_DEFAULT", {}).get("vpc") == 1}
    res = "PASS" if all(checks.values()) else "STOP"
    out(f"Stage 18J-B0 discover | {stamp} | {res}")
    for cls, cnt in sorted(rec["counts"].items()):
        out(f"  {cls:24s} {json.dumps(cnt, sort_keys=True)}")
    for r in rec["project_owned"]:
        out(f"  PROJECT_OWNED {r['type']:11s} {r.get('address') or r.get('scope_type') or '':30s} "
            f"name={r.get('name')!r} description={r.get('description')!r}")
    out(f"  out-of-scope VPC/subnet CIDRs: {[x.get('cidr') for x in rec['out_of_scope_existing'] if x.get('cidr')]}")
    out(f"  AWS default VPC/subnet CIDRs: {[x.get('cidr') for x in rec['aws_default'] if x.get('cidr')]}")
    for k, v in checks.items():
        out(f"  [{'PASS' if v else 'FAIL'}] {k}")
    ev = {"stage": "18J-B0", "mode": "discover", "generated_utc": stamp, "result": res, "checks": checks,
          "inventory": rec, "fingerprints": fps, "aws_counts": counts, "read_only_proof": pr,
          "guard_self_test": f"{sum(1 for x in st if x['outcome'] == R.BLOCKED_BY_POLICY)}/{len(st)} blocked",
          "redaction": "no account ID, ARN, resource ID, out-of-scope name or VPN / gateway configuration recorded"}
    write(f"18jb0-discover-{stamp}", ev, seen)
    return 0 if res == "PASS" else 1


def plan_policy(plan):
    rows, counts = [], {"add": 0, "change": 0, "destroy": 0, "replace": 0, "no-op": 0, "other": 0}
    for rc in plan.get("resource_changes", []):
        acts = rc["change"]["actions"]
        if rc.get("mode") != "managed":
            rows.append({"address": rc["address"], "actions": acts,
                         "policy": "PASS" if rc["address"] == "data.aws_region.current" and acts == ["read"] else "STOP"})
            continue
        key = ("replace" if set(acts) == {"delete", "create"} else {"create": "add", "update": "change",
                                                                     "delete": "destroy", "no-op": "no-op"}.get(acts[0], "other"))
        counts[key] += 1
        before, after = rc["change"].get("before") or {}, rc["change"].get("after") or {}
        unknown = rc["change"].get("after_unknown") or {}
        changed = sorted(k for k in set(before) | set(after) | set(unknown)
                         if before.get(k) != after.get(k) or "true" in json.dumps(unknown.get(k, False)))
        benign = [k for k in changed if k not in METADATA_ATTRIBUTES
                  and DP.classify_attribute(k, before.get(k), after.get(k), []) == DP.BENIGN]
        other = [k for k in changed if k not in METADATA_ATTRIBUTES and k not in benign]
        row = {"address": rc["address"], "type": rc["type"], "actions": acts, "changed_attributes": changed,
               "benign_empty_map_normalisation": benign, "non_metadata_changes": other,
               "replace_paths_present": bool(rc["change"].get("replace_paths"))}
        addr = rc["address"]
        if addr in AUTHORISED:
            auth = AUTHORISED[addr]
            gov = [{k: v for k, v in (x.get("tags_all") or {}).items() if k != "Name"} for x in (before, after)]
            row.update({"before": {"Name": (before.get("tags") or {}).get("Name"), "description": before.get("description")},
                        "after": {"Name": (after.get("tags") or {}).get("Name"), "description": after.get("description")},
                        "resource_tags_after": sorted(after.get("tags") or {}),
                        "governance_tags_unchanged": gov[0] == gov[1] == RC.EXPECTED_TAGS})
            ok = acts == ["update"] and not other and not row["replace_paths_present"] and \
                row["after"] == {"Name": auth["Name"], "description": auth["description"]} and \
                row["governance_tags_unchanged"] and row["resource_tags_after"] == ["Name"]
        else:
            ok = addr in NOOP_ADDRESSES and acts == ["no-op"]
        row["policy"] = "PASS" if ok else "STOP"
        rows.append(row)
    drift = []
    for dr in plan.get("resource_drift", []):
        b, af = dr["change"].get("before") or {}, dr["change"].get("after") or {}
        attrs = {k: DP.classify_attribute(k, b.get(k), af.get(k), ["no-op"])
                 for k in sorted(set(b) | set(af)) if b.get(k) != af.get(k)}
        drift.append({"address": dr["address"], "attributes": attrs,
                      "acceptable": dr["address"] in AUTHORISED and bool(attrs) and set(attrs.values()) == {DP.BENIGN}})
    strict = DP.classify_plan_drift(plan)
    outputs = {k: v["actions"] for k, v in (plan.get("output_changes") or {}).items()}
    managed = sorted(r["address"] for r in rows if r["address"] in AUTHORISED or r["address"] in NOOP_ADDRESSES)
    checks = {"adds_0": counts["add"] == 0, "destroys_0": counts["destroy"] == 0, "replaces_0": counts["replace"] == 0,
              "other_actions_0": counts["other"] == 0,
              "in_place_updates_exactly_ipam_and_two_pools": sorted(
                  r["address"] for r in rows if r.get("actions") == ["update"]) == sorted(AUTHORISED),
              "pool_cidrs_not_changed_or_replaced": sorted(
                  r["address"] for r in rows if r.get("actions") == ["no-op"]) == sorted(NOOP_ADDRESSES),
              "resource_set_exact": managed == sorted(set(AUTHORISED) | NOOP_ADDRESSES),
              "only_description_and_tags_change": all(r["policy"] == "PASS" for r in rows),
              "drift_only_known_empty_map_normalisation": all(d["acceptable"] for d in drift),
              "outputs_unchanged": all(v == ["no-op"] for v in outputs.values())}
    return rows, counts, drift, strict, outputs, checks


def mode_plan_check(a, stamp):
    c, st = clients(a.profile)
    E = c.netbox()
    oc0 = E.object_change_count()
    snap, meta, pre = live(c)
    tfp = snap["terraform"]
    _, _, seen = inventory(c, tfp["managed"])
    state_sha = sha256_file(STATE)
    plan_file = ROOT / PLAN
    if plan_file.exists():
        plan_file.unlink()
    cp = tf(plan_args(a.profile, PLAN))
    shown = tf(["show", "-json", PLAN])
    if cp.returncode not in (0, 2) or shown.returncode != 0:
        out("STOP: terraform plan / show failed (detail withheld)")
        return 2
    plan = json.loads(shown.stdout)
    rows, counts, drift, strict, outputs, checks = plan_policy(plan)
    summary_line = next((redact(x) for x in cp.stdout.splitlines() if x.startswith(("Plan:", "No changes."))), None)
    pre_reasons = sorted({(d["class"], d["reason"]) for d in pre["differences"]})
    checks.update({"terraform_plan_exit_2_changes_present": cp.returncode == 2,
                   "pre_change_drift_is_resource_name_only": pre["classification"] == R.METADATA_DRIFT and
                   pre_reasons == [(R.METADATA_DRIFT, "resource_name")],
                   "state_unchanged_by_plan": sha256_file(STATE) == state_sha,
                   "netbox_read_only": E.object_change_count() == oc0 and
                   sum(v for k, v in c.nb_methods.items() if k not in R.NETBOX_ALLOWED_METHODS) == 0})
    res = "PASS" if all(checks.values()) else "STOP"
    out(f"Stage 18J-B0 plan-check | {stamp} | {res}")
    out(f"  terraform: {summary_line}")
    out(f"  counts: {counts}")
    for r in rows:
        out(f"  [{r['policy']}] {r['address']:36s} {r['actions']} changed={r.get('changed_attributes')}")
        if "before" in r:
            out(f"         Name {r['before']['Name']!r} -> {r['after']['Name']!r}")
            out(f"         description {r['before']['description']!r} -> {r['after']['description']!r}")
    for d in drift:
        out(f"  drift {d['address']}: {d['attributes']} acceptable={d['acceptable']}")
    out(f"  pre-change live reconciliation: {pre['classification']} {pre_reasons}")
    for k, v in checks.items():
        out(f"  [{'PASS' if v else 'FAIL'}] {k}")
    plan_sha = sha256_file(plan_file)
    out(f"  plan sha256: {plan_sha}")
    ev = {"stage": "18J-B0", "mode": "plan-check", "generated_utc": stamp, "result": res, "checks": checks,
          "authorisation": "authorised metadata-only presentation correction / no architecture change / no new infrastructure",
          "plan": {"file": PLAN, "sha256": plan_sha, "terraform_summary": summary_line, "detailed_exitcode": cp.returncode,
                   "counts": counts, "resources": rows, "outputs": outputs},
          "drift": {"entries": drift, "strict_hybrid_drift_policy": strict,
                    "note": "hybrid_drift_policy classifies the known null<->{} provider normalisation as MATERIAL whenever "
                            "an action is planned (strict rule, unchanged). 18J-B0 accepts a drift entry only if it is that "
                            "same allowlisted empty-map normalisation on one of the three authorised objects."},
          "state_sha256_at_plan": state_sha, "pre_change_reconciliation": summarise(pre),
          "naming_policy": RC.EXPECTED_NAMES}
    write(f"18jb0-plan-check-{stamp}", ev, seen)
    return 0 if res == "PASS" else 1


def owner_only_acl(p):
    user = os.environ.get("USERNAME", "")
    if os.name == "nt" and user:
        subprocess.run(["icacls", str(p), "/inheritance:r", "/grant:r", f"{user}:F"], capture_output=True, text=True)


def private_backup(bdir, label, stamp):
    b = bdir / f"aws-vpc-ipam-18jb0-{label}-{stamp}.tfstate"
    shutil.copyfile(STATE, b)                     # byte copy (terraform state pull would re-serialise the JSON)
    owner_only_acl(b)
    return sha256_file(b)


def mode_apply(a, stamp):
    pc, pc_name = latest("18jb0-plan-check-*.json")
    plan_file = ROOT / PLAN
    bdir = Path(os.environ.get("IPAM_STATE_BACKUP_DIR", "")).resolve() if os.environ.get("IPAM_STATE_BACKUP_DIR") else None
    pre_conditions = {
        "plan_check_evidence_pass": bool(pc) and pc["result"] == "PASS",
        "saved_plan_present": plan_file.exists(),
        "saved_plan_is_the_reviewed_plan": plan_file.exists() and bool(pc) and
        sha256_file(plan_file) == pc["plan"]["sha256"] == a.plan_sha256,
        "state_unchanged_since_plan": bool(pc) and sha256_file(STATE) == pc["state_sha256_at_plan"],
        "backup_dir_outside_repository_and_sync": bool(bdir) and bdir.is_dir() and
        not str(bdir).lower().startswith(str(PROJECT.resolve()).lower()) and "onedrive" not in str(bdir).lower()}
    if not all(pre_conditions.values()):
        out(f"STOP: apply preconditions not met: {[k for k, v in pre_conditions.items() if not v]}")
        return 2
    c, st = clients(a.profile)
    E = c.netbox()
    oc0 = E.object_change_count()
    snap0, _, pre = live(c)
    inv0, fps0, seen = inventory(c, snap0["terraform"]["managed"])
    counts0 = RC.aws_counts(snap0["aws"])
    norm0 = normalised_fingerprints(snap0)
    pre_reasons = sorted({(d["class"], d["reason"]) for d in pre["differences"]})
    if pre_reasons != [(R.METADATA_DRIFT, "resource_name")]:
        out(f"STOP: unexpected pre-apply reconciliation {pre['classification']} {pre_reasons}")
        return 2
    state0 = sha256_file(STATE)
    b0 = private_backup(bdir, "preapply", stamp)
    # ---- the only write of Stage 18J-B0: Terraform applies the exact saved, policy-checked plan
    cp = subprocess.run(["terraform", "apply", "-input=false", "-no-color", PLAN], cwd=ROOT, capture_output=True,
                        text=True, encoding="utf-8", timeout=1800)
    apply_lines = [redact(x.strip()) for x in cp.stdout.splitlines()
                   if re.search(r"Modifying\.\.\.|Modifications complete|Apply complete|Error", x)]
    for x in apply_lines:
        out(f"  terraform: {x}")
    if cp.returncode != 0:
        out("STOP: terraform apply failed - no retry; state backup kept privately")
        write(f"18jb0-apply-{stamp}", {"stage": "18J-B0", "mode": "apply", "generated_utc": stamp, "result": "FAIL",
                                       "apply_exit": cp.returncode, "apply_summary": apply_lines}, seen)
        return 2
    state1 = sha256_file(STATE)
    tbak = ROOT / "terraform.tfstate.backup"            # Terraform's own copy of the prior state (identifiers inside)
    tbak_is_preapply = tbak.exists() and sha256_file(tbak) == state0 == b0
    if tbak_is_preapply:
        tbak.unlink()                                   # the private pre-apply byte copy holds the same bytes
    arch = os.environ.get("IPAM_PRIVATE_ARCHIVE_DIR")
    applied_plan_sha = sha256_file(plan_file)
    if arch and Path(arch).is_dir():
        shutil.move(str(plan_file), str(Path(arch) / f"{PLAN[:-7]}-{stamp}.tfplan"))
    elif plan_file.exists():
        plan_file.unlink()
    b1 = private_backup(bdir, "postapply", stamp)
    # ---- post-apply verification (read-only)
    pcp = tf(plan_args(a.profile, POST_PLAN))
    ana = subprocess.run([sys.executable, "-B", "73-stage18h-plan-analysis.py", "--plan", POST_PLAN, "--expect", "noop",
                          "--label", "18jb0-postapply-plan-analysis"], cwd=HERE, capture_output=True, text=True,
                         encoding="utf-8")
    pa, pa_name = latest("18jb0-postapply-plan-analysis-*.json")
    post_plan_sha = sha256_file(ROOT / POST_PLAN) if (ROOT / POST_PLAN).exists() else None
    if (ROOT / POST_PLAN).exists():
        (ROOT / POST_PLAN).unlink()                    # validation-only no-op plan; it can hold provider identifiers
    snap1, meta1, post = live(c)
    aws_again = RC.collect_aws(c)
    inv1, fps1, seen1 = inventory(c, snap1["terraform"]["managed"])
    counts1 = RC.aws_counts(snap1["aws"])
    norm1 = normalised_fingerprints(snap1)
    oc1 = E.object_change_count()
    sp = RC.state_protection(stamp, write_evidence=False)
    i18 = json.loads(I18_READONLY_PROOF.read_text(encoding="utf-8"))
    fixture_norm = fixture_normalised_fingerprints()
    names = {r["address"]: {"Name": r.get("name"), "description": r.get("description")}
             for r in inv1["project_owned"] if r.get("address")}
    pr = proof(c, oc0, oc1)
    checks = {
        "apply_from_saved_reviewed_plan": cp.returncode == 0 and applied_plan_sha == a.plan_sha256,
        "apply_summary_0_added_3_changed_0_destroyed": any("0 added, 3 changed, 0 destroyed" in x for x in apply_lines),
        "private_state_backup_before_apply": b0 == state0,
        "post_apply_plan_0_add_0_change_0_destroy": pcp.returncode == 0 and "No changes." in pcp.stdout and
        ana.returncode == 0 and bool(pa) and pa["result"] == "PASS" and
        pa["summary"]["adds"] == pa["summary"]["changes"] == pa["summary"]["destroys"] == 0 and not pa["drift"]["material"],
        "live_reconciliation_match": post["classification"] == R.MATCH and not post["differences"] and
        post["auto_remediation"] is False,
        "authorised_names_and_descriptions_live": names == {k: {"Name": v["Name"], "description": v["description"]}
                                                            for k, v in AUTHORISED.items()},
        "aws_project_counts_unchanged": counts1 == counts0 == i18["aws_counts_after"],
        "aws_stable_during_post_checks": R.snapshot_fingerprint(aws_again) == R.snapshot_fingerprint(snap1["aws"]),
        "only_name_changed_in_aws_and_terraform_records": norm1 == norm0 == fixture_norm,
        "out_of_scope_existing_unchanged": fps1["out_of_scope_existing_sha256"] == fps0["out_of_scope_existing_sha256"],
        "aws_default_unchanged": fps1["aws_default_sha256"] == fps0["aws_default_sha256"],
        "ownership_classes_unchanged": inv1["counts"] == inv0["counts"],
        "netbox_0_writes_changelog_unchanged": pr["netbox_write_requests"] == 0 and oc1 == oc0 ==
        i18["netbox_changelog_after"],
        "no_aws_write_outside_terraform": pr["aws_write_calls_outside_terraform"] == 0 and not c.blocked,
        "private_state_backup_matches_post_apply_state": sp["result"] == "PASS" and sp["hash_match"] and b1 == state1,
        "terraform_backup_file_and_plans_removed_from_repository": not tbak.exists() and not plan_file.exists() and
        not (ROOT / POST_PLAN).exists()}
    res = "PASS" if all(checks.values()) else "FAIL"
    out(f"Stage 18J-B0 apply | {stamp} | {res}")
    out(f"  post-apply live reconciliation: {post['classification']} ({len(post['differences'])} differences)")
    out(f"  aws counts: {counts1}")
    for k, v in names.items():
        out(f"  {k:30s} Name={v['Name']!r}")
    for k, v in checks.items():
        out(f"  [{'PASS' if v else 'FAIL'}] {k}")
    ev = {"stage": "18J-B0", "mode": "apply", "generated_utc": stamp, "result": res, "checks": checks,
          "authorisation": "authorised metadata-only presentation correction / no architecture change / no new infrastructure",
          "plan_check_evidence": pc_name, "applied_plan_sha256": applied_plan_sha, "apply_summary": apply_lines,
          "pre_apply_reconciliation": summarise(pre), "post_apply_reconciliation": summarise(post),
          "post_apply_plan": {"detailed_exitcode": pcp.returncode, "evidence": pa_name, "plan_sha256": post_plan_sha,
                              "summary": pa and pa["summary"], "drift_material": pa and pa["drift"]["material"]},
          "names_after": names, "aws_counts": {"before": counts0, "after": counts1, "stage18i": i18["aws_counts_after"]},
          "lifecycle_states": {when: {"ipams": [i.get("state") for i in s["aws"]["ipams"]],
                                      "pools": sorted(p.get("state") for p in s["aws"]["pools"])}
                               for when, s in (("before", snap0), ("after", snap1))},
          "fingerprints": {"before": {**fps0, **norm0}, "after": {**fps1, **norm1}, "stage18i_fixture": fixture_norm},
          "ownership_counts": inv1["counts"],
          "state": {"sha256_before": state0, "sha256_after": state1, "private_backup_before_sha256": b0,
                    "private_backup_after_sha256": b1, "backup_location": "REDACTED_OUTSIDE_REPOSITORY",
                    "terraform_backup_file_was_preapply_copy": tbak_is_preapply,
                    "state_protection": {k: v for k, v in sp.items() if k != "note"}},
          "read_only_proof_outside_terraform_apply": pr}
    write(f"18jb0-apply-{stamp}", ev, seen | seen1)
    return 0 if res == "PASS" else 1


def _state_equivalent(a, b):
    """Two state documents are equivalent when they differ at most in the order of check_results entries (Terraform
    re-serialises the prior state when it writes terraform.tfstate.backup)."""
    def canon(s):
        s = dict(s)
        s["check_results"] = sorted(s.get("check_results") or [], key=lambda x: json.dumps(x, sort_keys=True))
        return s
    return canon(a) == canon(b)


def mode_verify(a, stamp):
    """Read-only: record Terraform's local backup file (equivalence with the private pre-apply copy), then run every
    post-apply check again. Moves, deletes and writes nothing except its own evidence."""
    ap_ev, ap_name = latest("18jb0-apply-*.json")
    disc, disc_name = latest("18jb0-discover-*.json")
    bdir = Path(os.environ["IPAM_STATE_BACKUP_DIR"]).resolve() if os.environ.get("IPAM_STATE_BACKUP_DIR") else None
    if not (ap_ev and disc and bdir and bdir.is_dir()):
        out("STOP: verify needs the apply and discover evidence and IPAM_STATE_BACKUP_DIR")
        return 2
    tbak = ROOT / "terraform.tfstate.backup"
    house = {"terraform_backup_file_present": tbak.exists()}
    if tbak.exists():
        pre = sorted(bdir.glob("*18jb0-preapply-*.tfstate"))[-1]
        tb, pr_ = json.loads(tbak.read_bytes()), json.loads(pre.read_bytes())
        house.update({"equivalent_to_private_preapply_copy": _state_equivalent(tb, pr_),
                      "same_serial": tb.get("serial") == pr_.get("serial"),
                      "same_resources": tb.get("resources") == pr_.get("resources"),
                      "differs_only_in_check_results_order": tb != pr_ and _state_equivalent(tb, pr_)})
        house["left_in_place"] = ("git-ignored local file next to the live terraform.tfstate (same exposure class); "
                                  "not moved or deleted by this read-only verification")
    c, st = clients(a.profile)
    E = c.netbox()
    oc0 = E.object_change_count()
    pcp = tf(plan_args(a.profile, POST_PLAN))
    ana = subprocess.run([sys.executable, "-B", "73-stage18h-plan-analysis.py", "--plan", POST_PLAN, "--expect", "noop",
                          "--label", "18jb0-verify-plan-analysis"], cwd=HERE, capture_output=True, text=True,
                         encoding="utf-8")
    pa, pa_name = latest("18jb0-verify-plan-analysis-*.json")
    if (ROOT / POST_PLAN).exists():
        (ROOT / POST_PLAN).unlink()
    snap, meta, res_ = live(c)
    inv, fps, seen = inventory(c, snap["terraform"]["managed"])
    counts = RC.aws_counts(snap["aws"])
    norm = normalised_fingerprints(snap)
    oc1 = E.object_change_count()
    sp = RC.state_protection(stamp, write_evidence=False)
    i18 = json.loads(I18_READONLY_PROOF.read_text(encoding="utf-8"))
    names = {r["address"]: {"Name": r.get("name"), "description": r.get("description")}
             for r in inv["project_owned"] if r.get("address")}
    pr = proof(c, oc0, oc1)
    failed_in_apply = sorted(k for k, v in ap_ev["checks"].items() if not v)
    leftovers = sorted(p.name for p in ROOT.iterdir() if p.suffix == ".tfplan")
    house["git_ignored"] = subprocess.run(["git", "check-ignore", "-q", str(tbak)], cwd=PROJECT).returncode == 0
    checks = {
        "apply_evidence_only_housekeeping_check_failed": failed_in_apply == [
            "terraform_backup_file_and_plans_removed_from_repository"],
        "terraform_backup_file_equivalent_to_private_preapply_copy_and_git_ignored":
            not house["terraform_backup_file_present"] or (
                house.get("equivalent_to_private_preapply_copy") is True and house["git_ignored"]),
        "repository_free_of_saved_plans": not leftovers,
        "post_apply_plan_0_add_0_change_0_destroy": pcp.returncode == 0 and "No changes." in pcp.stdout and
        ana.returncode == 0 and bool(pa) and pa["result"] == "PASS" and
        pa["summary"]["adds"] == pa["summary"]["changes"] == pa["summary"]["destroys"] == 0 and not pa["drift"]["material"],
        "live_reconciliation_match": res_["classification"] == R.MATCH and not res_["differences"],
        "authorised_names_and_descriptions_live": names == {k: {"Name": v["Name"], "description": v["description"]}
                                                            for k, v in AUTHORISED.items()},
        "aws_project_counts_unchanged_since_18i": counts == i18["aws_counts_after"],
        "only_name_changed_since_18i_fixture": norm == fixture_normalised_fingerprints(),
        "out_of_scope_existing_unchanged_since_discover": fps["out_of_scope_existing_sha256"] ==
        disc["fingerprints"]["out_of_scope_existing_sha256"],
        "aws_default_unchanged_since_discover": fps["aws_default_sha256"] == disc["fingerprints"]["aws_default_sha256"],
        "ownership_classes_unchanged_since_discover": inv["counts"] == disc["inventory"]["counts"],
        "netbox_0_writes_changelog_unchanged": pr["netbox_write_requests"] == 0 and oc1 == oc0 ==
        i18["netbox_changelog_after"],
        "no_aws_write": pr["aws_write_calls_outside_terraform"] == 0 and not c.blocked,
        "private_state_backup_matches_live_state": sp["result"] == "PASS" and sp["hash_match"]}
    res = "PASS" if all(checks.values()) else "FAIL"
    out(f"Stage 18J-B0 verify | {stamp} | {res}")
    out(f"  housekeeping: {house}")
    out(f"  live reconciliation: {res_['classification']} ({len(res_['differences'])} differences); aws counts {counts}")
    for k, v in checks.items():
        out(f"  [{'PASS' if v else 'FAIL'}] {k}")
    ev = {"stage": "18J-B0", "mode": "verify", "generated_utc": stamp, "result": res, "checks": checks,
          "apply_evidence": ap_name, "apply_failed_checks": failed_in_apply, "discover_evidence": disc_name,
          "housekeeping": {**house,
                           "note": "terraform.tfstate.backup is written by Terraform from the re-serialised prior state; "
                                   "it equals the private pre-apply byte copy except for the order of check_results"},
          "post_apply_plan": {"detailed_exitcode": pcp.returncode, "evidence": pa_name,
                              "summary": pa and pa["summary"], "drift_material": pa and pa["drift"]["material"]},
          "reconciliation": summarise(res_), "names": names, "aws_counts": counts, "ownership_counts": inv["counts"],
          "fingerprints": {**fps, **norm}, "state_protection": {k: v for k, v in sp.items() if k != "note"},
          "read_only_proof": pr}
    write(f"18jb0-verify-{stamp}", ev, seen)
    return 0 if res == "PASS" else 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=["discover", "plan-check", "apply", "verify"])
    ap.add_argument("--profile", required=True, help="local credential_process profile (defined outside the repository)")
    ap.add_argument("--plan-sha256", help="apply: sha256 of the reviewed saved plan, from the plan-check evidence")
    a = ap.parse_args()
    stamp = stamp_now()
    if a.mode == "apply" and not a.plan_sha256:
        ap.error("apply needs --plan-sha256")
    return {"discover": mode_discover, "plan-check": mode_plan_check, "apply": mode_apply,
            "verify": mode_verify}[a.mode](a, stamp)


if __name__ == "__main__":
    sys.exit(main())
