"""
Stage 18D - operational foundations in the NetBox Source of Truth (gated: precheck -> plan -> canary -> apply -> verify).

  D1  operational schema: choice sets + custom fields (health, readiness, TT state/priority, replacement state, asset identity
      source, last health event), tag simulated-test-asset, inventory-item roles, two SIMULATED device types (+ templates)
  D2  simulated test assets for the DIMM / media scenarios (brownfield hypervisors/storage stay protected):
      2 devices (BRK-B01 R03/R04), BMC IP in the OOB /24, BMC -> OOB switch cable, PSU1 -> PDU-A, PSU2 -> PDU-B,
      4 inventory items each (DIMMs / disks). All labelled SIMULATED.
  D3  asset identity: native asset_tag = synthetic SIM-AT-BRK-B01-nnnn on the 20 operational devices + 2 simulated assets,
      asset_identity_source = simulated; native serial stays EMPTY (a synthetic id is never presented as a hardware serial)
  D4  health baseline: health_state = healthy, replacement_state = none, replacement_authorized = false (no SIMULATED_MONITORING
      event is open). readiness_state is NOT written here: only the readiness gate (63) may set it.

Create-missing / fill-empty only; DELETE refused; every write read back (stage18c_engine.execute_op).
Canary: D1 definitional objects; D2 dub-b01-r03-sim-cmp-01; D3/D4 dub-b01-r01-cs-a (simulated infrastructure).

Usage:  python 62-stage18d-operational-foundation.py --substage P --mode precheck
        python 62-stage18d-operational-foundation.py --substage D1 --mode plan|canary|apply|verify    (D1..D4)
"""

import sys
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
import stage18d_engine as D  # noqa: E402

E = D.E
D.configure("stage18d")
E.OBJ_TYPE.update({"dcim/interface-templates": "dcim.interfacetemplate"})
SPEC = yaml.safe_load((E.PROJECT / "05-automation/config/stage18d-operational.yaml").read_text(encoding="utf-8"))
CHG = SPEC["change_references"]
SIM = SPEC["sim_assets"]
CANARY_SIM = "dub-b01-r03-sim-cmp-01"
CANARY_DEV = "dub-b01-r01-cs-a"


def scope_devices(L):
    """20 operational devices (18C order) + the simulated test assets (config order)."""
    return E.operational_devices(L) + [L["dev"][n] for n in SIM if n in L["dev"]]


# ------------------------------------------------------------------ D1 schema
def plan_D1(L):
    P = E.Plan("D1")
    for name, choices in SPEC["choice_sets"].items():
        D.ensure_choice_set(P, L, name, choices, f"Stage 18D operational model: {name}")
    for name, spec in SPEC["custom_fields"].items():
        D.ensure_custom_field(P, L, name, spec)
    for slug, t in SPEC["tags"].items():
        if slug not in L["id"]["tag"]:
            P.create("extras/tags/", f"extras.tag:{slug}", {"name": t["name"], "slug": slug, "color": t["color"],
                                                           "description": t["description"]}, f"tag {slug}", True)
    for slug, r in SPEC["inventory_roles"].items():
        if slug not in L["id"]["inventory_role"]:
            P.create("dcim/inventory-item-roles/", f"dcim.inventoryitemrole:{slug}",
                     {"name": r["name"], "slug": slug, "color": r["color"], "description": "Stage 18D component role (SIMULATED assets)"},
                     f"inventory role {slug}", True)
    man = L["id"]["manufacturer"]["simulated-infrastructure"]
    for slug, t in SPEC["device_types"].items():
        dt = L["id"]["dtype"].get(slug)
        if dt is None:
            P.create("dcim/device-types/", f"dcim.devicetype:{slug}", {
                "manufacturer": man, "model": t["model"], "slug": slug, "u_height": t["u_height"], "airflow": t["airflow"],
                "is_full_depth": True, "comments": t["comments"], "cooling_method": "air"}, f"SIMULATED device type {slug}", True)
        dref = E.idref(L, "dtype", slug)
        have_pp = {x["name"] for x in L["pp_tpl"] if E.oid(x.get("device_type")) == dt}
        for pp in t["power_ports"]:
            if pp not in have_pp:
                P.create("dcim/power-port-templates/", f"dcim.devicetype:{slug}|{pp}",
                         {"device_type": dref, "name": pp, "type": "iec-60320-c14"}, f"power port template {pp}", True)
        have_if = {x["name"] for x in L["if_tpl"] if E.oid(x.get("device_type")) == dt}
        for i in t["interfaces"]:
            if i["name"] not in have_if:
                P.create("dcim/interface-templates/", f"dcim.devicetype:{slug}|{i['name']}",
                         {"device_type": dref, "name": i["name"], "type": i["type"], "mgmt_only": i["mgmt_only"]},
                         f"interface template {i['name']}", True)
    return P


