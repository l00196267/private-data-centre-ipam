"""
Offline tests for Stage 18F logic (no NetBox access).

  A  media coherence rules: RJ45/copper on a pluggable interface, copper interface on fibre and generic types are findings;
     coherent combinations are not
  B  trace summarisation + segment rule: interface -> front -> rear -> rear -> front -> interface ends at the declared interface;
     a broken / mis-terminated trace fails
  C  SIMULATED fixture: every measurement set and event is labelled; baseline/after_remediation in range, failure out of range;
     an unlabelled measurement never passes
  D  path readiness: healthy path ready; open TT -> not ready; own TT in validating allowed only with allow_ticket;
     failure fixture -> not ready; missing optic -> not ready
  E  optic workflow: the reused 18E transition table chains to healthy / ready / closed / return_to_service; unauthorised attempt
     precedes authorisation precedes repair (guard 'authorized'); lifecycle/commissioning never written
"""

import copy
import importlib.util
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
_spec = importlib.util.spec_from_file_location("wf18f", HERE / "67-stage18f-optic-failure-workflow.py")
W = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(W)
FP = W.FP
RULES = FP.SPEC["media_rules"]


def test_A_media_rules():
    assert FP.media_finding(RULES, "100gbase-x-qsfp28", "smf-os2") is None
    assert FP.media_finding(RULES, "25gbase-x-sfp28", "dac-passive") is None
    assert FP.media_finding(RULES, "1000base-t", "cat6") is None
    assert "RJ45" in FP.media_finding(RULES, "100gbase-x-qsfp28", "cat6")
    assert FP.media_finding(RULES, "1000base-t", "smf-os2")
    assert "generic" in FP.media_finding(RULES, "other", "smf-os2")


def ifc(dev, name):
    return {"url": "http://x/api/dcim/interfaces/1/", "device": {"name": dev}, "name": name}


def port(dev, kind, name):
    return {"url": f"http://x/api/dcim/{kind}/1/", "device": {"name": dev}, "name": name}


def patch_trace(end_dev="sim-otn-a", end_if="client-1", label3="SIM-DCI-A-PL-02"):
    return [[[ifc("sim-dci-rtr-a", "qsfp28-0/0/0")], {"label": "SIM-DCI-A-PL-01", "type": "smf-os2"}, [port("SIM-PP-A", "front-ports", "LC-01")]],
            [[port("SIM-PP-A", "rear-ports", "MPO-1")], {"label": "SIM-DCI-A-BB-01", "type": "smf-os2"}, [port("SIM-PP-B", "rear-ports", "MPO-1")]],
            [[port("SIM-PP-B", "front-ports", "LC-01")], {"label": label3, "type": "smf-os2"}, [ifc(end_dev, end_if)]]]


def test_B_trace_segment():
    seg = FP.SPEC["paths"]["A"]["segments"][0]
    s = FP.summarise_trace(patch_trace())
    assert FP.segment_ok(s, seg)
    assert [h[1] for h in s["hops"]].count("frontport") == 2 and [h[1] for h in s["hops"]].count("rearport") == 2
    assert not FP.segment_ok(FP.summarise_trace(patch_trace(end_if="client-2")), seg)
    assert not FP.segment_ok(FP.summarise_trace(patch_trace()[:2]), seg)
    assert not FP.segment_ok(FP.summarise_trace(patch_trace(label3=None)), seg)
    assert not FP.segment_ok(None, seg)


def test_C_fixture_labels():
    fx, rng = FP.FIX, FP.FIX["expected_range"]
    assert fx["label"] == "SIMULATED" and rng["label"] == "SIMULATED"
    assert all(m["label"] == "SIMULATED" for m in fx["measurement_sets"].values())
    assert all(e["source"] == "SIMULATED_MONITORING" and e["message"].startswith("SIMULATED") for e in fx["events"])
    assert FP.fixture_ok(fx["measurement_sets"]["baseline"], rng) and FP.fixture_ok(fx["measurement_sets"]["after_remediation"], rng)
    assert not FP.fixture_ok(fx["measurement_sets"]["failure"], rng)
    unl = dict(fx["measurement_sets"]["baseline"], label="LIVE")
    assert not FP.fixture_ok(unl, rng)


