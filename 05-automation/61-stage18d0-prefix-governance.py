"""
Stage 18D-0 - close the last P0 governance gap "Prefix ownership / tenant / environment".

Live discovery (18d0-P-precheck): every prefix already has a native owner (53/53, owner group "Dublin Private DC"), a role
(52/53, root 10.0.0.0/8 intentionally role-less), a lifecycle (native prefix status: container/active/reserved) and a change
reference (change_ticket 53/53). The gap stayed PARTIAL because (a) no environment dimension exists on prefixes and (b) the
audit-52 rule was a fixed ceiling ("PARTIAL if any owner") that never measured environment, lifecycle or change reference.

Correction (minimal):
  D0  choice set "Deployment Environment" + custom field `environment` (ipam.prefix) + environment=simulated_lab on all
      53 prefixes (fill-empty). Value source: config/topology.yaml project.environment=simulated (one environment; nothing invented).
  Tenancy: not created (single organisation; administrative domain = native owner group). Audit rule rewritten to measure
  owner + environment + role + lifecycle + change reference per prefix, with tenancy classified NOT REQUIRED / justified.

No CIDR, VRF, status, role, scope or routing intent is changed (protected `prefixes_semantic` hash).

Usage:  python 61-stage18d0-prefix-governance.py --substage P --mode precheck
        python 61-stage18d0-prefix-governance.py --substage D0 --mode plan|canary|apply|verify
"""

import sys
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
import stage18d_engine as D  # noqa: E402

E = D.E
D.configure("stage18d")
SPEC = yaml.safe_load((E.PROJECT / "05-automation/config/stage18d-operational.yaml").read_text(encoding="utf-8"))
PE = SPEC["prefix_environment"]
VALID_PREFIX_STATUS = {"container", "active", "reserved", "deprecated"}


def plan_D0(L):
    P = E.Plan("D0")
    D.ensure_choice_set(P, L, PE["choice_set"], PE["choices"], "Deployment environment of address space (Stage 18D-0)")
    D.ensure_custom_field(P, L, "environment", {**PE["field"], "choice_set": PE["choice_set"]})
    cf_exists = any(c["name"] == "environment" for c in L["custom_fields"])
    for p in L["prefixes"]:
        tgt = f"{p['prefix']}|{(p.get('vrf') or {}).get('name', 'global')}"
        if not cf_exists:   # "(new) " placeholder -> deferred by the engine until the field exists (never sent)
            P.update("ipam/prefixes/", p, tgt, {"custom_fields": {"environment": "(new) cf:environment"}},
                     "environment (waits for custom field)")
            continue
        E.fill(P, "ipam/prefixes/", p, tgt, {"custom_fields": {"environment": PE["value"]}},
               f"environment {PE['value']} (config/topology.yaml project.environment=simulated)")
    return P


def prefix_report(L):
    pf = L["prefixes"]
    n = len(pf)
    owners = {o["name"]: o for o in L["owners"]}
    rows = []
    for p in pf:
        own = (p.get("owner") or {}).get("name")
        grp = ((owners.get(own) or {}).get("group") or {}).get("name")
        rows.append({"prefix": p["prefix"], "vrf": (p.get("vrf") or {}).get("name"), "role": (p.get("role") or {}).get("slug"),
                     "environment": E.cfv(p, "environment"), "owner": own, "administrative_domain": grp,
                     "tenant": (p.get("tenant") or {}).get("name"), "lifecycle_status": E.val(p.get("status")),
                     "change_reference": E.cfv(p, "change_ticket")})
    roleless = [r["prefix"] for r in rows if not r["role"]]
    s = {
        "prefixes": n,
        "with_owner": f"{sum(1 for r in rows if r['owner'])}/{n}",
        "with_administrative_domain": f"{sum(1 for r in rows if r['administrative_domain'] == PE['administrative_domain'])}/{n}",
        "with_environment": f"{sum(1 for r in rows if r['environment'] == PE['value'])}/{n}",
        "with_role": f"{n - len(roleless)}/{n}", "role_less": roleless,
        "with_valid_lifecycle_status": f"{sum(1 for r in rows if r['lifecycle_status'] in VALID_PREFIX_STATUS)}/{n}",
        "with_change_reference": f"{sum(1 for r in rows if r['change_reference'])}/{n}",
        "tenants": len(E.get_all('tenancy/tenants/')),
        "tenancy_classification": "NOT REQUIRED - single administrative domain (native owner group); no tenants manufactured",
    }
    full = lambda x: x.split("/")[0] == x.split("/")[1]  # noqa: E731
    ok = (full(s["with_owner"]) and full(s["with_administrative_domain"]) and full(s["with_environment"])
          and roleless == ["10.0.0.0/8"] and full(s["with_valid_lifecycle_status"]) and full(s["with_change_reference"]))
    return {"pass": ok, "summary": s, "rows": rows}


def validate(sub, L):
    rep = prefix_report(L)
    n = rep["summary"]["prefixes"]
    return {"pass": rep["pass"], "summary": rep["summary"], "detail": rep["rows"],
            "scope": {"unit": "prefixes with environment", "expected": n, "current": int(rep["summary"]["with_environment"].split("/")[0])}}


def canary_check(sub, L):
    p = next(x for x in L["prefixes"] if x["prefix"] == PE["canary_prefix"] and not x.get("vrf"))
    return E.cfv(p, "environment") == PE["value"]


def precheck(L):
    R = {"checks": {}, "facts": {}}
    ck, fx = R["checks"], R["facts"]
    rep = prefix_report(L)
    fx["before"] = rep["summary"]
    fx["audit52_rule_before"] = ('setrow("Prefix ownership / tenant / environment", "PARTIAL" if prefixes_with_owner else "MISSING") '
                                 '- fixed ceiling: never IMPLEMENTED, environment/lifecycle/change reference not measured')
    fx["environment_source"] = {f: yaml.safe_load((E.PROJECT / f"05-automation/config/{f}").read_text(encoding="utf-8"))["project"]["environment"]
                                for f in ("topology.yaml", "brick-architecture.yaml")}
    ck["environment_source_declared_simulated"] = set(fx["environment_source"].values()) == {"simulated"}
    ck["owner_on_all_prefixes"] = rep["summary"]["with_owner"] == f"{len(L['prefixes'])}/{len(L['prefixes'])}"
    ck["change_reference_on_all_prefixes"] = rep["summary"]["with_change_reference"] == f"{len(L['prefixes'])}/{len(L['prefixes'])}"
    ck["no_environment_field_yet_or_consistent"] = not any(c["name"] == "environment" for c in L["custom_fields"]) or \
        all(E.cfv(p, "environment") in (None, PE["value"]) for p in L["prefixes"])
    ck["owner_group_is_administrative_domain"] = all(((o.get("group") or {}).get("name") == PE["administrative_domain"]) for o in L["owners"])
    ck["no_tenants_exist"] = rep["summary"]["tenants"] == 0
    fx["missing_dimension"] = "environment (no field on ipam.prefix)"
    R["pass"] = all(ck.values())
    return R


STAGE = D.Stage(name="18D-0", prefix="18d0", order=SPEC["order_18d0"], change_references={"D0": SPEC["change_references"]["D0"]},
                plans={"D0": plan_D0}, validate=validate, canary_check=canary_check,
                canary={"P": set(), "D0": {PE["canary_prefix"]}}, precheck=precheck,
                actor="05-automation/61-stage18d0-prefix-governance.py")

if __name__ == "__main__":
    STAGE.main()
