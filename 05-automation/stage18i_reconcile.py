"""
Stage 18I - read-only three-way hybrid IPAM reconciliation engine (pure logic: no network, no file writes).

Authority model
    NetBox        = authoritative address INTENT: hybrid parent, governed AWS child, lifecycle metadata.
    Terraform     = declared infrastructure / MANAGEMENT state: which AWS objects are managed, with which attributes.
    AWS VPC IPAM  = live OBSERVED cloud state.
AWS is never the authority for private-DC intent, and Terraform state is never treated as a competing IPAM: Terraform
differences are management-record differences, while address authority is decided against NetBox.

Project classifications (exactly six; `reason` carries the internal sub-reason):
    MATCH                    NetBox child, Terraform structure and AWS structure agree (CIDR, region, tier, pool
                             relationships, metadata) and no unexpected allocation exists.
    MISSING_IN_AWS           NetBox (lifecycle provisioned) or Terraform expects an AWS object that is absent.
    MISSING_IN_NETBOX        project-governed AWS address space / structure has no authoritative NetBox reservation.
    OVERLAP                  project AWS space overlaps NetBox space not delegated to it, another governed allocation, or
                             an AWS resource that wraps governed space.
    METADATA_DRIFT           identity and CIDR topology are right, governed metadata differs (region, tier, tags,
                             netmask policy, pool relationship, lifecycle, Terraform management record, resource
                             naming policy).
    UNAUTHORIZED_ALLOCATION  something consumed governed address space without NetBox + Terraform approval.

MISSING_IN_NETBOX vs UNAUTHORIZED_ALLOCATION: the first is about governed STRUCTURE / address space that NetBox never
reserved (e.g. an extra pool CIDR); the second is about a CONSUMER (VPC / allocation) that appeared inside governed space
without approval. Unrelated AWS VPCs outside project scope are never classified; overlaps they have with NetBox space are
reported as out-of-scope observations only.

When several classes are present the overall classification is the first of PRECEDENCE (deterministic severity order:
OVERLAP > UNAUTHORIZED_ALLOCATION > MISSING_IN_NETBOX > MISSING_IN_AWS > METADATA_DRIFT > MATCH; an authority gap in
NetBox is ranked above a missing cloud object because it means cloud space exists without governance); every
difference is still listed with its own class and reason.
Detection only: auto_remediation is always False (detect first, authorise second, remediate separately).
"""
import copy
import hashlib
import ipaddress
import json

import hybrid_drift_policy as DP

MATCH = "MATCH"
MISSING_IN_AWS = "MISSING_IN_AWS"
MISSING_IN_NETBOX = "MISSING_IN_NETBOX"
OVERLAP = "OVERLAP"
METADATA_DRIFT = "METADATA_DRIFT"
UNAUTHORIZED_ALLOCATION = "UNAUTHORIZED_ALLOCATION"
CLASSES = (MATCH, MISSING_IN_AWS, MISSING_IN_NETBOX, OVERLAP, METADATA_DRIFT, UNAUTHORIZED_ALLOCATION)
PRECEDENCE = (OVERLAP, UNAUTHORIZED_ALLOCATION, MISSING_IN_NETBOX, MISSING_IN_AWS, METADATA_DRIFT)
CONTEXT_ONLY = "CONTEXT_ONLY_OUT_OF_PROJECT_SCOPE"
SUPPORTING_EVIDENCE = "SUPPORTING_EVIDENCE_ONLY"

RECOMMENDED_ACTION = {
    MATCH: "No action. Keep the read-only reconciliation in the operating routine.",
    MISSING_IN_AWS: "Confirm the NetBox lifecycle and the Terraform declaration, then re-plan; apply only an approved, "
                    "reviewed saved plan.",
    MISSING_IN_NETBOX: "Stop cloud allocation from this space. Decide via change control whether NetBox should reserve it "
                       "or the AWS space should be withdrawn; NetBox is never back-filled from AWS automatically.",
    OVERLAP: "Treat as an address conflict. Do not route or connect the overlapping space; resolve the allocation "
             "through NetBox-governed change control before any write.",
    METADATA_DRIFT: "Review Terraform declared metadata and approved NetBox intent before any write.",
    UNAUTHORIZED_ALLOCATION: "Identify the owner of the consumer, then either approve it (NetBox reservation + Terraform "
                             "declaration) or schedule its removal through change control. No automatic deletion.",
}

BLOCKED_BY_POLICY = "BLOCKED_BY_POLICY"


class PolicyBlocked(RuntimeError):
    """Raised when a write (or non-allowlisted) operation is attempted during read-only reconciliation."""

    def __init__(self, system, operation):
        super().__init__(f"{BLOCKED_BY_POLICY}: {system} {operation}")
        self.system, self.operation, self.outcome = system, operation, BLOCKED_BY_POLICY


# ---------------------------------------------------------------- read-only guards
NETBOX_ALLOWED_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
AWS_ALLOWED_SERVICES = frozenset({"ec2", "sts"})
AWS_ALLOWED_VERB_PREFIXES = ("describe-", "get-", "list-")
TERRAFORM_ALLOWED = frozenset({("show",), ("state", "list"), ("state", "show"), ("plan",), ("output",), ("version",),
                               ("validate",)})
TERRAFORM_FORBIDDEN_FLAGS = ("-destroy", "-auto-approve", "-replace", "-target")


