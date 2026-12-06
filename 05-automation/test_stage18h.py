"""Offline tests for Stage 18H-A (no NetBox, no AWS): exporter reservation mode and the authorised-baseline overlay."""

import copy
import importlib.util
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
_spec = importlib.util.spec_from_file_location("t18g", HERE / "test_stage18g.py")
T = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(T)
X, POLICY, pfx, world, run, failed = T.X, T.POLICY, T.pfx, T.world, T.run, T.failed
CHG = POLICY["change_reference"]


def reservation(i=90, prefix="10.100.0.0/20", status="reserved", chg=None, env="simulated_lab", aws="pending"):
    p = pfx(i, prefix, "hybrid", status, env=env)
    p["custom_fields"].update({"change_ticket": chg or CHG, "aws_sync_state": {"value": aws}})
    return p


def test_policy_reservation_lineage():
    assert POLICY["reservation_change_references"] == ["CHG-18H-A-AWS-IPAM-RESERVATION", "CHG-18H-B-AWS-IPAM-PROVISIONED"]
    assert CHG == "CHG-18H-B-AWS-IPAM-PROVISIONED"


def test_reservation_found_by_18h_a_change_reference():
    P, R, I, A = world()
    c, d, intent = run(P=P + [reservation(chg="CHG-18H-A-AWS-IPAM-RESERVATION")])
    assert intent and d["mode"] == "netbox_reservation" and intent["aws_allocation"]["aws_state"] == "not_provisioned"


def test_provisioned_reservation_exports_aws_state_provisioned():
    P, R, I, A = world()
    c, d, intent = run(P=P + [reservation(aws="synced")])
    assert intent and not failed(c), failed(c)
    al = intent["aws_allocation"]
    assert (al["netbox_state"], al["aws_state"], al["netbox_id"]) == ("reserved", "provisioned", 90)


def test_candidate_mode_before_reservation():
    c, d, intent = run()
    assert intent and d["mode"] == "candidate" and not failed(c)
    al = intent["aws_allocation"]
    assert al["recorded_in_netbox"] is False and al["netbox_state"] == "candidate" and al["netbox_id"] is None
    assert al["aws_state"] == "not_provisioned"


def test_reservation_mode_exports_the_netbox_reservation():
    P, R, I, A = world()
    c, d, intent = run(P=P + [reservation()])
    assert intent and not failed(c), failed(c)
    assert d["mode"] == "netbox_reservation" and d["parent_candidates"] == ["10.100.0.0/16"]
    al = intent["aws_allocation"]
    assert (al["cidr"], al["netbox_id"], al["netbox_state"], al["aws_state"], al["recorded_in_netbox"]) == \
        ("10.100.0.0/20", 90, "reserved", "not_provisioned", True)
    assert intent["hybrid_parent"]["netbox_id"] == 7


def test_reservation_with_wrong_status_or_environment_fails_closed():
    P, R, I, A = world()
    c, _, intent = run(P=P + [reservation(status="active")])
    assert intent is None and "reservation_status_reserved" in failed(c)
    c, _, intent = run(P=P + [reservation(env="production")])
    assert intent is None and "reservation_environment_matches_policy" in failed(c)


def test_reservation_not_equal_to_policy_selection_fails():
    P, R, I, A = world()
    c, _, intent = run(P=P + [reservation(prefix="10.100.32.0/20")])
    assert intent is None and "reservation_equals_policy_selection" in failed(c)


def test_reservation_overlapping_existing_allocation_fails():
    P, R, I, A = world()
    c, _, intent = run(P=P + [reservation(), pfx(77, "10.100.4.0/24", "compute")])
    assert intent is None and "child_overlaps_no_existing_allocation" in failed(c)


def test_two_reservations_fail():
    P, R, I, A = world()
    c, _, intent = run(P=P + [reservation(), reservation(i=91, prefix="10.100.16.0/20")])
    assert intent is None and "netbox_reservation_unique_or_absent" in failed(c)


def test_unrelated_hybrid_child_without_change_reference_is_occupancy():
    P, R, I, A = world()
    c, d, intent = run(P=P + [reservation(chg="CHG-OTHER")])
    assert d["mode"] == "candidate" and intent and intent["aws_allocation"]["cidr"] == "10.100.16.0/20"


def test_reservation_export_deterministic():
    P, R, I, A = world()
    a = X.render(run(P=P + [reservation()])[2])
    b = X.render(run(P=list(reversed(P + [reservation()])))[2])
    assert a == b


# ---- authorised baseline overlay (stage18d_engine.split_authorised_prefixes)
def _api_prefix(i, prefix, status="reserved", role="hybrid", scope="dub-private-dc", vrf=None, tenant=None):
    return {"id": i, "prefix": prefix, "status": {"value": status}, "role": {"id": 9, "slug": role}, "vrf": vrf,
            "tenant": tenant, "scope_type": "dcim.site", "scope_id": 1, "scope": {"id": 1, "slug": scope},
            "is_pool": False, "mark_utilized": False}


def test_overlay_excludes_only_the_exact_authorised_addition():
    import stage18d_engine as D
    base = [_api_prefix(7, "10.100.0.0/16")]
    keep, found = D.split_authorised_prefixes(base + [_api_prefix(90, "10.100.0.0/20")])
    assert [p["id"] for p in keep] == [7] and found == [
        {"change_reference": "CHG-18H-A-AWS-IPAM-RESERVATION", "id": 90, "prefix": "10.100.0.0/20"}]


def test_overlay_rejects_semantic_variants_and_undeclared_prefixes():
    import stage18d_engine as D
    for variant in (_api_prefix(90, "10.100.0.0/20", status="active"), _api_prefix(90, "10.100.0.0/20", role="compute"),
                    _api_prefix(90, "10.100.0.0/20", vrf={"id": 1}), _api_prefix(90, "10.100.16.0/20")):
        keep, found = D.split_authorised_prefixes([variant])
        assert found == [] and len(keep) == 1, variant


def test_overlay_matches_at_most_once():
    import stage18d_engine as D
    keep, found = D.split_authorised_prefixes([_api_prefix(90, "10.100.0.0/20"), copy.deepcopy(_api_prefix(91, "10.100.0.0/20"))])
    assert len(found) == 1 and len(keep) == 1


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("PASS", name)
    print("ALL STAGE 18H TESTS PASS")