# ------------------------------------------------------------------ D2 simulated test assets
def plan_D2(L):
    P = E.Plan("D2")
    tag_sim = E.idref(L, "tag", "simulated-test-asset")
    tag_res = E.idref(L, "tag", "research")
    for name, a in SIM.items():
        rack = L["rack"][a["rack"]]
        d = L["dev"].get(name)
        tgt = f"{name}|device"
        cf = {"brick_id": SPEC["brick"], "lifecycle_state": "active", "commissioning_state": "complete",
              "operational_owner": a["operational_owner"], "criticality": a["criticality"], "service_tier": a["service_tier"],
              "monitoring_profile": a["monitoring_profile"], "alerting_enabled": True, "power_redundancy_class": "dual_a_b",
              "management_method": "bmc", "console_required": False, "bmc_required": True, "desired_state": "present",
              "fabric_domain": "not_applicable", "automation_owner": "python", "change_ticket": CHG["D2"]}
        if d is None:
            P.create("dcim/devices/", tgt, {
                "name": name, "device_type": E.idref(L, "dtype", a["type"]), "role": E.idref(L, "role", a["role"]),
                "site": rack["site"]["id"], "location": E.oid(rack.get("location")), "rack": rack["id"], "position": a["position"],
                "face": "front", "status": "active", "airflow": "front-to-rear", "cooling_method": "air",
                "owner": L["id"]["owner"][a["owner"]], "tags": [tag_sim, tag_res], "custom_fields": cf,
                "description": "SIMULATED test asset for Stage 18E failure scenarios - not real hardware",
            }, f"simulated test asset {name}")
            continue
        if not any(t["slug"] == "simulated-test-asset" for t in d["tags"]):
            P.block(tgt, "tags", [t["slug"] for t in d["tags"]], "simulated-test-asset", "device with this name exists and is not a simulated asset")
            continue
        E.fill(P, "dcim/devices/", d, tgt, {"custom_fields": cf}, "fill-empty simulated asset metadata")
        bmc = E.comp(L, "interfaces", name).get("bmc0")
        if not bmc:
            P.block(tgt, "bmc0", None, "bmc0", "device type template did not create bmc0")
            continue
        ip = next((x for x in L["ips"] if x["address"] == a["bmc_ip"] and not x.get("vrf")), None)
        if ip is None:
            P.create("ipam/ip-addresses/", f"{name}|bmc-ip", {
                "address": a["bmc_ip"], "status": "active", "assigned_object_type": "dcim.interface", "assigned_object_id": bmc["id"],
                "owner": L["id"]["owner"]["Network Engineering"], "description": f"SIMULATED BMC address of {name}",
                "custom_fields": {"change_ticket": CHG["D2"], "automation_owner": "python"}}, f"BMC IP {a['bmc_ip']}")
        elif ip.get("assigned_object_id") != bmc["id"]:
            P.block(f"{name}|bmc-ip", "assigned_object", ip.get("assigned_object_id"), bmc["id"], "address already assigned elsewhere")
        else:
            E.fill(P, "dcim/devices/", d, f"{name}|primary_ip4", {"primary_ip4": ip["id"]}, "primary IPv4 = BMC address")
        sw, port = a["oob_switch"]
        swp = E.comp(L, "interfaces", sw).get(port)
        E.plan_cable(P, CHG["D2"], f"{name}|bmc-cable", "dcim.interface", bmc, "dcim.interface", swp, "cat6",
                     f"SIM-B01-BMC-{name.split('-')[-2].upper()}{name.split('-')[-1]}", L["id"]["owner"]["Network Engineering"],
                     f"SIMULATED BMC cable {name}:bmc0 -> {sw}:{port}")
        for psu, pdu in zip(("PSU1", "PSU2"), a["pdus"]):
            pp = E.comp(L, "power_ports", name).get(psu)
            out = E.comp(L, "power_outlets", pdu).get(a["pdu_outlet"])
            if not pp or not out:
                P.block(f"{name}|{psu}", "power", bool(pp), bool(out), "power port or PDU outlet missing")
                continue
            E.plan_cable(P, CHG["D2"], f"{name}|{psu}", "dcim.powerport", pp, "dcim.poweroutlet", out, "power",
                         f"SIM-B01-PWR-{name.split('-')[-2].upper()}{name.split('-')[-1]}-{psu}", L["id"]["owner"]["DCO Operations"],
                         f"SIMULATED power {name}:{psu} -> {pdu}:{a['pdu_outlet']}")
        inv = a["inventory"]
        have = {x["name"]: x for x in L["inventory_items"] if x["device"]["id"] == d["id"]}
        for item in inv["items"]:
            if item not in have:
                P.create("dcim/inventory-items/", f"{name}|{item}", {
                    "device": d["id"], "name": item, "role": E.idref(L, "inventory_role", inv["role"]), "status": "active",
                    "asset_tag": f"SIM-AT-{name.upper()}-{item}", "description": inv["description"], "discovered": False,
                    "custom_fields": {"asset_identity_source": "simulated"}}, f"SIMULATED component {item}")
        # contact assignment, same convention as the other DCO-owned compute/storage devices (owner desk, Operational Owner, primary)
        if not [x for x in L["assignments"] if x["object_type"] == "dcim.device" and x["object_id"] == d["id"]]:
            P.create("tenancy/contact-assignments/", f"{name}|contact", {
                "object_type": "dcim.device", "object_id": d["id"], "contact": L["id"]["contact"][f"{a['owner']} Desk"],
                "role": L["id"]["contact_role"]["operational-owner"], "priority": "primary"},
                f"operational owner contact {a['owner']} Desk")
    return P