def netbox_guard(method):
    if str(method).upper() not in NETBOX_ALLOWED_METHODS:
        raise PolicyBlocked("netbox", str(method).upper())
    return True


def aws_guard(service, verb):
    if service not in AWS_ALLOWED_SERVICES or not str(verb).startswith(AWS_ALLOWED_VERB_PREFIXES):
        raise PolicyBlocked("aws", f"{service} {verb}")
    return True


def terraform_guard(args):
    args = list(args)
    if not args:
        raise PolicyBlocked("terraform", "<empty>")
    key = tuple(args[:2]) if args[0] == "state" else (args[0],)
    if key not in TERRAFORM_ALLOWED or any(a.split("=")[0] in TERRAFORM_FORBIDDEN_FLAGS for a in args):
        raise PolicyBlocked("terraform", " ".join(args[:2]))
    return True


# ---------------------------------------------------------------- helpers
def fp(value):
    """Short, non-reversible fingerprint used instead of a cloud resource identifier."""
    return hashlib.sha256(str(value).encode()).hexdigest()[:12] if value else None


AWS_NO_LOCALE_SENTINELS = (None, "", "None")


def norm_locale(value):
    """The EC2 IPAM API reports a pool without a locale as the literal string "None"; the Terraform AWS provider stores that
    API value unchanged in the state. Both collectors normalise that sentinel - and only that sentinel - to null, so the two
    sources are compared in the same representation and a real locale (e.g. eu-west-2) is never hidden. Found in the first
    18I live capture, which stopped on METADATA_DRIFT top_level_pool.locale Terraform "None" vs AWS null."""
    return None if value in AWS_NO_LOCALE_SENTINELS else value


def snapshot_fingerprint(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(",", ":"), default=str).encode()).hexdigest()


def _n(c):
    return ipaddress.ip_network(c, strict=False)


def _overlaps(a, b):
    return _n(a).overlaps(_n(b))


def _inside(a, b):
    """a is equal to or inside b."""
    return _n(a).subnet_of(_n(b))


def _by_fp(items, ref):
    if not ref:
        return None
    return next((x for x in items if x.get("id_fp") == ref.get("id_fp")), None)


def _tags(obj):
    return {k: v for k, v in (obj.get("tags") or {}).items() if k != "Name"}


