"""Offline tests for the Stage 18G NetBox -> Terraform intent export (no NetBox, no AWS)."""

import copy
import importlib.util
import json
import random
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location("x69", HERE / "69-stage18g-hybrid-intent-export.py")
X = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(X)
POLICY = yaml.safe_load((HERE / "config" / "stage18g-hybrid-intent.yaml").read_text(encoding="utf-8"))


def pfx(i, prefix, role, status="active", vrf=None, desc="", env="simulated_lab"):
    return {"id": i, "prefix": prefix, "role": {"slug": role} if role else None, "status": {"value": status},
            "vrf": {"name": vrf} if vrf else None, "description": desc,
            "custom_fields": {"environment": {"value": env}}}


def world():
    P = [pfx(1, "10.0.0.0/8", None, "container"), pfx(2, "10.10.0.0/16", "management", "container"),
         pfx(9, "10.10.10.0/24", "management", desc="Out-of-band management network"),
         pfx(3, "10.20.0.0/16", "compute", "container"), pfx(4, "10.30.0.0/16", "storage", "container"),
         pfx(19, "10.60.0.0/16", "fabric-a", "container", vrf="DUB-FABRIC-UNDERLAY"),
         pfx(51, "10.60.254.0/23", "fabric-loopback", vrf="DUB-FABRIC-UNDERLAY"),
         pfx(7, "10.100.0.0/16", "hybrid", "reserved"), pfx(8, "10.110.0.0/16", "remote-site", "reserved")]
    R = [{"start_address": "10.10.10.1/24", "end_address": "10.10.10.9/24", "status": {"value": "reserved"}, "vrf": None}]
    I = [{"address": "10.10.10.10/24", "status": {"value": "active"}, "vrf": None, "assigned_object": None}]
    A = [{"prefix": "10.0.0.0/8"}]
    return P, R, I, A


def run(policy=None, P=None, R=None, I=None, A=None):
    p0, r0, i0, a0 = world()
    return X.validate_and_select(policy or POLICY, P if P is not None else p0, R if R is not None else r0,
                                 I if I is not None else i0, A if A is not None else a0)


def failed(checks):
    return sorted(k for k, v in checks.items() if not v)


def test_valid_hybrid_intent():
    c, d, intent = run()
    assert intent and not failed(c), failed(c)
    assert intent["aws_allocation"]["cidr"] == "10.100.0.0/20" and intent["hybrid_parent"]["prefix"] == "10.100.0.0/16"
    assert intent["aws_allocation"]["cidr"] != intent["hybrid_parent"]["prefix"]


def test_invalid_parent_missing_duplicate_wrong_status():
    P, R, I, A = world()
    c, _, intent = run(P=[p for p in P if p["id"] != 7])
    assert intent is None and "parent_exists_and_unique" in failed(c)
    c, _, intent = run(P=P + [pfx(99, "10.120.0.0/16", "hybrid", "reserved")])
    assert intent is None and "parent_exists_and_unique" in failed(c)
    P2 = copy.deepcopy(P)
    next(p for p in P2 if p["id"] == 7)["status"] = {"value": "active"}
    c, _, intent = run(P=P2)
    assert intent is None and failed(c) == ["parent_status_appropriate"]


def test_parent_outside_aggregate_and_wrong_environment():
    P, R, I, A = world()
    c, _, intent = run(A=[{"prefix": "172.16.0.0/12"}])
    assert intent is None and "parent_inside_governed_aggregate" in failed(c)
    P2 = copy.deepcopy(P)
    next(p for p in P2 if p["id"] == 7)["custom_fields"] = {"environment": {"value": "production"}}
    c, _, intent = run(P=P2)
    assert intent is None and failed(c) == ["parent_environment_matches_policy"]


def test_overlap_skips_to_next_free_and_full_parent_fails():
    P, R, I, A = world()
    # an existing allocation in the first /20 (in ANOTHER VRF) must push the selection to the next aligned /20
    c, d, intent = run(P=P + [pfx(70, "10.100.3.0/24", "compute", vrf="SOME-VRF")])
    assert intent and intent["aws_allocation"]["cidr"] == "10.100.16.0/20", d
    # an IP address inside the first /20 also blocks it
    c, d, intent = run(I=I + [{"address": "10.100.0.5/32", "status": {"value": "active"}, "vrf": None, "assigned_object": None}])
    assert intent and intent["aws_allocation"]["cidr"] == "10.100.16.0/20"
    # a prefix equal to the parent in another VRF occupies everything -> fail closed
    c, d, intent = run(P=P + [pfx(71, "10.100.0.0/16", "compute", vrf="OTHER")])
    assert intent is None and "child_selected_from_free_space" in failed(c)


def test_wrong_prefix_length_and_whole_parent_forbidden():
    pol = copy.deepcopy(POLICY)
    pol["aws_allocation"]["prefix_length"] = 16          # == parent: below min bound -> rejected
    c, _, intent = run(policy=pol)
    assert intent is None and "policy_prefix_length_in_bounds" in failed(c)
    pol["aws_allocation"]["prefix_length"] = 25          # above max bound
    c, _, intent = run(policy=pol)
    assert intent is None and "policy_prefix_length_in_bounds" in failed(c)
    pol["aws_allocation"]["min_prefix_length"] = 16
    pol["aws_allocation"]["prefix_length"] = 16          # policy that would allow the whole parent: still refused
    c, _, intent = run(policy=pol)
    assert intent is None and "child_selected_from_free_space" in failed(c)


def test_missing_owner_environment_and_region():
    for k in ("owner", "environment", "purpose", "change_reference"):
        pol = copy.deepcopy(POLICY)
        pol[k] = ""
        c, _, intent = run(policy=pol)
        assert intent is None and "policy_metadata_complete" in failed(c), k
    pol = copy.deepcopy(POLICY)
    pol["aws_allocation"]["region"] = "us-east-1"
    c, _, intent = run(policy=pol)
    assert intent is None and failed(c) == ["policy_region_allowed"]


def test_invalid_parent_cidr():
    P, R, I, A = world()
    P2 = copy.deepcopy(P)
    next(p for p in P2 if p["id"] == 7)["prefix"] = "10.100.0.1/16"    # host bits set: not a canonical network
    c, _, intent = run(P=P2)
    assert intent is None and "parent_valid_cidr" in failed(c)


def test_deterministic_export_order_independent():
    P, R, I, A = world()
    b1 = X.render(run(P=P, R=R, I=I, A=A)[2])
    P2, I2 = P[:], I[:]
    random.Random(7).shuffle(P2)
    b2 = X.render(run(P=P2, R=R, I=I2, A=A)[2])
    assert b1 == b2 and b1.endswith(b"\n") and b"timestamp" not in b1


def test_committed_intent_matches_schema_constants():
    intent = json.loads((HERE.parent / "terraform" / "intent" / "hybrid-ipam-intent.json").read_text(encoding="utf-8"))
    schema = json.loads((HERE.parent / "terraform" / "intent" / "hybrid-ipam-intent.schema.json").read_text(encoding="utf-8"))
    assert set(intent) == set(schema["required"])
    assert intent["validation"]["result"] == "PASS"
    al = intent["aws_allocation"]
    # 18G: candidate (recorded_in_netbox false); 18H-A: approved NetBox reservation (optional fields present)
    assert al["recorded_in_netbox"] is (al.get("netbox_state", "candidate") == "reserved")
    assert set(al) <= set(schema["properties"]["aws_allocation"]["properties"])


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("PASS", name)
    print("ALL STAGE 18G TESTS PASS")