def inv_ok(have, base):
    """All D2 components present; the only extras allowed are 18E replacement components '<original>-R<n>' (originals are
    retained as decommissioning, never deleted)."""
    import re
    return set(base) <= set(have) and all(re.fullmatch(r"(.+)-R\d+", x) and re.fullmatch(r"(.+)-R\d+", x).group(1) in base
                                           for x in set(have) - set(base))


# ------------------------------------------------------------------ D3 asset identity
def asset_tag(n):
    return SPEC["asset_tag_format"].format(brick=SPEC["brick"], n=n)


def plan_D3(L):
    P = E.Plan("D3")
    for n, d in enumerate(scope_devices(L), start=1):
        tgt = f"{(d.get('rack') or {}).get('name')}|{d['name']}"
        if d.get("serial"):
            P.block(tgt, "serial", d["serial"], "", "a serial exists - would need vendor verification; not touched")
        want = asset_tag(n)
        if d.get("asset_tag") and d["asset_tag"] != want:
            P.block(tgt, "asset_tag", d["asset_tag"], want, "asset tag holds a different value")
            continue
        E.fill(P, "dcim/devices/", d, tgt, {"asset_tag": want, "custom_fields": {"asset_identity_source": "simulated"}},
               "synthetic asset identity (SIM-AT-*); serial intentionally empty")
    return P


# ------------------------------------------------------------------ D4 health baseline
def plan_D4(L):
    P = E.Plan("D4")
    for d in scope_devices(L):
        E.fill(P, "dcim/devices/", d, f"{(d.get('rack') or {}).get('name')}|{d['name']}",
               {"custom_fields": {"health_state": "healthy", "replacement_state": "none", "replacement_authorized": False}},
               "health baseline: no open SIMULATED_MONITORING event; no replacement authorised")
    return P


PLANS = {"D1": plan_D1, "D2": plan_D2, "D3": plan_D3, "D4": plan_D4}
CANARY = {"P": set(), "D1": set(), "D2": {CANARY_SIM}, "D3": {CANARY_DEV}, "D4": {CANARY_DEV}}