# ---------------------------------------------------------------- classifier
def classify(snap):
    """Classify a normalised, sanitised snapshot {policy, intent, netbox, terraform, aws}. Pure function."""
    pol, it, nb, tf, aw = snap["policy"], snap["intent"], snap["netbox"], snap["terraform"], snap["aws"]
    region = pol["region"]
    diffs = []
    seen = set()

    def d(cls, reason, **kw):
        key = (cls, reason, json.dumps(kw, sort_keys=True, default=str))
        if key not in seen:
            seen.add(key)
            diffs.append({"class": cls, "reason": reason, **kw})

    # ---- NetBox intent
    parent = nb.get("parent")
    parent_cidr = parent["prefix"] if parent else it.get("parent")
    children = nb.get("governed_children") or []
    child_cidrs = [c["prefix"] for c in children]
    nb_prefixes = nb.get("prefixes") or []
    nested = [p for p in nb_prefixes if p.get("role") == "hybrid" and p["prefix"] not in child_cidrs
              and any(_inside(p["prefix"], c) for c in child_cidrs)]
    nested_cidrs = {p["prefix"] for p in nested}
    # NetBox space NOT delegated to this AWS IPAM: everything except containers of the hybrid parent (aggregates), the
    # governed children and the authorised nested hybrid reservations inside them.
    other = [p for p in nb_prefixes
             if not (parent_cidr and _inside(parent_cidr, p["prefix"]))
             and p["prefix"] not in child_cidrs and p["prefix"] not in nested_cidrs]

    # ---- Terraform management record
    tfm = (tf.get("managed") or {}) if tf.get("state_present") else {}
    t_ipam = tfm.get("aws_vpc_ipam.hybrid")
    t_top, t_reg = tfm.get("aws_vpc_ipam_pool.top_level"), tfm.get("aws_vpc_ipam_pool.regional")
    t_top_cidr, t_reg_cidr = tfm.get("aws_vpc_ipam_pool_cidr.top_level"), tfm.get("aws_vpc_ipam_pool_cidr.regional")
    tf_consumers = {t["cidr"] for t in tfm.values() if t.get("type") == "aws_vpc" and t.get("cidr")}

    # ---- AWS observed structure (identity correlated with Terraform by fingerprint, else structural)
    ipams = [i for i in aw.get("ipams", []) if i.get("project")]
    pools = aw.get("pools") or []
    ipam = _by_fp(ipams, t_ipam) or (ipams[0] if len(ipams) == 1 else None)
    roots = [p for p in pools if not p.get("source_fp") and not p.get("locale")]
    top = _by_fp(pools, t_top) or (roots[0] if len(roots) == 1 else None)
    regs = [p for p in pools if top and p.get("source_fp") == top["id_fp"] and p.get("locale")]
    reg = _by_fp(pools, t_reg) or (regs[0] if len(regs) == 1 else None)
    scope = next((s for s in aw.get("scopes", []) if ipam and s.get("id_fp") == ipam.get("private_scope_fp")), None)
    aws_present = bool(ipams or pools)
    pool_by_fp = {p["id_fp"]: p for p in pools}

    def lineage(p):
        out, cur = set(), p
        while cur and cur.get("source_fp") and cur["source_fp"] not in out:
            out.add(cur["source_fp"])
            cur = pool_by_fp.get(cur["source_fp"])
        return out

    # ---- MISSING_IN_AWS (NetBox lifecycle says provisioned, or Terraform declares it)
    expect_aws = any(c.get("aws_sync_state") == "synced" or c.get("terraform_managed") is True for c in children)
    if expect_aws:
        if not ipam:
            d(MISSING_IN_AWS, "ipam_missing")
        elif not scope or scope.get("type") != "private":
            d(MISSING_IN_AWS, "private_scope_missing")
        if not top:
            d(MISSING_IN_AWS, "top_pool_missing")
        if not reg:
            d(MISSING_IN_AWS, "regional_pool_missing")
        for c in children:
            if c.get("aws_sync_state") == "synced" and (not top or c["prefix"] not in top.get("provisioned_cidrs", [])):
                d(MISSING_IN_AWS, "expected_cidr_not_provisioned", netbox=c["prefix"],
                  aws=sorted(top.get("provisioned_cidrs", [])) if top else None)
        if reg and not reg.get("provisioned_cidrs"):
            d(MISSING_IN_AWS, "regional_pool_cidr_missing")
    for addr, t in sorted(tfm.items()):
        pool_like = {"aws_vpc_ipam": aw.get("ipams", []), "aws_vpc_ipam_pool": pools}.get(t.get("type"))
        if pool_like is not None and not any(x.get("id_fp") == t.get("id_fp") for x in pool_like):
            d(MISSING_IN_AWS, "terraform_declared_object_absent_in_aws", terraform=addr)

    # ---- MISSING_IN_NETBOX / OVERLAP for project pool CIDRs
    if not parent and aws_present:
        d(MISSING_IN_NETBOX, "netbox_hybrid_parent_missing", intent=it.get("parent"))
    project_space = [(c, p) for p in pools for c in p.get("provisioned_cidrs", [])]
    for c, p in project_space:
        hits = [o for o in other if _overlaps(c, o["prefix"])]
        for o in hits:
            d(OVERLAP, "aws_project_space_overlaps_netbox", aws=c, netbox=o["prefix"], netbox_role=o.get("role"),
              netbox_status=o.get("status"))
        if not hits and not any(_inside(c, ch) for ch in child_cidrs):
            d(MISSING_IN_NETBOX, "aws_pool_cidr_without_netbox_reservation", aws=c,
              parent_reserved_in_netbox=bool(parent and _inside(c, parent["prefix"])))
    for i, (c1, p1) in enumerate(project_space):
        for c2, p2 in project_space[i + 1:]:
            related = p1["id_fp"] == p2["id_fp"] or p1["id_fp"] in lineage(p2) or p2["id_fp"] in lineage(p1)
            if not related and _overlaps(c1, c2):
                d(OVERLAP, "governed_pool_cidrs_overlap", aws=sorted([c1, c2]))

    # ---- allocations inside governed pools
    authorised_allocs, alloc_resource_fps = [], set()
    for p in pools:
        allocs = p.get("allocations", [])
        for a in allocs:
            alloc_resource_fps.add(a.get("resource_fp"))
            if a.get("resource_type") == "ipam-pool":
                child_pool = pool_by_fp.get(a.get("resource_fp"))
                # structural = the governed regional pool sourcing its CIDR from the governed top-level pool (design
                # from NetBox intent); whether Terraform manages it is a management question (METADATA_DRIFT below)
                structural = child_pool is not None and child_pool is reg and top is not None and p is top
                if not structural:
                    d(UNAUTHORIZED_ALLOCATION, "unknown_pool_consuming_governed_pool", aws=a.get("cidr"))
                continue
            sub = []
            if a.get("cidr") not in nested_cidrs:
                sub.append("not_reserved_in_netbox")
            if a.get("cidr") not in tf_consumers:
                sub.append("not_declared_in_terraform")
            if _n(a["cidr"]).prefixlen != pol["vpc_allocation_netmask"]:
                sub.append("outside_allocation_netmask_policy")
            if sub:
                d(UNAUTHORIZED_ALLOCATION, "allocation_not_authorised", aws=a.get("cidr"),
                  resource_type=a.get("resource_type"), sub_reasons=sub)
            else:
                authorised_allocs.append(a.get("cidr"))
        for i, a1 in enumerate(allocs):
            for a2 in allocs[i + 1:]:
                if _overlaps(a1["cidr"], a2["cidr"]):
                    d(OVERLAP, "governed_allocations_overlap", aws=sorted([a1["cidr"], a2["cidr"]]))

    # ---- observed consumers (VPCs) and AWS-native resource status
    governed = child_cidrs + [c for c, _ in project_space]
    native = {}
    for r in aw.get("resource_cidrs", []):
        native.setdefault((r.get("vpc_fp") or r.get("resource_fp"), r["cidr"]), r)
    consumers = []
    for v in aw.get("vpcs", []):
        for c in v.get("cidrs", []):
            consumers.append({"cidr": c, "fp": v.get("id_fp"), "project_tagged": v.get("project_tagged"),
                              "is_default": v.get("is_default"), "native": native.get((v.get("id_fp"), c))})
    known = {(x["fp"], x["cidr"]) for x in consumers}
    for (k, c), r in native.items():
        if r.get("resource_type") == "vpc" and (k, c) not in known:
            consumers.append({"cidr": c, "fp": k, "project_tagged": r.get("project_tagged"), "is_default": None,
                              "native": r})
    observations, native_map = [], []
    for x in consumers:
        c = x["cidr"]
        from_pool = x["fp"] in alloc_resource_fps
        contains = any(_inside(g, c) and _n(g) != _n(c) for g in governed)
        in_governed = any(_inside(c, g) for g in governed)
        in_parent = bool(parent_cidr) and _overlaps(c, parent_cidr)
        in_scope = from_pool or contains or in_governed or in_parent   # intersects governed address scope
        if not from_pool:
            if contains or (in_parent and not in_governed and _inside(parent_cidr, c)):
                d(OVERLAP, "aws_resource_contains_governed_space", aws=c)
            elif in_governed:
                d(UNAUTHORIZED_ALLOCATION, "unmanaged_consumer_in_governed_space", aws=c)
            elif in_parent:
                d(UNAUTHORIZED_ALLOCATION, "consumer_in_undelegated_hybrid_space", aws=c, netbox=parent_cidr)
            elif x["project_tagged"]:
                hits = [o["prefix"] for o in other if _overlaps(c, o["prefix"])]
                if hits:
                    d(OVERLAP, "project_resource_overlaps_netbox", aws=c, netbox=hits)
                else:
                    d(MISSING_IN_NETBOX, "project_tagged_resource_without_netbox_reservation", aws=c)
            else:
                hits = sorted(o["prefix"] for o in other if _overlaps(c, o["prefix"]))
                observations.append({"aws_cidr": c, "is_default_vpc": x["is_default"], "project_tagged": False,
                                     "overlapping_netbox_space": hits, "classified": False,
                                     "note": "unrelated AWS VPC outside project scope; not classified. "
                                             + ("Overlaps NetBox space: it must not be connected to the private DC "
                                                "(VPN / Direct Connect) without re-addressing." if hits else
                                                "No overlap with NetBox space.")})
        r = x["native"]
        if r:
            mapped = map_native_status(r, in_scope, x["cidr"] in authorised_allocs, consumer=True)
            native_map.append({"cidr": c, "resource_type": r.get("resource_type"),
                               "management_state": r.get("management_state"),
                               "compliance_status": r.get("compliance_status"),
                               "overlap_status": r.get("overlap_status"), "in_project_scope": in_scope,
                               "project_mapping": mapped})
            # UNAUTHORIZED_ALLOCATION from AWS 'unmanaged' / 'noncompliant' is already decided by the address rules above
            # (every in-scope consumer is classified there); AWS-native overlap and authorised-but-noncompliant add evidence.
            if mapped == OVERLAP:
                d(OVERLAP, "aws_ipam_native_overlapping", aws=c)
            elif mapped == METADATA_DRIFT:
                d(METADATA_DRIFT, "aws_ipam_native_noncompliant", aws=c)
    for r in aw.get("resource_cidrs", []):
        if r.get("resource_type") == "vpc":
            continue
        c = r["cidr"]
        in_scope = any(_overlaps(c, g) for g in governed) or (bool(parent_cidr) and _overlaps(c, parent_cidr))
        mapped = map_native_status(r, in_scope, False, consumer=False)
        native_map.append({"cidr": c, "resource_type": r.get("resource_type"), "management_state": r.get("management_state"),
                           "compliance_status": r.get("compliance_status"), "overlap_status": r.get("overlap_status"),
                           "in_project_scope": in_scope, "project_mapping": mapped})
        if mapped == OVERLAP:
            d(OVERLAP, "aws_ipam_native_overlapping", aws=c)
        elif mapped == METADATA_DRIFT:
            d(METADATA_DRIFT, "aws_ipam_native_noncompliant", aws=c)

    # ---- METADATA_DRIFT: AWS observed metadata vs policy / NetBox intent
    def tags_check(obj, role):
        got, want = _tags(obj), pol["expected_tags"]
        if got != want:
            d(METADATA_DRIFT, "project_tags", object=role,
              missing=sorted(set(want) - set(got)), unexpected=sorted(set(got) - set(want)),
              changed=sorted(k for k in set(want) & set(got) if want[k] != got[k]))

    # Stage 18J-B0: the resource Name tag is modelled apart from the generic governance tags (which `_tags` compares
    # without Name). A Name is checked only against the naming policy the snapshot declares (policy.expected_names);
    # a snapshot without a naming policy (the Stage 18I fixture) is unaffected. AWS identities stay sha256 fingerprints
    # and are never part of the naming policy.
    def name_check(obj, role):
        want = (pol.get("expected_names") or {}).get(role)
        if want is not None and (obj.get("tags") or {}).get("Name") != want:
            d(METADATA_DRIFT, "resource_name", object=role, aws=(obj.get("tags") or {}).get("Name"), policy=want)
    if ipam:
        if ipam.get("tier") != pol["tier"]:
            d(METADATA_DRIFT, "tier", aws=ipam.get("tier"), policy=pol["tier"])
        if ipam.get("home_region") != region or sorted(ipam.get("operating_regions") or []) != [region]:
            d(METADATA_DRIFT, "ipam_region", aws=[ipam.get("home_region"), ipam.get("operating_regions")], intent=region)
        tags_check(ipam, "ipam")
        name_check(ipam, "ipam")
    if top:
        if top.get("locale"):
            d(METADATA_DRIFT, "top_pool_locale", aws=top.get("locale"))
        tags_check(top, "top_level_pool")
        name_check(top, "top_level_pool")
    if reg:
        if reg.get("locale") != region:
            d(METADATA_DRIFT, "regional_pool_region", aws=reg.get("locale"), intent=region)
        if top and reg.get("source_fp") != top["id_fp"]:
            d(METADATA_DRIFT, "pool_relationship", detail="regional pool is not sourced from the governed top-level pool")
        if reg.get("allocation_default_netmask") != pol["vpc_allocation_netmask"]:
            d(METADATA_DRIFT, "allocation_netmask_policy", aws=reg.get("allocation_default_netmask"),
              policy=pol["vpc_allocation_netmask"])
        tags_check(reg, "regional_pool")
        name_check(reg, "regional_pool")
    for extra in [p for p in pools if p is not top and p is not reg and not any(
            t and t.get("id_fp") == p["id_fp"] for t in (t_top, t_reg))]:
        d(METADATA_DRIFT, "aws_structure_not_in_terraform_state", object="ipam_pool", aws=extra.get("provisioned_cidrs"))

    # ---- NetBox governance metadata of the governed child (status, environment, ownership, change lineage)
    for c in children:
        if c.get("status") != "reserved":
            d(METADATA_DRIFT, "netbox_child_status", netbox=c.get("status"), policy="reserved")
        if pol.get("environment") and c.get("environment") != pol["environment"]:
            d(METADATA_DRIFT, "netbox_environment", netbox=c.get("environment"), policy=pol["environment"])
        if parent and c.get("owner") != parent.get("owner"):
            d(METADATA_DRIFT, "netbox_ownership", netbox=c.get("owner"), parent=parent.get("owner"))
        if pol.get("change_lineage") and c.get("change_ticket") not in pol["change_lineage"]:
            d(METADATA_DRIFT, "netbox_change_lineage", netbox=c.get("change_ticket"))

    # ---- pool scope and allocation rules (AWS observed and Terraform declared)
    if ipam:
        for role, pl in (("top_level_pool", top), ("regional_pool", reg)):
            if pl and pl.get("scope_fp") != ipam.get("private_scope_fp"):
                d(METADATA_DRIFT, "pool_scope", object=role, detail="pool is not in the IPAM private default scope")
    if t_ipam:
        for role, pl in (("top_level_pool", t_top), ("regional_pool", t_reg)):
            if pl and pl.get("scope_fp") != t_ipam.get("private_scope_fp"):
                d(METADATA_DRIFT, "pool_scope", object=role, detail="Terraform pool not declared in the private scope")
    for role, pl in (("regional_pool", reg), ("regional_pool_terraform", t_reg)):
        if pl and "allocation_min_netmask" in pl and (pl.get("allocation_min_netmask"), pl.get("allocation_max_netmask")) != \
                (pol["vpc_allocation_netmask"], pol.get("allocation_max_netmask", 28)):
            d(METADATA_DRIFT, "allocation_netmask_policy", object=role,
              aws=[pl.get("allocation_min_netmask"), pl.get("allocation_max_netmask")],
              policy=[pol["vpc_allocation_netmask"], pol.get("allocation_max_netmask", 28)])

    # ---- lifecycle metadata (NetBox) and intent contract
    want_state = {"synced": "provisioned", "pending": "not_provisioned", None: "not_provisioned"}
    for c in children:
        if aws_present and c.get("aws_sync_state") != "synced":
            d(METADATA_DRIFT, "unexpected_lifecycle_state", netbox=c.get("aws_sync_state"), aws="provisioned")
        if bool(tfm) != (c.get("terraform_managed") is True):
            d(METADATA_DRIFT, "terraform_managed_flag", netbox=c.get("terraform_managed"), terraform=bool(tfm))
        if c["prefix"] == it.get("child") and want_state.get(c.get("aws_sync_state"), "drift") != it.get("aws_state"):
            d(METADATA_DRIFT, "intent_contract_stale", attribute="aws_state", intent=it.get("aws_state"),
              netbox=c.get("aws_sync_state"))
    if it.get("child") and it.get("child") not in child_cidrs:
        d(METADATA_DRIFT, "intent_contract_stale", attribute="child", intent=it.get("child"), netbox=child_cidrs)
    if it.get("region") != region:
        d(METADATA_DRIFT, "intent_region", intent=it.get("region"), policy=region)

    # ---- METADATA_DRIFT: Terraform management record vs AWS observed
    if aws_present and not tfm:
        d(METADATA_DRIFT, "aws_structure_not_in_terraform_state", object="all", detail="no Terraform-managed state")
    cmp_attrs = {"ipam": ("tier", "operating_regions", "private_scope_fp"),
                 "pool": ("locale", "source_fp", "scope_fp", "allocation_default_netmask", "allocation_min_netmask",
                          "allocation_max_netmask", "address_family", "allocation_resource_tags")}
    for role, t, a, kind in (("ipam", t_ipam, ipam, "ipam"), ("top_level_pool", t_top, top, "pool"),
                             ("regional_pool", t_reg, reg, "pool")):
        if a and tfm and not t:
            d(METADATA_DRIFT, "aws_structure_not_in_terraform_state", object=role)
        if t and a:
            if t.get("id_fp") != a.get("id_fp"):
                d(METADATA_DRIFT, "terraform_identity_mismatch", object=role)
            for k in cmp_attrs[kind]:
                tv, av = t.get(k), a.get(k)
                if k == "operating_regions":
                    tv, av = sorted(tv or []), sorted(av or [])
                if not DP.semantically_equal(k, tv, av):
                    d(METADATA_DRIFT, "terraform_state_differs_from_aws", object=role, attribute=k, terraform=tv, aws=av)
            if not DP.semantically_equal("tags_all", t.get("tags_all"), a.get("tags")):
                d(METADATA_DRIFT, "terraform_state_differs_from_aws", object=role, attribute="tags_all")
    for role, t, a in (("top_level_pool", t_top_cidr, top), ("regional_pool", t_reg_cidr, reg)):
        if t and a and [t.get("cidr")] != sorted(a.get("provisioned_cidrs", [])):
            d(METADATA_DRIFT, "terraform_state_differs_from_aws", object=role, attribute="cidr",
              terraform=t.get("cidr"), aws=a.get("provisioned_cidrs"))
    if t_top_cidr and children and t_top_cidr.get("cidr") not in child_cidrs:
        d(METADATA_DRIFT, "terraform_cidr_differs_from_netbox_intent", terraform=t_top_cidr.get("cidr"), netbox=child_cidrs)

    present = {x["class"] for x in diffs}
    overall = next((c for c in PRECEDENCE if c in present), MATCH)
    return {
        "classification": overall,
        "classes_present": sorted(present),
        "differences": diffs,
        "safe_to_continue": overall == MATCH,
        "auto_remediation": False,
        "recommended_action": RECOMMENDED_ACTION[overall],
        "aws_native_status": native_map,
        "out_of_scope_observations": observations,
        "matrix": matrix(snap, ipam, scope, top, reg, t_ipam, t_top, t_reg, t_top_cidr, t_reg_cidr, children, diffs),
    }


