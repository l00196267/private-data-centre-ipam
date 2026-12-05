"""
Stage 18D-5 / 18E-5 - generic Morpheus-style readiness gate (project-defined concept; not a model of any proprietary system).

A device may be READY only if every APPLICABLE check passes (stage18d_ops.readiness):
  asset identity known, ownership known, lifecycle valid, health HEALTHY, no open critical (P1/P2) TT, management modelled
  (+ management path except on the OOB switches), console path where console_required, power A/B where dual_a_b,
  physical validation PASS (18C-4 row, or live rack/U + cooling association for assets outside 18C-4), intended network
  metadata intact (spine/ToR: bgp_asn, Loopback0, protected fabric/routing hashes equal to the 18D baseline).

The gate is the ONLY writer of readiness_state (ready / not_ready). Writes use the engine's read-back postcondition.

Usage:  python 63-stage18d-readiness-gate.py --substage G --mode plan|canary|apply|verify
        (gate: needs a PASS verify of 18D-4 in 07-testing/raw/stage18d/)
"""

import json
import sys
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
import stage18d_engine as D  # noqa: E402
import stage18d_ops as OPS  # noqa: E402

E = D.E
D.configure("stage18d")
SPEC = yaml.safe_load((E.PROJECT / "05-automation/config/stage18d-operational.yaml").read_text(encoding="utf-8"))
CANARY_DEV = "dub-b01-r01-cs-a"


def baseline_hashes():
    """Protected component hashes of the first evidence recorded under the 18D-r2 definition (stage18d_engine.baseline_r2)."""
    return D.baseline_r2()[0]


def scope_devices(L):
    return E.operational_devices(L) + [L["dev"][n] for n in SPEC["sim_assets"] if n in L["dev"]]


def evaluate(L):
    base, phys = baseline_hashes(), OPS.physical_rows()
    return {d["name"]: OPS.readiness(L, d, baseline=base, phys=phys) for d in scope_devices(L)}


def plan_G(L):
    P = E.Plan("G")
    for name, r in evaluate(L).items():
        d = L["dev"][name]
        want = "ready" if r["ready"] else "not_ready"
        if E.cfv(d, "readiness_state") != want:
            P.update("dcim/devices/", d, f"{(d.get('rack') or {}).get('name')}|{name}", {"custom_fields": {"readiness_state": want}},
                     f"readiness gate: {want}" + (f" (failed: {', '.join(r['reasons'])})" if r["reasons"] else " (all applicable checks PASS)"),
                     {"cf.readiness_state": E.cfv(d, "readiness_state")})
    return P


def validate(sub, L):
    res = evaluate(L)
    rows = {n: {"ready": r["ready"], "reasons": r["reasons"], "checks": r["checks"],
                "readiness_state": E.cfv(L["dev"][n], "readiness_state")} for n, r in res.items()}
    consistent = all((r["ready"] and r["readiness_state"] == "ready") or (not r["ready"] and r["readiness_state"] == "not_ready")
                     for r in rows.values())
    good = sum(1 for r in rows.values() if (r["ready"] and r["readiness_state"] == "ready") or (not r["ready"] and r["readiness_state"] == "not_ready"))
    return {"pass": consistent and len(rows) == 22,
            "scope": {"unit": "devices whose readiness_state equals the gate decision", "expected": 22, "current": good},
            "ready": f"{sum(r['ready'] for r in rows.values())}/{len(rows)}",
            "not_ready": {n: r["reasons"] for n, r in rows.items() if not r["ready"]},
            "state_consistent_with_gate": consistent, "detail": rows}


def canary_check(sub, L):
    return E.cfv(L["dev"][CANARY_DEV], "readiness_state") in ("ready", "not_ready")


def precheck(L):
    return {"checks": {"baseline_present": baseline_hashes() is not None}, "facts": {}, "pass": baseline_hashes() is not None}


class GateStage(D.Stage):
    def gate(self, sub, mode):
        if mode in ("canary", "apply"):
            for g in ("18d-D3-idempotency-*.json", "18d-D4-idempotency-*.json"):
                f = sorted(E.EVID.glob(g))
                if not f or json.loads(f[-1].read_text(encoding="utf-8")).get("result") != "PASS":
                    sys.exit(f"GATE: {g} has no PASS evidence (D3 and D4 must be fully closed)")
        if mode == "apply" and self.latest(sub, "canary") != "PASS":
            sys.exit("GATE: G has no PASS canary evidence")
        if mode == "idempotency" and self.latest(sub, "verify") != "PASS":
            sys.exit("GATE: G has no PASS verify evidence")


STAGE = GateStage(name="18D-5 readiness gate", prefix="18d5", order=["P", "G"], change_references={"G": SPEC["change_references"]["G"]},
                  plans={"G": plan_G}, validate=validate, canary_check=canary_check, canary={"P": set(), "G": {CANARY_DEV}},
                  precheck=precheck, actor="05-automation/63-stage18d-readiness-gate.py")

if __name__ == "__main__":
    STAGE.main()