# ---------------------------------------------------------------- synthetic live state for path A
def fake_L(health="healthy", tt=None, ticket=None, optic=True):
    names = FP.path_devices("A")
    devs = {n: {"id": i + 1, "name": n, "owner": {"name": "Network Engineering"},
                "custom_fields": {"lifecycle_state": {"value": "active"}, "health_state": {"value": health if n == "sim-dci-rtr-a" else "healthy"},
                                  "tt_state": {"value": tt} if (tt and n == "sim-dci-rtr-a") else None,
                                  "incident_ticket": ticket if n == "sim-dci-rtr-a" else None}} for i, n in enumerate(names)}
    p = FP.SPEC["paths"]["A"]
    ends = [s["from"] for s in p["segments"]] + [s["to"] for s in p["segments"]]
    ifs, inv = {}, []
    for k, (d, i) in enumerate(ends):
        ifs.setdefault(d, {})[i] = {"id": 100 + k, "name": i}
        if optic or (d, i) != ("sim-dci-rtr-a", "qsfp28-0/0/0"):
            inv.append({"component_type": "dcim.interface", "component_id": 100 + k, "status": {"value": "active"}})
    circ = {"cid": p["circuit"], "status": {"value": "active"}, "provider": {"name": FP.SPEC["provider"]["name"]}}
    terms = [{"circuit": {"cid": p["circuit"]}, "term_side": s, "cable": {"id": 1}, "xconnect_id": f"X{s}", "pp_info": "demarc"} for s in "AZ"]
    return {"dev": devs, "by_dev": {"interfaces": ifs}, "inventory_items": inv, "circuit": {p["circuit"]: circ}, "circuit_terminations": terms}


def good_traces():
    p = FP.SPEC["paths"]["A"]
    s1 = FP.summarise_trace(patch_trace())
    tr = {"hops": [("sim-otn-a", "interface", "line-1"), ("sim-dwdm-a", "frontport", p["channel"]), ("sim-dwdm-a", "rearport", "LINE"),
                   ("circuit", p["circuit"], "A"), ("circuit", p["circuit"], "Z"), ("sim-remote-dwdm-a", "rearport", "LINE"),
                   ("sim-remote-dwdm-a", "frontport", p["channel"]), ("sim-remote-otn-a", "interface", "line-1")],
          "cables": [{"label": "c"}] * 4, "far_end": ("sim-remote-otn-a", "interface", "line-1")}
    s3 = {"hops": [], "cables": [{"label": "c"}], "far_end": ("sim-remote-dci-rtr-a", "interface", "qsfp28-0/0/0")}
    return {"local-client (patching canary)": s1, "optical-transport": tr, "remote-client": s3}


def test_D_path_readiness():
    ok = FP.path_status(fake_L(), "A", "baseline", traces=good_traces())
    assert ok["ready"], ok["reasons"]
    assert not FP.path_status(fake_L(health="degraded"), "A", "baseline", traces=good_traces())["ready"]
    assert not FP.path_status(fake_L(tt="open", ticket="TT-1"), "A", "baseline", traces=good_traces())["ready"]
    val = fake_L(tt="validating", ticket="TT-1")
    assert not FP.path_status(val, "A", "after_remediation", traces=good_traces())["ready"]
    assert FP.path_status(val, "A", "after_remediation", traces=good_traces(), allow_ticket="TT-1")["ready"]
    assert not FP.path_status(fake_L(), "A", "failure", traces=good_traces())["ready"]
    assert not FP.path_status(fake_L(optic=False), "A", "baseline", traces=good_traces())["ready"]
    broken = copy.deepcopy(good_traces())
    broken["optical-transport"]["hops"] = [h for h in broken["optical-transport"]["hops"] if h[0] != "circuit"]
    assert not FP.path_status(fake_L(), "A", "baseline", traces=broken)["ready"]


def test_E_optic_workflow_chain():
    base = {"health_state": "healthy", "readiness_state": "ready", "tt_state": None, "tt_priority": None, "incident_ticket": None,
            "replacement_state": "none", "replacement_authorized": False, "replacement_ticket": None, "last_health_event": None}
    st = dict(base)
    norm = lambda v: None if v in ("", None) else v  # noqa: E731
    for s in W.steps():
        for f, (fr, to) in s.get("dev", {}).items():
            assert norm(st[f]) in tuple(norm(x) for x in fr), (s["n"], f, st[f], fr)
        for f, (_, to) in s.get("dev", {}).items():
            st[f] = "p2" if to == "{priority}" else to
        assert not ({"lifecycle_state", "commissioning_state"} & set(s.get("dev", {})))
    assert st["health_state"] == "healthy" and st["readiness_state"] == "ready" and st["tt_state"] == "closed"
    assert st["replacement_state"] == "return_to_service" and st["incident_ticket"] == "TT-18F-0001"
    names = [s["name"] for s in W.steps()]
    assert names.index("UNAUTHORISED_REPLACEMENT_ATTEMPT_BLOCKED") < names.index("REPLACEMENT_AUTHORIZED") < names.index("REPAIR_OR_REPLACEMENT")
    assert next(s for s in W.steps() if s["name"] == "REPAIR_OR_REPLACEMENT").get("guard") == "authorized"
    assert W.EVENTS[W.S["duplicate"]]["correlation_key"] == W.EVENTS[W.S["event"]]["correlation_key"]


if __name__ == "__main__":
    for t in (test_A_media_rules, test_B_trace_segment, test_C_fixture_labels, test_D_path_readiness, test_E_optic_workflow_chain):
        t()
        print("PASS", t.__name__)
    print("ALL STAGE 18F TESTS PASS")