def map_native_status(r, in_scope, authorised, consumer=True):
    """Map an AWS IPAM resource status (compliance / overlap) to the project vocabulary. AWS status is context only."""
    if not in_scope:
        return CONTEXT_ONLY
    if r.get("overlap_status") == "overlapping":
        return OVERLAP
    cs = r.get("compliance_status")
    if cs == "unmanaged":
        return UNAUTHORIZED_ALLOCATION
    if cs == "noncompliant":
        return UNAUTHORIZED_ALLOCATION if consumer and not authorised else METADATA_DRIFT
    return SUPPORTING_EVIDENCE   # compliant / ignored: supports MATCH but is never sufficient by itself


def matrix(snap, ipam, scope, top, reg, t_ipam, t_top, t_reg, t_top_cidr, t_reg_cidr, children, diffs):
    """Attribute-level NetBox | Terraform | AWS table (reported in evidence and in the architecture document)."""
    nb, it, pol = snap["netbox"], snap["intent"], snap["policy"]
    by = {}
    for x in diffs:
        by.setdefault(x["reason"], x["class"])

    def res(*reasons):
        hit = [by[r] for r in reasons if r in by]
        return next((c for c in PRECEDENCE if c in hit), MATCH)
    c0 = children[0] if children else {}
    allocs = [a["cidr"] for p in snap["aws"].get("pools", []) for a in p.get("allocations", [])
              if a.get("resource_type") != "ipam-pool"]
    return [
        {"attribute": "parent space", "netbox": (nb.get("parent") or {}).get("prefix"), "terraform": it.get("parent"),
         "aws": "never delegated", "result": res("netbox_hybrid_parent_missing")},
        {"attribute": "AWS child", "netbox": c0.get("prefix"), "terraform": (t_top_cidr or {}).get("cidr"),
         "aws": (top or {}).get("provisioned_cidrs"),
         "result": res("aws_pool_cidr_without_netbox_reservation", "expected_cidr_not_provisioned",
                       "aws_project_space_overlaps_netbox", "terraform_cidr_differs_from_netbox_intent")},
        {"attribute": "region", "netbox": it.get("region"), "terraform": (t_reg or {}).get("locale"),
         "aws": [(ipam or {}).get("home_region"), (reg or {}).get("locale")],
         "result": res("ipam_region", "regional_pool_region", "intent_region")},
        {"attribute": "tier", "netbox": f"policy: {pol['tier']}", "terraform": (t_ipam or {}).get("tier"),
         "aws": (ipam or {}).get("tier"), "result": res("tier", "ipam_missing")},
        {"attribute": "scope", "netbox": "private", "terraform": "private default scope" if t_ipam else None,
         "aws": (scope or {}).get("type"), "result": res("private_scope_missing")},
        {"attribute": "top pool", "netbox": c0.get("prefix"), "terraform": (t_top_cidr or {}).get("cidr"),
         "aws": (top or {}).get("provisioned_cidrs"), "result": res("top_pool_missing", "top_pool_locale")},
        {"attribute": "regional pool", "netbox": f"{c0.get('prefix')} in {it.get('region')}",
         "terraform": (t_reg_cidr or {}).get("cidr"), "aws": (reg or {}).get("provisioned_cidrs"),
         "result": res("regional_pool_missing", "regional_pool_cidr_missing", "pool_relationship")},
        {"attribute": "allocation policy", "netbox": f"/{pol['vpc_allocation_netmask']} per VPC",
         "terraform": (t_reg or {}).get("allocation_default_netmask"), "aws": (reg or {}).get("allocation_default_netmask"),
         "result": res("allocation_netmask_policy")},
        {"attribute": "lifecycle / sync state", "netbox": [c0.get("aws_sync_state"), c0.get("terraform_managed")],
         "terraform": "managed" if t_ipam else "not managed", "aws": "provisioned" if ipam else "absent",
         "result": res("unexpected_lifecycle_state", "terraform_managed_flag", "intent_contract_stale")},
        {"attribute": "unexpected allocation", "netbox": "none approved", "terraform": "none declared",
         "aws": allocs or "none",
         "result": res("allocation_not_authorised", "unmanaged_consumer_in_governed_space",
                       "consumer_in_undelegated_hybrid_space", "unknown_pool_consuming_governed_pool")},
    ]


