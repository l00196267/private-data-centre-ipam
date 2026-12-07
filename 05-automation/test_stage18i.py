"""Offline tests for Stage 18I (no NetBox, no AWS, no Terraform): drift-normalisation allowlist, read-only guards and the
three-way reconciliation classifier against the sanitised live fixture and its deterministic mutations."""

import copy
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import hybrid_drift_policy as P  # noqa: E402
import stage18i_reconcile as R  # noqa: E402

FIXTURE = json.loads((HERE / "config" / "stage18i-reconciliation-fixture.json").read_text(encoding="utf-8"))
BASE = FIXTURE["snapshot"]


def _entry(attr, before, after, address="aws_vpc_ipam_pool.regional"):
    return {"address": address, "change": {"actions": ["update"], "before": {attr: before, "id": "x"},
                                           "after": {attr: after, "id": "x"}}}


def _cls(attr, before, after, actions=("no-op",)):
    return P.classify_drift_entry(_entry(attr, before, after), list(actions))["classification"]


# ---- 18I-0B drift normalisation (explicit allowlist)
def test_allowlist_is_exactly_the_observed_attributes():
    assert P.SEMANTIC_EMPTY_MAP_ATTRIBUTES == frozenset({"tags", "allocation_resource_tags"})


def test_null_to_empty_on_allowlisted_is_benign():
    assert _cls("allocation_resource_tags", None, {}) == P.BENIGN
    assert _cls("tags", None, {}) == P.BENIGN


def test_empty_to_null_on_allowlisted_is_benign():
    assert _cls("allocation_resource_tags", {}, None) == P.BENIGN


def test_value_removed_is_material():
    assert _cls("tags", {"Environment": "simulated-lab"}, {}) == P.MATERIAL


def test_value_added_is_material():
    assert _cls("tags", {}, {"Unexpected": "value"}) == P.MATERIAL


def test_cidr_change_is_material():
    assert _cls("cidr", "10.100.0.0/20", "10.100.16.0/20") == P.MATERIAL


def test_region_change_is_material():
    assert _cls("locale", "eu-west-1", "eu-west-2") == P.MATERIAL


def test_tier_change_is_material():
    assert _cls("tier", "advanced", "free") == P.MATERIAL


def test_pool_relationship_change_is_material():
    assert _cls("source_ipam_pool_id", "ipam-pool-a", "ipam-pool-b") == P.MATERIAL


def test_tag_value_change_is_material():
    assert _cls("tags", {"Environment": "simulated-lab"}, {"Environment": "production"}) == P.MATERIAL


def test_null_to_empty_on_non_allowlisted_attribute_is_material():
    assert _cls("tags_all", None, {}) == P.MATERIAL
    assert _cls("description", None, "") == P.MATERIAL


def test_allowlisted_but_action_planned_is_material():
    assert _cls("allocation_resource_tags", None, {}, actions=("update",)) == P.MATERIAL


def test_unknown_planned_action_is_material():
    assert P.classify_drift_entry(_entry("tags", None, {}), None)["classification"] == P.MATERIAL


def test_object_removed_outside_terraform_is_material():
    e = {"address": "aws_vpc_ipam_pool.regional", "change": {"actions": ["delete"], "before": {"id": "x"}, "after": None}}
    assert P.classify_drift_entry(e, ["create"])["classification"] == P.MATERIAL


def test_18h_b_observed_drift_shape_is_benign():
    plan = {"resource_changes": [{"address": a, "change": {"actions": ["no-op"]}} for a in
                                 ("aws_vpc_ipam.hybrid", "aws_vpc_ipam_pool.top_level", "aws_vpc_ipam_pool.regional")],
            "resource_drift": [_entry("tags", None, {}, "aws_vpc_ipam.hybrid"),
                               _entry("allocation_resource_tags", None, {}, "aws_vpc_ipam_pool.top_level"),
                               _entry("allocation_resource_tags", None, {}, "aws_vpc_ipam_pool.regional")]}
    assert [x["classification"] for x in P.classify_plan_drift(plan)] == [P.BENIGN] * 3


# ---- collector normalisation: only the AWS "no locale" sentinel is normalised, never a real locale
def test_locale_sentinel_normalised_identically():
    assert R.norm_locale("None") is None and R.norm_locale(None) is None and R.norm_locale("") is None
    assert R.norm_locale("eu-west-1") == "eu-west-1" and R.norm_locale("eu-west-2") == "eu-west-2"


