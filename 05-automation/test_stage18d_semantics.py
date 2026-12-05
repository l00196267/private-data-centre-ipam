"""
Offline regression tests for Stage 18D evidence semantics and the 18D-r2 topology invariant (no NetBox writes or reads).

  1  mode-aware fail-closed results (compute_result): the exact D3 ambiguity (canary 1/22 -> PASS, apply 1/22 -> FAIL, ...)
  2  a false protected invariant makes EVERY mutating mode FAIL
  3  r2 topology: a display-only change does NOT fail; re-termination, endpoint change, deletion, prohibited protected-cable
     creation, protected label change, fabric change and OOB/console termination change DO fail
  4  baseline loader refuses 0 or >1 baseline artifacts (no silent drift)
  5  D2 component validator: originals required; only 18E replacement components '<original>-R<n>' allowed as extras
"""

import copy
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import stage18d_engine as D  # noqa: E402

E = D.E
cr = D.compute_result


# ------------------------------------------------------------------ 1 + 2
def scope_pass(cur, exp=22):
    return cur == exp


def test_mode_semantics_d3_case():
    # CANARY: 1/22 valid, full scope not yet expected
    assert scope_pass(1) is False
    assert cr("canary", invariants_ok=True, planned=22, executed_writes=1, canary_target_valid=True, full_scope_pass=scope_pass(1)) == "PASS"
    # APPLY with only 1/22 -> FAIL
    assert cr("apply", invariants_ok=True, planned=21, executed_writes=0, full_scope_pass=scope_pass(1)) == "FAIL"
    # VERIFY with 21/22 -> FAIL (also: a remaining corrective write)
    assert cr("verify", invariants_ok=True, planned=1, executed_writes=0, remaining=1, full_scope_pass=scope_pass(21)) == "FAIL"
    assert cr("verify", invariants_ok=True, planned=0, executed_writes=0, full_scope_pass=scope_pass(21)) == "FAIL"
    # APPLY 22/22 -> PASS
    assert cr("apply", invariants_ok=True, planned=21, executed_writes=21, full_scope_pass=scope_pass(22)) == "PASS"
    # VERIFY 22/22, 0 writes -> PASS
    assert cr("verify", invariants_ok=True, planned=0, executed_writes=0, full_scope_pass=scope_pass(22)) == "PASS"
    # IDEMPOTENCY: planned 0 / executed 0 / valid -> PASS; any planned write -> FAIL
    assert cr("idempotency", invariants_ok=True, planned=0, executed_writes=0, full_scope_pass=True) == "PASS"
    assert cr("idempotency", invariants_ok=True, planned=1, executed_writes=0, full_scope_pass=True) == "FAIL"
    assert cr("idempotency", invariants_ok=True, planned=0, executed_writes=0, full_scope_pass=False) == "FAIL"
    # canary target not converged -> FAIL even if HTTP succeeded
    assert cr("canary", invariants_ok=True, planned=1, executed_writes=1, canary_target_valid=False) == "FAIL"
    # non-convergent write -> FAIL in every mutating mode
    for m in ("canary", "apply"):
        assert cr(m, invariants_ok=True, failed_writes=1, canary_target_valid=True, full_scope_pass=True) == "FAIL"
    # plan
    assert cr("plan", invariants_ok=True) == "PLANNED"
    assert cr("plan", invariants_ok=False) == "FAIL"


def test_invariant_false_fails_every_mutating_mode():
    for m in ("canary", "apply", "verify", "idempotency"):
        assert cr(m, invariants_ok=False, canary_target_valid=True, full_scope_pass=True) == "FAIL", m


def test_validation_block_explicit_scope():
    vb = D.validation_block("canary", {"pass": False, "scope": {"expected": 22, "current": 1}}, True)
    assert vb == {"full_scope_expected": 22, "full_scope_current": 1, "full_scope_pass": False,
                  "full_scope_pass_required_in_this_mode": False, "canary_target_valid": True, "canary_pass": True}
    assert D.validation_block("apply", {"pass": True, "scope": {"expected": 22, "current": 22}})["full_scope_pass_required_in_this_mode"] is True


# ------------------------------------------------------------------ 3 r2 topology
def dev(i, name, role, tag=None):
    return {"id": i, "name": name, "role": {"id": i, "slug": role}, "device_type": {"id": 1}, "platform": None, "rack": {"id": 1, "name": "R01"},
            "position": 1, "custom_fields": {"brick_id": "BRK-B01"}, "tags": [{"slug": t} for t in ([tag] if tag else [])],
            "owner": None, "status": {"value": "active"}, "primary_ip4": None, "last_updated": "t0", "cooling_method": None,
            "display": name}


def term(otype, oid, devname, ifname):
    return [{"object_type": otype, "object_id": oid, "object": {"id": oid, "name": ifname, "display": ifname,
                                                                  "device": {"id": 0, "name": devname, "display": devname}}}]