# ---------------------------------------------------------------- offline fixture scenarios (deterministic mutations)
def _pool(s, fpv):
    return next(p for p in s["aws"]["pools"] if p["id_fp"] == fpv)


def _tf(s, addr):
    return s["terraform"]["managed"][addr]


def _reg(s):
    return _pool(s, _tf(s, "aws_vpc_ipam_pool.regional")["id_fp"])


def _top(s):
    return _pool(s, _tf(s, "aws_vpc_ipam_pool.top_level")["id_fp"])


def _vpc(cidr, tag, project=False, default=False):
    return {"id_fp": fp(f"fixture-{tag}"), "cidrs": [cidr], "is_default": default, "project_tagged": project}


def _res(cidr, tag, mgmt, comp, ovl):
    return {"cidr": cidr, "resource_type": "vpc", "resource_fp": fp(f"fixture-{tag}"), "vpc_fp": fp(f"fixture-{tag}"),
            "management_state": mgmt, "compliance_status": comp, "overlap_status": ovl, "project_tagged": False}


def m_r02(s):
    reg = _reg(s)
    s["aws"]["pools"] = [p for p in s["aws"]["pools"] if p is not reg]
    top = _top(s)
    top["allocations"] = [a for a in top["allocations"] if a.get("resource_fp") != reg["id_fp"]]


