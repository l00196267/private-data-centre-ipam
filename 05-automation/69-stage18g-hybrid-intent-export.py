"""
Stage 18G - READ-ONLY NetBox -> Terraform hybrid address-intent export (the controlled contract boundary).

    NetBox Source of Truth --(GET only)--> validation (fail closed) --> terraform/intent/hybrid-ipam-intent.json --> Terraform

* HTTP guard: the NetBox session refuses every method except GET / HEAD / OPTIONS.
* Policy: 05-automation/config/stage18g-hybrid-intent.yaml (parent found by governed role; NO CIDR is hard-coded).
* Child selection (18G-4): the AWS child is NOT the whole hybrid parent. It is the lowest-addressed aligned /prefix_length
  inside the parent that overlaps no NetBox prefix, IP range or IP address in ANY VRF (the parent itself and its supernets
  excepted). Deterministic: same NetBox state + same policy -> byte-identical intent file.
* Stage 18H-A (reservation mode): once NetBox holds the approved child reservation (role hybrid, global table, inside the
  parent, custom field change_ticket = policy change_reference) the exporter exports THAT reservation instead of a candidate,
  re-validates it (status reserved, aligned, policy length, environment, overlap-free in every VRF, equal to what the
  selection policy would choose) and records netbox_state=reserved. Lifecycle: NetBox reservation -> intent -> Terraform -> AWS.
* Fail closed: if any check fails the intent file is NOT written (and --check exits non-zero).
* The intent file has no timestamp (determinism); run metadata goes to the evidence file.

Usage:
  python 69-stage18g-hybrid-intent-export.py            # validate + write intent + evidence
  python 69-stage18g-hybrid-intent-export.py --check    # validate + compare with committed intent, write nothing but evidence
"""

import argparse
import hashlib
import ipaddress
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parent
POLICY_FILE = HERE / "config" / "stage18g-hybrid-intent.yaml"
INTENT_FILE = PROJECT / "terraform" / "intent" / "hybrid-ipam-intent.json"
RAW = PROJECT / "07-testing" / "raw" / "stage18g"
LOGS = PROJECT / "08-evidence" / "logs" / "stage18g"
CONTRACT = "hybrid-ipam-intent/v1"
# NetBox custom field aws_sync_state -> contract aws_state (no reservation yet -> not_provisioned)
AWS_STATE = {None: "not_provisioned", "pending": "not_provisioned", "synced": "provisioned", "drift": "drift", "error": "error"}


# ===================================================================== pure logic (offline-testable)
def _net(s):
    return ipaddress.ip_network(s, strict=False)


def _iface_net(addr):
    return ipaddress.ip_interface(addr).network


def _range_nets(start, end):
    a, b = ipaddress.ip_interface(start).ip, ipaddress.ip_interface(end).ip
    return list(ipaddress.summarize_address_range(a, b))


def _slug(x):
    return (x or {}).get("slug") if isinstance(x, dict) else None


def _cfv(obj, k):
    v = (obj.get("custom_fields") or {}).get(k)
    return v.get("value") if isinstance(v, dict) else v


def state_fingerprint(prefixes, ranges, ips):
    """sha256 over the canonical, order-independent address state that the selection depends on."""
    rows = sorted([("prefix", (p.get("vrf") or {}).get("name") or "", p["prefix"], p["status"]["value"], _slug(p.get("role")) or "")
                   for p in prefixes] +
                  [("range", (r.get("vrf") or {}).get("name") or "", r["start_address"], r["end_address"], r["status"]["value"])
                   for r in ranges] +
                  [("ip", (i.get("vrf") or {}).get("name") or "", i["address"], i["status"]["value"], "") for i in ips])
    return hashlib.sha256(json.dumps(rows, separators=(",", ":")).encode()).hexdigest()


