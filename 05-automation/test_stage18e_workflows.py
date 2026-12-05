"""
Offline tests for the Stage 18E state machine (no NetBox access: only step definitions are exercised).

  A  every scenario's transitions chain: starting from the 18D-4 baseline, each step's FROM values hold when it runs,
     and the final state is healthy / ready / closed (+ return_to_service for replacement scenarios)
  B  replacement scenarios: the authorisation step precedes repair, the unauthorised attempt precedes authorisation,
     and repair carries the 'authorized' guard
  C  network and PSU scenarios: no replacement fields, no inventory action
  D  lifecycle_state / commissioning_state are never written by any step
"""

import importlib.util
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
spec = importlib.util.spec_from_file_location("wf", HERE / "64-stage18e-failure-workflows.py")
wf = importlib.util.module_from_spec(spec)
spec.loader.exec_module(wf)

BASE = {"health_state": "healthy", "readiness_state": "ready", "tt_state": None, "tt_priority": None, "incident_ticket": None,
        "replacement_state": "none", "replacement_authorized": False, "replacement_ticket": None, "last_health_event": None}


def norm(v):
    return None if v in ("", None) else v


def run_chain(sc):
    st = dict(BASE)
    for s in wf.steps(sc):
        for f, (fr, to) in s.get("dev", {}).items():
            assert norm(st[f]) in tuple(norm(x) for x in fr), f"{sc} step {s['n']} {f}: {st[f]} not in {fr}"
        for f, (_, to) in s.get("dev", {}).items():
            st[f] = "p2" if to == "{priority}" else to
    return st


def test_A_chains():
    for sc in wf.SCENARIOS:
        st = run_chain(sc)
        assert st["health_state"] == "healthy" and st["readiness_state"] == "ready" and st["tt_state"] == "closed", (sc, st)
        assert st["replacement_state"] == ("return_to_service" if wf.SCENARIOS[sc]["replace"] else "none"), (sc, st)


def test_B_authorisation_order():
    for sc in ("dimm", "media"):
        names = [s["name"] for s in wf.steps(sc)]
        assert names.index("UNAUTHORISED_REPLACEMENT_ATTEMPT_BLOCKED") < names.index("REPLACEMENT_AUTHORIZED") < names.index("REPAIR_OR_REPLACEMENT")
        rep = next(s for s in wf.steps(sc) if s["name"] == "REPAIR_OR_REPLACEMENT")
        assert rep.get("guard") == "authorized"


def test_C_network_no_replacement():
    for s in [x for sc in ("network", "psu") for x in wf.steps(sc)]:
        assert not s.get("inv")
        assert "replacement_state" not in s.get("dev", {}) and "replacement_authorized" not in s.get("dev", {})


def test_D_lifecycle_untouched():
    for sc in wf.SCENARIOS:
        for s in wf.steps(sc):
            assert not ({"lifecycle_state", "commissioning_state"} & set(s.get("dev", {}))), (sc, s["name"])


if __name__ == "__main__":
    for t in (test_A_chains, test_B_authorisation_order, test_C_network_no_replacement, test_D_lifecycle_untouched):
        t()
        print("PASS", t.__name__)
    print("ALL WORKFLOW TESTS PASS")