def m_r03(s):
    child = s["intent"]["child"]
    s["netbox"]["governed_children"] = []
    s["netbox"]["prefixes"] = [p for p in s["netbox"]["prefixes"] if p["prefix"] != child]


def m_r04(s):
    s["aws"]["vpcs"].append(_vpc("10.100.0.0/16", "r04-wrapping-vpc"))
    s["aws"]["resource_cidrs"].append(_res("10.100.0.0/16", "r04-wrapping-vpc", "unmanaged", "unmanaged", "nonoverlapping"))


def m_r05(s):
    reg = _reg(s)
    reg["tags"] = {**reg["tags"], "Environment": "production", "SourceOfTruth": "aws"}
    reg["allocation_default_netmask"] = 26


def m_r06(s):
    reg = _reg(s)
    reg["allocations"].append({"cidr": "10.100.3.0/24", "resource_type": "vpc", "resource_fp": fp("fixture-r06-vpc"),
                               "resource_region": s["policy"]["region"]})
    s["aws"]["vpcs"].append(_vpc("10.100.3.0/24", "r06-vpc"))
    s["aws"]["resource_cidrs"].append(_res("10.100.3.0/24", "r06-vpc", "managed", "compliant", "nonoverlapping"))


def b_unrelated_vpc(s):
    if not any("10.10.0.0/16" in v["cidrs"] for v in s["aws"]["vpcs"]):
        s["aws"]["vpcs"].append(_vpc("10.10.0.0/16", "b01-unrelated"))