def validate_and_select(policy, prefixes, ranges, ips, aggregates):
    """Returns (checks: dict[str,bool], details: dict, intent: dict|None). intent is None unless every check passes."""
    checks, det = {}, {}
    pol_ok = all(policy.get(k) not in (None, "") for k in ("schema_version", "source", "environment", "purpose", "owner",
                                                         "change_reference"))
    aws = policy.get("aws_allocation") or {}
    par = policy.get("parent") or {}
    checks["policy_metadata_complete"] = pol_ok and par.get("role") not in (None, "")
    checks["policy_source_is_netbox"] = policy.get("source") == "netbox"
    region = aws.get("region")
    checks["policy_region_allowed"] = region is not None and region in (aws.get("allowed_regions") or [])
    L, lo, hi = aws.get("prefix_length"), aws.get("min_prefix_length"), aws.get("max_prefix_length")
    checks["policy_prefix_length_in_bounds"] = all(isinstance(x, int) for x in (L, lo, hi)) and lo <= L <= hi <= 32

    # ---- parent: the top-most global prefix with the governed role (an approved child reservation carries the same role)
    hyb = [p for p in prefixes if _slug(p.get("role")) == par.get("role") and p.get("vrf") is None and _net(p["prefix"]).version == 4]
    cands = [p for p in hyb if not any(q is not p and _net(p["prefix"]).subnet_of(_net(q["prefix"])) for q in hyb)]
    det["parent_candidates"] = [p["prefix"] for p in cands]
    checks["parent_exists_and_unique"] = len(cands) == 1
    parent = cands[0] if len(cands) == 1 else None
    try:
        pnet = _net(parent["prefix"]) if parent else None
        checks["parent_valid_cidr"] = pnet is not None and pnet.version == 4 and str(pnet) == parent["prefix"]
    except ValueError:
        pnet, checks["parent_valid_cidr"] = None, False
    checks["parent_status_appropriate"] = bool(parent) and parent["status"]["value"] == par.get("status")
    checks["parent_intended_for_hybrid_cloud"] = bool(parent) and _slug(parent.get("role")) == par.get("role")
    checks["parent_environment_matches_policy"] = bool(parent) and _cfv(parent, "environment") == policy.get("environment")
    agg = [a["prefix"] for a in aggregates]
    checks["parent_inside_governed_aggregate"] = bool(pnet) and par.get("aggregate") in agg and pnet.subnet_of(_net(par["aggregate"]))

    # ---- approved NetBox child reservation (Stage 18H-A), identified by governed role + change reference
    # lineage: the reservation keeps its identity across approved lifecycle changes (18H-A reserve -> 18H-B provisioned)
    res_refs = policy.get("reservation_change_references") or [policy.get("change_reference")]
    reserved = [p for p in hyb if pnet and p is not parent and _net(p["prefix"]).subnet_of(pnet)
                and _cfv(p, "change_ticket") in res_refs]
    det["netbox_reservations"] = [p["prefix"] for p in reserved]
    checks["netbox_reservation_unique_or_absent"] = len(reserved) <= 1
    rchild = reserved[0] if len(reserved) == 1 else None
    det["mode"] = "netbox_reservation" if rchild else "candidate"

    # ---- occupancy (every VRF): everything except the parent itself, its supernets and the approved reservation
    occupied = []
    if pnet:
        for p in prefixes:
            n = _net(p["prefix"])
            if p is parent or p is rchild or (n.version == 4 and pnet.subnet_of(n) and n != pnet) or n.version != 4:
                continue
            occupied.append((n, f"prefix {p['prefix']} vrf={(p.get('vrf') or {}).get('name')} role={_slug(p.get('role'))}"))
        for r in ranges:
            for n in _range_nets(r["start_address"], r["end_address"]):
                occupied.append((n, f"range {r['start_address']}-{r['end_address']}"))
        for i in ips:
            n = ipaddress.ip_network(str(ipaddress.ip_interface(i["address"]).ip))
            occupied.append((n, f"ip {i['address']} vrf={(i.get('vrf') or {}).get('name')}"))
    inside = sorted({d for n, d in occupied if pnet and n.overlaps(pnet)})
    det["existing_allocations_inside_parent"] = inside

    # ---- deterministic child selection
    child = None
    if pnet and checks["policy_prefix_length_in_bounds"] and L > pnet.prefixlen:
        for c in pnet.subnets(new_prefix=L):                      # ascending address order
            if not any(n.overlaps(c) for n, _ in occupied):
                child = c
                break
    det["policy_selection"] = str(child) if child else None
    if rchild:
        rnet = _net(rchild["prefix"])
        checks["reservation_status_reserved"] = rchild["status"]["value"] == "reserved"
        checks["reservation_aligned_canonical"] = str(rnet) == rchild["prefix"]
        checks["reservation_length_equals_policy"] = rnet.prefixlen == L
        checks["reservation_environment_matches_policy"] = _cfv(rchild, "environment") == policy.get("environment")
        checks["reservation_equals_policy_selection"] = child is not None and rnet == child
        child = rnet
    det["selected_child"] = str(child) if child else None
    checks["child_selected_from_free_space"] = child is not None
    checks["child_strictly_inside_parent"] = bool(child) and child.subnet_of(pnet) and child != pnet
    checks["child_prefix_length_within_policy"] = bool(child) and lo <= child.prefixlen <= hi
    hits = sorted({d for n, d in occupied if child and n.overlaps(child)})
    det["child_overlaps"] = hits
    checks["child_overlaps_no_existing_allocation"] = bool(child) and not hits

    # ---- named protected classes (explicit evidence; the generic check above already covers every VRF)
    cls = {}
    for name, roles in (policy.get("protected_classes") or {}).items():
        nets = [_net(p["prefix"]) for p in prefixes if _slug(p.get("role")) in roles]
        cls[name] = {"prefixes": len(nets), "overlap": bool(child) and any(n.overlaps(child) for n in nets)}
    oob = [_net(p["prefix"]) for p in prefixes if "out-of-band" in (p.get("description") or "").lower()]
    cls["oob"] = {"prefixes": len(oob), "overlap": bool(child) and any(n.overlaps(child) for n in oob)}
    dci_ips = [i for i in ips if str((((i.get("assigned_object") or {}).get("device") or {}).get("name") or "")).startswith("sim-")]
    cls["dci_18f"] = {"ip_addresses": len(dci_ips), "overlap": bool(child) and any(_iface_net(i["address"]).overlaps(child) for i in dci_ips),
                      "note": "Stage 18F DCI objects carry no IP addressing"}
    other_reserved = [_net(p["prefix"]) for p in prefixes if p["status"]["value"] == "reserved" and p is not parent and p is not rchild]
    cls["reserved_infrastructure_blocks"] = {"prefixes": len(other_reserved),
                                             "overlap": bool(child) and any(n.overlaps(child) for n in other_reserved)}
    det["protected_classes"] = cls
    checks["child_overlaps_no_protected_class"] = bool(child) and not any(v["overlap"] for v in cls.values())

    det["fingerprint"] = state_fingerprint(prefixes, ranges, ips)
    if not all(checks.values()):
        return checks, det, None
    intent = {
        "contract": CONTRACT,
        "schema_version": policy["schema_version"],
        "source": "netbox",
        "environment": policy["environment"],
        "purpose": policy["purpose"],
        "owner": policy["owner"],
        "change_reference": policy["change_reference"],
        "hybrid_parent": {"prefix": parent["prefix"], "netbox_id": parent["id"], "status": parent["status"]["value"],
                          "role": _slug(parent.get("role")), "vrf": None},
        "aws_allocation": {"cidr": str(child), "prefix_length": child.prefixlen, "region": region,
                           "selection_policy": aws.get("selection_policy"),
                           "recorded_in_netbox": rchild is not None,
                           "netbox_id": rchild["id"] if rchild else None,
                           "netbox_state": "reserved" if rchild else "candidate",
                           "aws_state": AWS_STATE.get(_cfv(rchild, "aws_sync_state") if rchild else None, "unknown")},
        "validation": {"result": "PASS", "checks_passed": len(checks), "checks_total": len(checks),
                       "overlap_free": True, "validator": "05-automation/69-stage18g-hybrid-intent-export.py"},
        "source_state_fingerprint": det["fingerprint"],
    }
    return checks, det, intent