def test_real_top_pool_locale_in_terraform_is_still_drift():
    s = copy.deepcopy(BASE)
    next(v for k, v in s["terraform"]["managed"].items() if k.endswith("top_level"))["locale"] = "eu-west-2"
    r = R.classify(s)
    assert r["classification"] == "METADATA_DRIFT" and any(
        d["reason"] == "terraform_state_differs_from_aws" and d.get("attribute") == "locale" for d in r["differences"])


# ---- 18I-3 read-only guards
def _blocked(fn, *a):
    try:
        fn(*a)
    except R.PolicyBlocked as e:
        return e.outcome == R.BLOCKED_BY_POLICY
    return False


def test_netbox_guard():
    assert all(R.netbox_guard(m) for m in ("GET", "HEAD", "OPTIONS"))
    assert all(_blocked(R.netbox_guard, m) for m in ("POST", "PATCH", "PUT", "DELETE"))


def test_aws_guard():
    assert all(R.aws_guard("ec2", v) for v in ("describe-ipams", "get-ipam-pool-cidrs", "get-ipam-resource-cidrs"))
    for v in ("create-vpc", "delete-ipam", "modify-ipam-pool", "allocate-ipam-pool-cidr", "provision-ipam-pool-cidr",
              "release-ipam-pool-allocation", "create-tags", "delete-tags", "deprovision-ipam-pool-cidr"):
        assert _blocked(R.aws_guard, "ec2", v), v
    assert _blocked(R.aws_guard, "s3", "list-buckets")


def test_terraform_guard():
    for a in (["show", "-json"], ["state", "list"], ["state", "show", "x"], ["plan", "-input=false"], ["output", "-json"]):
        assert R.terraform_guard(a)
    for a in (["apply"], ["destroy"], ["import", "a", "b"], ["state", "rm", "a"], ["state", "mv", "a", "b"],
              ["state", "push", "f"], ["refresh"], ["taint", "a"], ["plan", "-destroy"], ["apply", "-auto-approve"]):
        assert _blocked(R.terraform_guard, a), a


# ---- 18I-5/7/8/9 classifier
def test_exactly_six_project_classifications():
    assert set(R.CLASSES) == {"MATCH", "MISSING_IN_AWS", "MISSING_IN_NETBOX", "OVERLAP", "METADATA_DRIFT",
                              "UNAUTHORIZED_ALLOCATION"}


def test_fixture_is_sanitised_live_match():
    assert FIXTURE["provenance"]["live_classification"] == "MATCH"
    assert FIXTURE["provenance"]["snapshot_sha256"] == R.snapshot_fingerprint(BASE)
    text = json.dumps(FIXTURE)
    assert "arn:aws" not in text and "ipam-pool-" not in text and '"vpc-' not in text


def test_classifier_is_pure():
    before = copy.deepcopy(BASE)
    R.classify(BASE)
    assert BASE == before


def test_scenarios_r01_to_r06():
    for case in R.SCENARIOS:
        r = R.run_case(BASE, case)
        assert r["result"] == "PASS", r


def test_boundary_cases():
    for case in R.BOUNDARY:
        r = R.run_case(BASE, case)
        assert r["result"] == "PASS", r


def test_no_auto_remediation_ever():
    for case in R.SCENARIOS + R.BOUNDARY:
        assert R.run_case(BASE, case)["auto_remediation"] is False


def test_precedence_overlap_wins_over_metadata_drift():
    s = copy.deepcopy(BASE)
    R.m_r04(s)
    R.b_wrong_region(s)
    r = R.classify(s)
    assert r["classification"] == "OVERLAP" and {"OVERLAP", "METADATA_DRIFT"} <= set(r["classes_present"])


def test_precedence_unauthorized_wins_over_metadata_drift():
    s = copy.deepcopy(BASE)
    R.b_unauthorised_plus_drift(s)
    r = R.classify(s)
    assert r["classification"] == "UNAUTHORIZED_ALLOCATION" and "METADATA_DRIFT" in r["classes_present"]


def test_precedence_order_is_documented_severity():
    assert R.PRECEDENCE == ("OVERLAP", "UNAUTHORIZED_ALLOCATION", "MISSING_IN_NETBOX", "MISSING_IN_AWS", "METADATA_DRIFT")


def test_unrelated_vpcs_are_observations_not_classifications():
    r = R.classify(copy.deepcopy(BASE))
    assert r["classification"] == "MATCH"
    assert all(o["classified"] is False for o in r["out_of_scope_observations"])


if __name__ == "__main__":
    n = 0
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            n += 1
            print("PASS", name)
    print(f"ALL STAGE 18I TESTS PASS ({n})")