def b_default_vpc(s):
    if not any("172.31.0.0/16" in v["cidrs"] for v in s["aws"]["vpcs"]):
        s["aws"]["vpcs"].append(_vpc("172.31.0.0/16", "b02-default", default=True))


def b_null_empty(s):
    _tf(s, "aws_vpc_ipam_pool.regional")["allocation_resource_tags"] = None
    _reg(s)["allocation_resource_tags"] = {}
    _tf(s, "aws_vpc_ipam_pool.top_level")["allocation_resource_tags"] = {}
    _top(s)["allocation_resource_tags"] = None


def b_wrong_region(s):
    _reg(s)["locale"] = "eu-west-2"


def b_unmanaged_24(s):
    s["aws"]["vpcs"].append(_vpc("10.100.5.0/24", "b05-unmanaged"))
    s["aws"]["resource_cidrs"].append(_res("10.100.5.0/24", "b05-unmanaged", "unmanaged", "unmanaged", "nonoverlapping"))


def b_netbox_private_in_child(s):
    s["netbox"]["prefixes"].append({"prefix": "10.100.4.0/24", "role": "compute", "status": "active"})


def b_pool_on_netbox_oob(s):
    s["aws"]["pools"].append({"id_fp": fp("fixture-b07-pool"), "ipam_fp": _top(s)["ipam_fp"],
                              "scope_fp": _top(s)["scope_fp"], "source_fp": None, "locale": None,
                              "address_family": "ipv4", "state": "create-complete", "allocation_default_netmask": None,
                              "allocation_resource_tags": {}, "tags": dict(_top(s)["tags"]),
                              "provisioned_cidrs": ["10.10.10.0/24"], "allocations": []})


def b_pre_provisioning(s):
    for c in s["netbox"]["governed_children"]:
        c.update({"aws_sync_state": "pending", "terraform_managed": False})
    s["intent"]["aws_state"] = "not_provisioned"
    s["terraform"] = {"state_present": False, "managed": {}}
    s["aws"].update({"ipams": [], "scopes": [], "pools": []})