def render(intent):
    """Canonical bytes of the intent file (sorted keys, fixed indent, LF, trailing newline)."""
    return (json.dumps(intent, indent=2, sort_keys=True) + "\n").encode("utf-8")


# ===================================================================== live (read-only) run
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true", help="validate and compare with the committed intent; write no intent")
    ap.add_argument("--evidence-stage", default="18g", choices=["18g", "18h"], help="evidence folder / name prefix")
    args = ap.parse_args()

    sys.path.insert(0, str(HERE))
    import stage18c_engine as E  # noqa: E402

    real = E.nb.session.request

    def read_only(method, url, *a, **k):
        if method.upper() not in ("GET", "HEAD", "OPTIONS"):
            raise RuntimeError(f"Stage 18G export is read-only: {method} refused")
        return real(method, url, *a, **k)

    E.nb.session.request = read_only
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    log = []

    def out(s=""):
        log.append(s)
        print(s)

    policy = yaml.safe_load(POLICY_FILE.read_text(encoding="utf-8"))
    oc_before = E.object_change_count()
    del_before = E.object_change_count(action="delete")
    prefixes = E.get_all("ipam/prefixes/")
    ranges = E.get_all("ipam/ip-ranges/")
    ips = E.get_all("ipam/ip-addresses/")
    aggregates = E.get_all("ipam/aggregates/")
    checks, det, intent = validate_and_select(policy, prefixes, ranges, ips, aggregates)
    oc_after = E.object_change_count()
    checks["netbox_change_log_unchanged_during_export"] = oc_before == oc_after

    out("=" * 96)
    out(f"Stage 18G | NetBox -> Terraform hybrid intent export ({'check' if args.check else 'write'}) | {stamp}")
    out("=" * 96)
    for k, v in checks.items():
        out(f"  {'PASS' if v else 'FAIL'}  {k}")
    out(f"parent candidates : {det['parent_candidates']}")
    out(f"inside parent     : {det['existing_allocations_inside_parent'] or 'nothing allocated'}")
    out(f"mode              : {det['mode']}  reservations={det['netbox_reservations']}")
    out(f"selected child    : {det['selected_child']}  overlaps={det['child_overlaps']}")
    out(f"fingerprint       : {det['fingerprint']}")

    ok = all(checks.values()) and intent is not None
    new_bytes = render(intent) if intent else None
    prev = INTENT_FILE.read_bytes() if INTENT_FILE.exists() else None
    identical = prev is not None and new_bytes == prev
    if ok and not args.check:
        INTENT_FILE.parent.mkdir(parents=True, exist_ok=True)
        INTENT_FILE.write_bytes(new_bytes)
    if args.check:
        checks["committed_intent_identical_to_fresh_export"] = identical
        out(f"  {'PASS' if identical else 'FAIL'}  committed_intent_identical_to_fresh_export")
        ok = ok and identical
    sha = hashlib.sha256(new_bytes).hexdigest() if new_bytes else None
    result = "PASS" if ok else "FAIL"
    out(f"intent sha256     : {sha}  ({'unchanged' if identical else 'new/changed'} vs file on disk before run)")
    out(f"RESULT: {result}")

    raw = RAW.parent / f"stage{args.evidence_stage}"
    logs = LOGS.parent / f"stage{args.evidence_stage}"
    raw.mkdir(parents=True, exist_ok=True)
    logs.mkdir(parents=True, exist_ok=True)
    name = f"{args.evidence_stage}-export-{'check' if args.check else 'write'}-{stamp}"
    ev = {"stage": args.evidence_stage.upper(), "step": "netbox-read-only-intent-export", "mode": "check" if args.check else "write",
          "timestamp_utc": stamp, "result": result, "checks": checks, "details": det,
          "intent_file": str(INTENT_FILE.relative_to(PROJECT)).replace("\\", "/"), "intent_sha256": sha,
          "intent_identical_to_previous_file": identical, "intent_written": ok and not args.check,
          "netbox": {"object_changes_before": oc_before, "object_changes_after": oc_after, "deletes": del_before,
                     "prefixes": len(prefixes), "ip_ranges": len(ranges), "ip_addresses": len(ips)},
          "http_methods_allowed": ["GET", "HEAD", "OPTIONS"]}
    (raw / f"{name}.json").write_text(json.dumps(ev, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    (logs / f"{name}.txt").write_text("\n".join(log) + "\n", encoding="utf-8")
    out(f"Evidence: 07-testing/raw/stage{args.evidence_stage}/{name}.json")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