def fake_L():
    L = {k: [] for k in ("devices", "interfaces", "console_ports", "power_ports", "ips", "cables", "asns", "config_contexts", "prefixes",
                         "vlans", "ranges", "dtypes", "if_tpl", "cp_tpl", "pp_tpl", "csp_tpl", "po_tpl", "power_feeds", "power_panels",
                         "cooling_sources", "cooling_feeds")}
    L["devices"] = [dev(1, "spine-a", "spine-switch"), dev(2, "tor-a", "tor-switch"), dev(3, "cs-a", "console-server")]
    L["cables"] = [
        {"id": 10, "label": "BRK-B01-A-01", "last_updated": "t0", "type": "smf",
         "a_terminations": term("dcim.interface", 100, "tor-a", "Ethernet1/49"), "b_terminations": term("dcim.interface", 200, "spine-a", "Ethernet1/1")},
        {"id": 11, "label": "BRK-B01-CON-A-01", "last_updated": "t0", "type": "cat6",
         "a_terminations": term("dcim.consoleport", 300, "tor-a", "Console"), "b_terminations": term("dcim.consoleserverport", 400, "cs-a", "Port 1")},
        {"id": 12, "label": "BRK-B01-OOB-A-02", "last_updated": "t0", "type": "cat6",
         "a_terminations": term("dcim.interface", 101, "tor-a", "mgmt0"), "b_terminations": term("dcim.interface", 500, "oob-a", "Gi1/0/2")},
    ]
    return L


def prot(L):
    return D.snapshots(L)["protected_sha256"]


def mutate(fn):
    L = fake_L()
    base = prot(L)
    fn(L)
    return base, prot(L)


def test_display_only_change_does_not_fail():
    def f(L):
        for c in L["cables"]:
            for t in c["a_terminations"] + c["b_terminations"]:
                t["object"]["device"]["display"] += " (SIM-AT-BRK-B01-0003)"
    b, a = mutate(f)
    assert b == a


def test_topology_changes_fail():
    cases = {
        "retermination (b end to another port)": lambda L: L["cables"][0]["b_terminations"][0].update(object_id=201),
        "endpoint object type change": lambda L: L["cables"][1]["b_terminations"][0].update(object_type="dcim.interface"),
        "cable deletion": lambda L: L["cables"].pop(2),
        "prohibited protected cable creation": lambda L: L["cables"].append(
            {**copy.deepcopy(L["cables"][2]), "id": 13, "label": "BRK-B01-OOB-A-99"}),
        "protected label change": lambda L: L["cables"][1].update(label="BRK-B01-CON-A-99"),
        "fabric cable change (saved/edited)": lambda L: L["cables"][0].update(last_updated="t1"),
        "OOB termination change": lambda L: L["cables"][2]["a_terminations"][0].update(object_id=102),
        "console termination change": lambda L: L["cables"][1]["a_terminations"][0].update(object_id=301),
    }
    for name, fn in cases.items():
        b, a = mutate(fn)
        assert b != a, f"topology change not detected: {name}"


# ------------------------------------------------------------------ 4 baseline loader
def test_baseline_loader_refuses_drift(tmp=None):
    import tempfile
    real = D.PROJECT
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        (root / "07-testing/raw/stage18d").mkdir(parents=True)
        D.PROJECT = root
        try:
            for n in (0, 2):
                for f in (root / "07-testing/raw/stage18d").glob("*"):
                    f.unlink()
                for i in range(n):
                    (root / f"07-testing/raw/stage18d/18d-r2-baseline-2026120{i}T000000Z.json").write_text(
                        '{"protected_component_sha256": {}, "protected_sha256": "x"}', encoding="utf-8")
                try:
                    D.baseline_r2()
                    raise AssertionError(f"loader accepted {n} artifacts")
                except RuntimeError:
                    pass
            for f in (root / "07-testing/raw/stage18d").glob("*"):
                f.unlink()
            (root / "07-testing/raw/stage18d/18d-r2-baseline-20260101T000000Z.json").write_text(
                '{"protected_component_sha256": {"a": "1"}, "protected_sha256": "x"}', encoding="utf-8")
            assert D.baseline_r2()[1] == "x"
        finally:
            D.PROJECT = real


def test_d2_inventory_rule():
    import importlib.util
    spec = importlib.util.spec_from_file_location("d62", HERE / "62-stage18d-operational-foundation.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    b = ["DISK-00", "DISK-02"]
    assert m.inv_ok(b, b) and m.inv_ok(b + ["DISK-02-R1"], b)
    assert not m.inv_ok(["DISK-00"], b)            # original missing (deleted) -> fail
    assert not m.inv_ok(b + ["DISK-09"], b)        # unexpected component -> fail
    assert not m.inv_ok(b + ["DIMM-A1-R1"], b)     # replacement of a non-existent original -> fail


if __name__ == "__main__":
    for t in (test_d2_inventory_rule, test_mode_semantics_d3_case, test_invariant_false_fails_every_mutating_mode, test_validation_block_explicit_scope,
              test_display_only_change_does_not_fail, test_topology_changes_fail, test_baseline_loader_refuses_drift):
        t()
        print("PASS", t.__name__)
    print("ALL 18D SEMANTICS TESTS PASS")
