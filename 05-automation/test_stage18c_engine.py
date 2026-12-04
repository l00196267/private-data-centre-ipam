"""Offline test of the Stage 18C reconciliation engine convergence guard (no NetBox access: req/load/invariants are mocked).
Run: python 05-automation/test_stage18c_engine.py"""
import sys, json, glob, os
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import stage18c_engine as E

import tempfile
SCR = Path(tempfile.mkdtemp(prefix="stage18c-engine-test-"))
SCR.mkdir(exist_ok=True)
for f in SCR.glob("*"): f.unlink()
E.EVID = SCR; E.LOGS = SCR

class R:
    def __init__(self, code, body): self.status_code, self._b = code, body; self.text = json.dumps(body)
    def json(self): return self._b

DB = {"dcim/racks/103/": {"id": 103, "name": "R03", "cooling_capability": None, "last_updated": "t0"},
      "dcim/devices/7/": {"id": 7, "name": "cs-a", "cooling_method": None, "status": {"value": "active"}, "custom_fields": {"x": None}},
      "dcim/devices/8/": {"id": 8, "name": "sw", "cooling_method": None}}
CALLS = []
def fake_req(method, path, payload=None, params=None):
    CALLS.append((method, path))
    if method == "DELETE": raise RuntimeError("DELETE forbidden")
    if path == "extras/journal-entries/": return R(201, {"id": len(CALLS)})
    if path == "dcim/devices/8/" and method == "PATCH": return R(400, {"cooling_method": ["bad"]})
    if method == "GET": return R(200, DB[path])
    if method == "PATCH":
        if path.startswith("dcim/racks/"):                # type-controlled: accepted, value overwritten
            DB[path]["last_updated"] = "t1"; return R(200, DB[path])
        for k, v in payload.items():
            if k == "custom_fields": DB[path]["custom_fields"].update(v)
            else: DB[path][k] = {"value": v} if k == "status" else v
        return R(200, DB[path])
E.req = fake_req
E.load = lambda: {}
E.invariants = lambda L: {"canonical_address_set_sha256": "x", "canonical_count": 120, "changelog_deletes": 291, "ip_address_count": 1,
                          "brownfield_sha256": "b", "protected_sha256": "p", "canonical_matches_baseline": True,
                          "canonical_csv_sha256_ok": True, "prefix14_utilisation": E.EXPECTED_PREFIX14_UTIL}

def mkplan(ops):
    def f(L):
        P = E.Plan("X")
        for (ep, oid_, tgt, payload) in ops:
            cur = DB[f"{ep}{oid_}/"]
            if E.postcondition(payload, cur): P.update(ep, cur, tgt, payload, "test")
        return P
    return f

def run(sub, mode, ops, canary):
    st = E.Stage(name="T", prefix="t", order=["P", sub], change_references={sub: "CHG-T"}, plans={sub: mkplan(ops)},
                 validate=lambda s, L: {"pass": True}, canary_check=lambda s, L: True, canary={sub: canary}, precheck=None, actor="test")
    st.gate = lambda s, m: None
    E.LOGBUF.clear(); CALLS.clear()
    sys.argv = ["x", "--substage", sub, "--mode", mode]
    try: st.main(); rc = 0
    except SystemExit as e: rc = e.code
    ev = json.loads(sorted(SCR.glob(f"t-{sub}-{mode}-*.json"))[-1].read_text())
    return rc, ev

# A: non-convergent PATCH (rack, type-controlled)
rc, ev = run("A", "canary", [("dcim/racks/", 103, "R03|rack", {"cooling_capability": "air-only"})], {"R03"})
patches = [c for c in CALLS if c[0] == "PATCH"]; journals = [c for c in CALLS if c[1] == "extras/journal-entries/"]
print("A rc", rc, "result", ev["result"], "outcomes", ev["outcomes"], "patches", len(patches), "journals", len(journals),
      "suppressed", len(ev["retry_suppressed"]), "nonconv", ev["executed"][0].get("non_converged_fields"))
assert rc == 1 and ev["result"] == "FAIL" and len(patches) == 1 and not journals and ev["executed"][0]["status"] == "FAILED_NON_CONVERGENT"
assert ev["executed"][0]["read_back"] is not None and ev["executed"][0]["http_response"] is not None

# B: converging PATCH on device (canary keyed by device name, second target part) + choice/cf
rc, ev = run("B", "canary", [("dcim/devices/", 7, "DUB-B01-R01|cs-a", {"cooling_method": "air", "status": "active", "custom_fields": {"x": "CHG"}}),
                             ("dcim/devices/", 8, "DUB-B01-R03|sw", {"cooling_method": "air"})], {"cs-a"})
journals = [c for c in CALLS if c[1] == "extras/journal-entries/"]
print("B rc", rc, "result", ev["result"], "outcomes", ev["outcomes"], "journals", len(journals), "executed targets", [e["target"] for e in ev["executed"]])
assert rc == 0 and ev["result"] == "PASS" and ev["outcomes"].get("HTTP_SUCCESS_AND_CONVERGED") == 1 and len(journals) == 1
assert [e["target"] for e in ev["executed"]] == ["DUB-B01-R01|cs-a"]

# C: HTTP failure -> recorded, not raised, stops, FAIL, no journal
rc, ev = run("C", "apply", [("dcim/devices/", 8, "DUB-B01-R03|sw", {"cooling_method": "air"})], set())
journals = [c for c in CALLS if c[1] == "extras/journal-entries/"]
print("C rc", rc, "result", ev["result"], "outcomes", ev["outcomes"], "journals", len(journals), "patches", len([c for c in CALLS if c[0]=="PATCH"]))
assert rc == 1 and ev["result"] == "FAIL" and ev["outcomes"].get("HTTP_FAILURE") == 1 and not journals

# D: already desired state (op planned from stale view) -> no write
op = {"kind": "update", "endpoint": "dcim/devices/", "object_id": 7, "target": "x", "payload": {"cooling_method": "air"}, "reason": "t"}
CALLS.clear(); rec = E.execute_op(op)
print("D", rec["outcome"], CALLS)
assert rec["outcome"] == "ALREADY_DESIRED_STATE" and not [c for c in CALLS if c[0] != "GET"]

# E: matcher unit checks
assert E.matches([{"object_type": "dcim.poweroutlet", "object_id": 1}], [{"object_type": "dcim.poweroutlet", "object_id": 1, "object": {}}])
assert E.matches(230, 230.0) and E.matches(101, {"id": 101, "name": "R"}) and not E.matches("air-only", None)
assert E.matches(["a", "b"], ["b", "a"]) and not E.matches(["a"], ["a", "b"])
print("ALL ENGINE TESTS PASS")