def validate(sub, L):
    c = {}
    devs = scope_devices(L)
    if sub == "D1":
        c["choice_sets"] = {n: n in L["id"]["choice_set"] for n in SPEC["choice_sets"]}
        c["custom_fields"] = {n: any(x["name"] == n and all(o in x["object_types"] for o in s["object_types"]) for x in L["custom_fields"])
                              for n, s in SPEC["custom_fields"].items()}
        c["device_types"] = {s: s in L["id"]["dtype"] for s in SPEC["device_types"]}
        c["templates"] = {s: (sum(1 for x in L["pp_tpl"] if E.oid(x.get("device_type")) == L["id"]["dtype"].get(s)),
                              sum(1 for x in L["if_tpl"] if E.oid(x.get("device_type")) == L["id"]["dtype"].get(s))) for s in SPEC["device_types"]}
        c["pass"] = (all(c["choice_sets"].values()) and all(c["custom_fields"].values()) and all(c["device_types"].values())
                     and all(v == (2, 1) for v in c["templates"].values()) and "simulated-test-asset" in L["id"]["tag"]
                     and all(r in L["id"]["inventory_role"] for r in SPEC["inventory_roles"]))
        objs = (list(c["choice_sets"].values()) + list(c["custom_fields"].values()) + list(c["device_types"].values())
                + ["simulated-test-asset" in L["id"]["tag"]] + [r in L["id"]["inventory_role"] for r in SPEC["inventory_roles"]]
                + [v == (2, 1) for v in c["templates"].values()])
        c["scope"] = {"unit": "schema objects (choice sets, fields, types, templates, tag, roles)", "expected": len(objs), "current": sum(objs)}
    elif sub == "D2":
        rows = {}
        for name, a in SIM.items():
            d = L["dev"].get(name)
            if not d:
                rows[name] = {"exists": False}
                continue
            bmc = E.comp(L, "interfaces", name).get("bmc0") or {}
            p1 = E.power_path(L, E.comp(L, "power_ports", name).get("PSU1") or {})
            p2 = E.power_path(L, E.comp(L, "power_ports", name).get("PSU2") or {})
            inv = [x for x in L["inventory_items"] if x["device"]["id"] == d["id"]]
            rows[name] = {"exists": True, "rack_u": f"{d['rack']['name']}/U{d['position']}",
                          "simulated_tag": any(t["slug"] == "simulated-test-asset" for t in d["tags"]),
                          "primary_ip4": (d.get("primary_ip4") or {}).get("address"),
                          "bmc_cable": (bmc.get("cable") or {}).get("label"),
                          "psu1_feed_domain": p1 and p1.get("feed_failure_domain"), "psu2_feed_domain": p2 and p2.get("feed_failure_domain"),
                          "inventory_items": sorted(x["name"] for x in inv),
                          "contacts": sorted(f"{x['contact']['name']}/{(x.get('role') or {}).get('name')}" for x in L["assignments"]
                                             if x["object_type"] == "dcim.device" and x["object_id"] == d["id"])}
            r = rows[name]
            r["ok"] = (r["simulated_tag"] and r["primary_ip4"] == a["bmc_ip"] and bool(r["bmc_cable"]) and bool(r["contacts"])
                       and r["psu1_feed_domain"] == "a" and r["psu2_feed_domain"] == "b" and inv_ok(r["inventory_items"], a["inventory"]["items"]))
        c["assets"] = rows
        c["pass"] = all(r.get("ok") for r in rows.values())
        c["scope"] = {"unit": "simulated test assets fully modelled", "expected": len(SIM), "current": sum(bool(r.get("ok")) for r in rows.values())}
    elif sub == "D3":
        c["asset_tag_set"] = f"{sum(1 for d in devs if (d.get('asset_tag') or '').startswith('SIM-AT-'))}/{len(devs)}"
        c["asset_identity_source_simulated"] = f"{sum(1 for d in devs if E.cfv(d, 'asset_identity_source') == 'simulated')}/{len(devs)}"
        c["serial_empty"] = f"{sum(1 for d in devs if not d.get('serial'))}/{len(devs)}"
        good = [d for d in devs if (d.get("asset_tag") or "").startswith("SIM-AT-") and E.cfv(d, "asset_identity_source") == "simulated"
                and not d.get("serial")]
        c["scope"] = {"unit": "devices with synthetic asset identity (asset_tag SIM-AT-*, source simulated, serial empty)",
                      "expected": 22, "current": len(good)}
        c["pass"] = len(devs) == 22 and len(good) == 22
    elif sub == "D4":
        c["health_healthy"] = f"{sum(1 for d in devs if E.cfv(d, 'health_state') == 'healthy')}/{len(devs)}"
        c["replacement_none"] = f"{sum(1 for d in devs if E.cfv(d, 'replacement_state') == 'none')}/{len(devs)}"
        c["lifecycle_untouched_active"] = f"{sum(1 for d in devs if E.cfv(d, 'lifecycle_state') == 'active')}/{len(devs)}"
        c["replacement_authorized_false"] = f"{sum(1 for d in devs if E.cfv(d, 'replacement_authorized') is False)}/{len(devs)}"
        c["no_unresolved_tt"] = f"{sum(1 for d in devs if E.cfv(d, 'tt_state') in (None, 'closed'))}/{len(devs)}"
        c["readiness_not_promoted_before_gate"] = f"{sum(1 for d in devs if E.cfv(d, 'readiness_state') is None)}/{len(devs)}"
        c["last_health_event_synthetic_or_empty"] = f"{sum(1 for d in devs if E.cfv(d, 'last_health_event') in (None, '') or str(E.cfv(d, 'last_health_event')).startswith('EVT-18E-'))}/{len(devs)}"
        good = [d for d in devs if E.cfv(d, "health_state") == "healthy" and E.cfv(d, "replacement_state") == "none"
                and E.cfv(d, "replacement_authorized") is False and E.cfv(d, "tt_state") in (None, "closed")]
        c["scope"] = {"unit": "devices with healthy baseline (healthy, replacement none/false, no unresolved TT)", "expected": 22, "current": len(good)}
        c["pass"] = len(devs) == 22 and len(good) == 22
    return c