def b_out_of_scope_overlapping(s):
    s["aws"]["vpcs"] += [_vpc("172.20.0.0/16", "b09-a"), _vpc("172.20.0.0/16", "b09-b")]
    s["aws"]["resource_cidrs"] += [_res("172.20.0.0/16", "b09-a", "unmanaged", "unmanaged", "overlapping"),
                                   _res("172.20.0.0/16", "b09-b", "unmanaged", "unmanaged", "overlapping")]


def b_tf_missing_regional(s):
    for k in ("aws_vpc_ipam_pool.regional", "aws_vpc_ipam_pool_cidr.regional"):
        s["terraform"]["managed"].pop(k, None)


def b_allowlisted_real_value(s):
    _reg(s)["allocation_resource_tags"] = {"x": "y"}


def b_wrong_tier(s):
    next(i for i in s["aws"]["ipams"] if i.get("project"))["tier"] = "free"


def b_unauthorised_plus_drift(s):
    m_r06(s)
    b_wrong_region(s)


def b_lifecycle_pending(s):
    for c in s["netbox"]["governed_children"]:
        c["aws_sync_state"] = "pending"


SCENARIOS = [
    ("R01", MATCH, None, "live sanitised baseline, unchanged", None),
    ("R02", MISSING_IN_AWS, "regional_pool_missing", "expected regional pool removed from AWS", m_r02),
    ("R03", MISSING_IN_NETBOX, "aws_pool_cidr_without_netbox_reservation",
     "NetBox governed child removed (fixture only)", m_r03),
    ("R04", OVERLAP, "aws_resource_contains_governed_space",
     "unmanaged AWS VPC 10.100.0.0/16 wraps the governed child", m_r04),
    ("R05", METADATA_DRIFT, "project_tags", "regional pool tags Environment/SourceOfTruth and netmask policy changed",
     m_r05),
    ("R06", UNAUTHORIZED_ALLOCATION, "allocation_not_authorised",
     "unknown /24 VPC allocated from the governed regional pool (AWS reports it compliant)", m_r06),
]

BOUNDARY = [
    ("B01", MATCH, None, "unrelated existing AWS VPC 10.10.0.0/16 is not MISSING_IN_NETBOX (out-of-scope observation)",
     b_unrelated_vpc),
    ("B02", MATCH, None, "default AWS VPC 172.31.0.0/16 is not MISSING_IN_NETBOX", b_default_vpc),
    ("B03", MATCH, None, "provider null/{} on allowlisted empty-map attributes is not METADATA_DRIFT", b_null_empty),
    ("B04", METADATA_DRIFT, "regional_pool_region", "same CIDR, wrong region", b_wrong_region),
    ("B05", UNAUTHORIZED_ALLOCATION, "unmanaged_consumer_in_governed_space",
     "unexpected /24 VPC inside the governed pool space, not allocated through IPAM", b_unmanaged_24),
    ("B06", OVERLAP, "aws_project_space_overlaps_netbox",
     "NetBox private (compute) prefix inside the governed child that AWS provisions", b_netbox_private_in_child),
    ("B07", OVERLAP, "aws_project_space_overlaps_netbox",
     "extra project pool CIDR on NetBox OOB management space 10.10.10.0/24", b_pool_on_netbox_oob),
    ("B08", MATCH, None, "reservation-only lifecycle (pending, nothing in AWS or Terraform) is not MISSING_IN_AWS",
     b_pre_provisioning),
    ("B09", MATCH, None, "AWS-native 'overlapping' between two out-of-scope VPCs is context only", b_out_of_scope_overlapping),
    ("B10", METADATA_DRIFT, "aws_structure_not_in_terraform_state",
     "regional pool exists in AWS but not in Terraform state (management drift, not MISSING_IN_AWS)", b_tf_missing_regional),
    ("B11", METADATA_DRIFT, "terraform_state_differs_from_aws",
     "allowlisted attribute with a real value ({'x':'y'} vs empty) stays material", b_allowlisted_real_value),
    ("B12", METADATA_DRIFT, "unexpected_lifecycle_state", "NetBox lifecycle pending while AWS is provisioned",
     b_lifecycle_pending),
    ("B13", METADATA_DRIFT, "tier", "same CIDR, wrong IPAM tier", b_wrong_tier),
    ("B14", UNAUTHORIZED_ALLOCATION, "allocation_not_authorised",
     "precedence: unauthorised /24 allocation AND wrong region in one fixture -> UNAUTHORIZED_ALLOCATION",
     b_unauthorised_plus_drift),
]


def run_case(base, case):
    cid, expected, reason, desc, mutate = case
    s = copy.deepcopy(base)
    if mutate:
        mutate(s)
    r = classify(s)
    reasons = sorted({x["reason"] for x in r["differences"]})
    ok = r["classification"] == expected and (reason is None or reason in reasons) and \
        (expected != MATCH or not r["differences"])
    return {"id": cid, "description": desc, "expected": expected, "actual": r["classification"],
            "expected_reason": reason, "reasons": reasons, "result": "PASS" if ok else "FAIL",
            "auto_remediation": r["auto_remediation"], "recommended_action": r["recommended_action"],
            "out_of_scope_observations": len(r["out_of_scope_observations"])}