def canary_check(sub, L):
    if sub == "D1":
        return validate(sub, L)["pass"]
    if sub == "D2":
        return bool(validate(sub, L)["assets"].get(CANARY_SIM, {}).get("ok"))
    d = L["dev"][CANARY_DEV]
    if sub == "D3":
        return (d.get("asset_tag") or "").startswith("SIM-AT-") and not d.get("serial")
    if sub == "D4":
        return E.cfv(d, "health_state") == "healthy" and E.cfv(d, "replacement_authorized") is False
    return False


def precheck(L):
    R = {"checks": {}, "facts": {}}
    ck, fx = R["checks"], R["facts"]
    ops = E.operational_devices(L)
    ck["operational_devices_20"] = len(ops) == 20
    ck["no_serials_on_scope"] = all(not d.get("serial") for d in ops)
    ck["no_asset_tags_yet_or_sim"] = all(not d.get("asset_tag") or d["asset_tag"].startswith("SIM-AT-") for d in ops)
    ck["sim_names_free_or_sim"] = all(n not in L["dev"] or any(t["slug"] == "simulated-test-asset" for t in L["dev"][n]["tags"]) for n in SIM)
    ips = {x["address"] for x in L["ips"] if not x.get("vrf")}
    sim_ips = {x["address"] for x in L["ips"] if ((x.get("assigned_object") or {}).get("device") or {}).get("name") in SIM}
    fx["bmc_ips"] = {n: a["bmc_ip"] for n, a in SIM.items()}
    ck["bmc_ips_free"] = all(a["bmc_ip"] not in ips or a["bmc_ip"] in sim_ips for a in SIM.values())
    used = {}
    for n, a in SIM.items():
        sw, port = a["oob_switch"]
        swp = E.comp(L, "interfaces", sw).get(port) or {}
        used[f"{sw}:{port}"] = (swp.get("cable") or {}).get("label")
        for pdu in a["pdus"]:
            o = E.comp(L, "power_outlets", pdu).get(a["pdu_outlet"]) or {}
            used[f"{pdu}:{a['pdu_outlet']}"] = (o.get("cable") or {}).get("label")
    fx["termination_state"] = used
    ck["terminations_free_or_sim"] = all(v is None or str(v).startswith("SIM-B01-") for v in used.values())
    rack_u = {}
    for n, a in SIM.items():
        h = SPEC["device_types"][a["type"]]["u_height"]
        want = set(range(a["position"], a["position"] + h))
        occ = [x["name"] for x in L["devices"] if (x.get("rack") or {}).get("name") == a["rack"] and x["name"] != n and x.get("position")
               and set(range(int(float(x["position"])), int(float(x["position"]) + next(t["u_height"] for t in L["dtypes"] if t["id"] == x["device_type"]["id"])))) & want]
        rack_u[n] = occ
    fx["rack_u_conflicts"] = rack_u
    ck["rack_u_free"] = not any(rack_u.values())
    existing = {"health_state", "readiness_state", "tt_state", "tt_priority", "replacement_state", "asset_identity_source", "last_health_event"}
    fx["existing_conflicting_fields"] = sorted(existing & {c["name"] for c in L["custom_fields"]})
    fx["reused_existing_fields"] = ["incident_ticket (TT id)", "replacement_ticket", "replacement_authorized",
                                    "lifecycle_state (untouched)", "commissioning_state (untouched)", "native asset_tag", "native serial (kept empty)"]
    fx["existing_choice_sets_reconciled"] = {
        "DC Lifecycle State": "asset lifecycle - has 'degraded'/'maintenance' but is asset lifecycle, not condition -> not reused for health",
        "DC Commissioning State": "deployment readiness of a build -> not reused for readiness gate result",
        "Desired State": "intent (present/drained) -> not changed by workflows"}
    R["pass"] = all(ck.values())
    return R


STAGE = D.Stage(name="18D", prefix="18d", order=SPEC["order_18d"], change_references={k: CHG[k] for k in ("D1", "D2", "D3", "D4")},
                plans=PLANS, validate=validate, canary_check=canary_check, canary=CANARY, precheck=precheck,
                actor="05-automation/62-stage18d-operational-foundation.py")

if __name__ == "__main__":
    STAGE.main()
