"""
Stage 18F - physical media, optics, patching, DCI / cross-connect and conceptual optical transport (SIMULATED, bounded).

  P   18F-0 read-only precheck: BRK-B01 media audit (console / OOB / 25G / 100G, interface types, cable media, SMF-OS2 links,
      RJ45 misuse, speed/media mismatches, generic types), existing circuits / providers / front+rear ports / inventory /
      modules, 18D + 18E final validations, T01-T10, deletes, brownfield and the 18D-r2 protected baseline.
  F1  reusable model (only what a live object or validation needs): tag sim-dci, 3 device roles, inventory role Optical
      Transceiver, 4 SIMULATED device types (+ interface / rear-port / front-port templates with native port mappings),
      provider SIM-CARRIER-A, circuit type, remote site SIM Remote Data Centre.
  F2  14 SIMULATED devices (local DCI routers, patch panels, muxponders, DWDM mux/demux; remote equivalents), synthetic asset
      tags SIM-AT-DCI-nnnn (serial empty), owner + contact, health baseline. readiness_state is written by G only.
  F3  patching canary (path A only): router interface -> patch lead -> SIM-PP-A front -> rear -> MPO backbone -> SIM-PP-B rear ->
      front -> patch lead -> muxponder client.
  F4  DCI: circuits SIM-DCI-PRIMARY / SIM-DCI-SECONDARY (provider SIM-CARRIER-A), A/Z terminations with cross-connect id and
      demarcation (native xconnect_id / pp_info), DWDM channel / line / cross-connect cables for paths A and B.
  F5  optics: generic-class inventory items (role Optical Transceiver) linked natively to their interfaces.
  G   DCI path readiness gate (the only writer of readiness_state on 18F devices).

Gated like 18D: precheck -> plan -> canary -> apply -> verify -> idempotency, create-missing / fill-empty, DELETE refused,
read-back on every write, mode-aware fail-closed results (stage18d_engine.compute_result), 18D-r2 invariants on every run.

Usage:  python 66-stage18f-physical-media-dci.py --substage P --mode precheck
        python 66-stage18f-physical-media-dci.py --substage F1 --mode plan|canary|apply|verify|idempotency   (F1..F5, G)
"""

import json
import re
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import stage18f_paths as FP  # noqa: E402

D, E, SPEC = FP.D, FP.E, FP.SPEC
D.configure("stage18f")
CHG = SPEC["change_references"]
TAG = SPEC["tag"]
ORDER = ["P", "F1", "F2", "F3", "F4", "F5", "G"]
_d18_inv_ok = D.inv_ok


def inv_ok_18f(b, a):
    """18D-r2 invariants + Stage 18F creates no IP address at all."""
    return {**_d18_inv_ok(b, a), "ip_address_count_unchanged": b["ip_address_count"] == a["ip_address_count"]}


E.inv_ok = inv_ok_18f


def latest(glob, folder):
    f = sorted((E.PROJECT / "07-testing/raw" / folder).glob(glob))
    return (json.loads(f[-1].read_text(encoding="utf-8")), f[-1].name) if f else (None, None)


# ------------------------------------------------------------------ P: 18F-0 read-only precheck
def precheck(L):
    brk = [d for d in L["devices"] if E.cfv(d, "brick_id") == "BRK-B01"]
    ids = {d["id"] for d in brk}
    roles = {d["id"]: d["role"]["slug"] for d in brk}
    cab = {c["id"]: c for c in L["cables"]}
    ifs = [i for i in L["interfaces"] if i["device"]["id"] in ids]
    cps = [c for c in L["console_ports"] if c["device"]["id"] in ids]
    csps = [c for c in L["console_server_ports"] if c["device"]["id"] in ids]
    ctype = lambda x: (cab.get(E.oid(x.get("cable"))) or {}).get("type") or None  # noqa: E731
    oob = [i for i in ifs if i["name"] in ("mgmt0", "bmc0") or roles[i["device"]["id"]] == "management-switch"]
    prod = [i for i in ifs if i["name"].startswith("Ethernet")]
    audit = FP.media_audit(L, ids)
    fabric = [c for c in L["cables"] if str(c.get("label") or "").startswith(("BRK-B01-A-", "BRK-B01-B-"))]
    v18d, n18d = latest("18d-final-validation-*.json", "stage18d")
    v18e, n18e = latest("18de-final-validation-*.json", "stage18e")
    base = sorted((E.PROJECT / "07-testing/raw/stage18d").glob("18d0-P-precheck-*.json"))[0]
    base_inv = json.loads(base.read_text(encoding="utf-8"))["invariants"]
    inv = E.invariants(L)
    _, b2_sha, b2_name = D.baseline_r2()
    collisions = {
        "devices": [n for n in SPEC["devices"] if n in L["dev"] and not FP.is_18f(L["dev"][n])],
        "circuits": [c for c in SPEC["circuits"] if c in L["circuit"] and L["circuit"][c]["provider"]["name"] != SPEC["provider"]["name"]],
        "site": [s["slug"] for s in L["sites"] if s["slug"] == SPEC["remote_site"]["slug"] and not any(t["slug"] == TAG for t in s["tags"])],
    }
    rack_free = {}
    for n, d in SPEC["devices"].items():
        if d.get("rack") and n not in L["dev"]:
            rk = L["rack"].get(d["rack"])
            occ = [x["name"] for x in L["devices"] if rk and E.oid(x.get("rack")) == rk["id"] and x.get("position") == d["position"]]
            rack_free[f"{d['rack']} U{d['position']}"] = bool(rk) and not occ
    facts = {
        "brk_b01_devices": len(brk),
        "console_ports": {"count": len(cps), "types": dict(Counter(E.val(c["type"]) for c in cps)),
                          "cabled": sum(1 for c in cps if c.get("cable")), "cable_types": dict(Counter(ctype(c) for c in cps if c.get("cable")))},
        "console_server_ports": {"count": len(csps), "cabled": sum(1 for c in csps if c.get("cable"))},
        "oob_interfaces": {"count": len(oob), "types": dict(Counter(E.val(i["type"]) for i in oob)),
                           "cabled": sum(1 for i in oob if i.get("cable")), "cable_types": dict(Counter(ctype(i) for i in oob if i.get("cable")))},
        "interfaces_25g": {"count": sum(1 for i in ifs if E.val(i["type"]) == "25gbase-x-sfp28"),
                           "cabled": sum(1 for i in ifs if E.val(i["type"]) == "25gbase-x-sfp28" and i.get("cable"))},
        "interfaces_100g": {"count": sum(1 for i in ifs if E.val(i["type"]) == "100gbase-x-qsfp28"),
                            "cabled": sum(1 for i in ifs if E.val(i["type"]) == "100gbase-x-qsfp28" and i.get("cable"))},
        "interface_type_values": audit["interface_types"],
        "interface_speed_field_set": sum(1 for i in ifs if i.get("speed")),
        "cable_media_all": dict(Counter(c.get("type") or "untyped" for c in L["cables"])),
        "smf_os2_links": {"count": sum(1 for c in L["cables"] if c.get("type") == "smf-os2"),
                          "fabric_cables_28_all_smf_os2": len(fabric) == 28 and all(c.get("type") == "smf-os2" for c in fabric)},
        "production_links_using_rj45": [f for f in audit["findings"] if "RJ45" in f["finding"]],
        "speed_media_mismatches": [f for f in audit["findings"] if "RJ45" not in f["finding"] and "generic" not in f["finding"]],
        "generic_interface_types": [f for f in audit["findings"] if "generic" in f["finding"]],
        "production_interfaces_cabled_coherent": f"{sum(1 for i in prod if i.get('cable') and not FP.media_finding(SPEC['media_rules'], E.val(i['type']), ctype(i) or ''))}"
                                                 f"/{sum(1 for i in prod if i.get('cable'))}",
        "existing": {"providers": len(L["providers"]), "circuits": len(L["circuits"]), "front_ports": len(L["front_ports"]),
                     "rear_ports": len(L["rear_ports"]), "inventory_items": len(L["inventory_items"]),
                     "inventory_by_device": dict(Counter(x["device"]["name"] for x in L["inventory_items"])),
                     "module_bays": len(L["module_bays"]), "device_bays": len(L["device_bays"]), "sites": [s["name"] for s in L["sites"]]},
        "validation_18d": {"evidence": n18d, "result": (v18d or {}).get("result")},
        "validation_18e": {"evidence": n18e, "result": (v18e or {}).get("result")},
        "baselines": {"18d0_precheck": base.name, "r2": b2_name},
        "name_collisions": collisions, "planned_rack_positions_free": rack_free,
        "metadata_assessment": ("Coherent: production fabric = 100G QSFP28 on SMF-OS2 (28/28), OOB = 1000BASE-T on Cat6, console = RJ45 "
                                "serial on Cat6, no RJ45 on production links, no generic types. Incomplete but not inaccurate: native "
                                "interface `speed` unset (type implies speed) and no optic/length on fabric links - NOT corrected: these "
                                "objects are in the 18D-r2 protected set (any save moves last_updated) and no inaccuracy exists."),
    }
    checks = {
        "18d_final_validation_pass": (v18d or {}).get("result") == "PASS",
        "18e_final_validation_pass": (v18e or {}).get("result") == "PASS",
        "t01_t10_unchanged": E.t_ok(inv) and inv["canonical_address_set_sha256"] == base_inv["canonical_address_set_sha256"] and inv["canonical_count"] == 120,
        "delete_count_unchanged_291": inv["changelog_deletes"] == base_inv["changelog_deletes"] == 291,
        "brownfield_unchanged_since_18d0": inv["brownfield_sha256"] == base_inv["brownfield_sha256"],
        "protected_equals_r2_baseline": inv["protected_sha256"] == b2_sha,
        "no_rj45_on_production_links": not facts["production_links_using_rj45"],
        "no_speed_media_mismatch": not facts["speed_media_mismatches"],
        "no_name_collisions": not any(collisions.values()),
        "planned_rack_positions_free": all(rack_free.values()),
    }
    return {"checks": checks, "facts": facts, "pass": all(checks.values())}


# ------------------------------------------------------------------ F1 reusable model
def plan_F1(L):
    P = E.Plan("F1")
    if TAG not in L["id"]["tag"]:
        t = SPEC["tag_def"]
        P.create("extras/tags/", f"extras.tag:{TAG}", {"name": t["name"], "slug": TAG, "color": t["color"], "description": t["description"]},
                 f"tag {TAG}", True)
    for slug, r in SPEC["device_roles"].items():
        if slug not in L["id"]["role"]:
            P.create("dcim/device-roles/", f"dcim.devicerole:{slug}", {"name": r["name"], "slug": slug, "color": r["color"],
                                                                      "description": r["description"]}, f"device role {slug}", True)
    ir = SPEC["inventory_role"]
    if ir["slug"] not in L["id"]["inventory_role"]:
        P.create("dcim/inventory-item-roles/", f"dcim.inventoryitemrole:{ir['slug']}",
                 {"name": ir["name"], "slug": ir["slug"], "color": ir["color"], "description": "Stage 18F pluggable optic (generic class, SIMULATED)"},
                 f"inventory role {ir['slug']}", True)
    man = L["id"]["manufacturer"]["simulated-infrastructure"]
    for slug, t in SPEC["device_types"].items():
        dt = L["id"]["dtype"].get(slug)
        if dt is None:
            P.create("dcim/device-types/", f"dcim.devicetype:{slug}", {
                "manufacturer": man, "model": t["model"], "slug": slug, "u_height": t["u_height"], "is_full_depth": False,
                "comments": t["comments"], "tags": [E.idref(L, "tag", TAG)]}, f"SIMULATED device type {slug}", True)
            continue
        have_if = {x["name"] for x in L["if_tpl"] if E.oid(x.get("device_type")) == dt}
        for i in t.get("interfaces", []):
            if i["name"] not in have_if:
                P.create("dcim/interface-templates/", f"dcim.devicetype:{slug}|if:{i['name']}",
                         {"device_type": dt, "name": i["name"], "type": i["type"], "mgmt_only": False, "description": i["description"]},
                         f"interface template {i['name']}", True)
        rps = {x["name"]: x for x in L["rp_tpl"] if E.oid(x.get("device_type")) == dt}
        for r in t.get("rear_ports", []):
            if r["name"] not in rps:
                P.create("dcim/rear-port-templates/", f"dcim.devicetype:{slug}|rp:{r['name']}",
                         {"device_type": dt, "name": r["name"], "type": r["type"], "positions": r["positions"], "description": r["description"]},
                         f"rear port template {r['name']} ({r['positions']} positions)", True)
        have_fp = {x["name"] for x in L["fp_tpl"] if E.oid(x.get("device_type")) == dt}
        for f in front_port_specs(t):
            if f["name"] in have_fp:
                continue
            rp = rps.get(f["rear_port"])
            if rp is None:
                continue                                   # rear port template first (next pass)
            P.create("dcim/front-port-templates/", f"dcim.devicetype:{slug}|fp:{f['name']}",
                     {"device_type": dt, "name": f["name"], "type": f["type"], "positions": 1, "description": f.get("description", ""),
                      "rear_ports": [{"position": 1, "rear_port": rp["id"], "rear_port_position": f["position"]}]},
                     f"front port template {f['name']} -> {f['rear_port']} position {f['position']}", True)
    pv = SPEC["provider"]
    if pv["slug"] not in L["id"]["provider"]:
        P.create("circuits/providers/", f"circuits.provider:{pv['slug']}", {"name": pv["name"], "slug": pv["slug"], "description": pv["description"],
                                                                            "tags": [E.idref(L, "tag", TAG)]}, "SIMULATED provider", True)
    ct = SPEC["circuit_type"]
    if ct["slug"] not in L["id"]["circuit_type"]:
        P.create("circuits/circuit-types/", f"circuits.circuittype:{ct['slug']}", {"name": ct["name"], "slug": ct["slug"],
                                                                                   "description": ct["description"]}, "circuit type", True)
    rs = SPEC["remote_site"]
    if rs["slug"] not in L["id"]["site"]:
        P.create("dcim/sites/", f"dcim.site:{rs['slug']}", {"name": rs["name"], "slug": rs["slug"], "status": "active",
                                                            "description": rs["description"], "tags": [E.idref(L, "tag", TAG)]},
                 "SIMULATED remote site (circuit Z end)", True)
    return P


def front_port_specs(t):
    res = []
    for f in t.get("front_ports", []):
        if "position_range" in f:
            a, b = f["position_range"]
            res += [{"name": f["name"].format(n=n), "type": f["type"], "rear_port": f["rear_port"], "position": n} for n in range(a, b + 1)]
        else:
            res.append(f)
    return res


# ------------------------------------------------------------------ F2 devices
def local_site_id(L):
    return next(s["id"] for s in L["sites"] if s["name"] == SPEC["local_site"])


def device_cf(name, d):
    return {"brick_id": SPEC["brick"], "lifecycle_state": "active", "commissioning_state": "complete",
            "operational_owner": "dco" if d["owner"] == "DCO Operations" else "network", "criticality": d["criticality"],
            "monitoring_profile": "network", "alerting_enabled": True, "desired_state": "present", "automation_owner": "python",
            "fabric_domain": "not_applicable", "failure_domain": d["path"].lower(), "console_required": False,
            "asset_identity_source": "simulated", "change_ticket": CHG["F2"]}


# Operational baseline written ONLY at creation (like 18D-4). Afterwards these fields belong to the 18F-8 workflow (and
# readiness_state to G): F2 never fill-patches them and its validator accepts every legitimate post-workflow terminal state.
OPERATIONAL_BASELINE = {"health_state": "healthy", "replacement_state": "none", "replacement_authorized": False}
OPERATIONAL_ALLOWED = {"health_state": ("healthy",), "replacement_state": ("none", "return_to_service"),
                       "replacement_authorized": (False, True)}


def asset_tag(n):
    return SPEC["asset_tag_format"].format(n=n)


def plan_F2(L):
    P = E.Plan("F2")
    for n, (name, d) in enumerate(SPEC["devices"].items(), start=1):
        dev = L["dev"].get(name)
        tgt = f"{name}|device"
        if dev is None:
            payload = {"name": name, "device_type": E.idref(L, "dtype", d["type"]), "role": E.idref(L, "role", d["role"]),
                       "status": "active", "owner": L["id"]["owner"][d["owner"]], "asset_tag": asset_tag(n),
                       "tags": [E.idref(L, "tag", TAG), L["id"]["tag"]["research"]], "custom_fields": {**device_cf(name, d), **OPERATIONAL_BASELINE},
                       "description": f"SIMULATED Stage 18F DCI path {d['path']} object - not real hardware"}
            if d["site"] == "remote":
                payload["site"] = E.idref(L, "site", SPEC["remote_site"]["slug"])
            else:
                rk = L["rack"][d["rack"]]
                payload.update(site=rk["site"]["id"], location=E.oid(rk.get("location")), rack=rk["id"], position=d["position"], face="front")
            P.create("dcim/devices/", tgt, payload, f"SIMULATED {d['role']} {name}")
            continue
        if not FP.is_18f(dev):
            P.block(tgt, "brick_id", E.cfv(dev, "brick_id"), SPEC["brick"], "device with this name exists outside Stage 18F")
            continue
        E.fill(P, "dcim/devices/", dev, tgt, {"asset_tag": asset_tag(n), "custom_fields": device_cf(name, d)}, "fill-empty 18F device metadata")
        if not [x for x in L["assignments"] if x["object_type"] == "dcim.device" and x["object_id"] == dev["id"]]:
            P.create("tenancy/contact-assignments/", f"{name}|contact", {
                "object_type": "dcim.device", "object_id": dev["id"], "contact": L["id"]["contact"][f"{d['owner']} Desk"],
                "role": L["id"]["contact_role"]["operational-owner"], "priority": "primary"}, f"operational owner contact {d['owner']} Desk")
    return P


# ------------------------------------------------------------------ F3 / F4 cables + circuits
def plan_cables(P, L, sub):
    owner = L["id"]["owner"]["DCO Operations"]
    for label, c in SPEC["cables"].items():
        if c["sub"] != sub:
            continue
        at, a = FP.endpoint(L, c["a"])
        bt, b = FP.endpoint(L, c["b"])
        tgt = f"{label}|cable"
        if a is None or b is None:
            continue                                        # endpoint created in an earlier pass / substage
        existing = next((x for x in L["cables"] if x.get("label") == label), None)
        if existing:
            ok = sorted((t["object_type"], t["object_id"]) for t in existing["a_terminations"] + existing["b_terminations"]) == \
                sorted([(at, a["id"]), (bt, b["id"])])
            if not ok:
                P.block(tgt, "terminations", "different", [c["a"], c["b"]], "cable label exists with other terminations")
            continue
        if a.get("cable") or b.get("cable"):
            P.block(tgt, "cable", {"a": E.oid(a.get("cable")), "b": E.oid(b.get("cable"))}, label, "termination already cabled - conflict")
            continue
        payload = {"a_terminations": [{"object_type": at, "object_id": a["id"]}], "b_terminations": [{"object_type": bt, "object_id": b["id"]}],
                   "type": c["type"], "status": "connected", "label": label, "owner": owner, "tags": [L["id"]["tag"][TAG]],
                   "description": f"SIMULATED {c['descr']}", "custom_fields": {"change_ticket": CHG[sub]}}
        if c.get("length"):
            payload.update(length=c["length"], length_unit="m")
        P.create("dcim/cables/", tgt, payload, f"SIMULATED {c['descr']}")


def plan_F3(L):
    P = E.Plan("F3")
    plan_cables(P, L, "F3")
    return P


def plan_F4(L):
    P = E.Plan("F4")
    sites = {"local": local_site_id(L), "remote": L["id"]["site"].get(SPEC["remote_site"]["slug"])}
    for cid, c in SPEC["circuits"].items():
        circ = L["circuit"].get(cid)
        if circ is None:
            P.create("circuits/circuits/", f"{cid}|circuit", {
                "cid": cid, "provider": L["id"]["provider"][SPEC["provider"]["slug"]], "type": L["id"]["circuit_type"][SPEC["circuit_type"]["slug"]],
                "status": "active", "description": c["description"], "owner": L["id"]["owner"]["Network Engineering"],
                "tags": [L["id"]["tag"][TAG]],
                "custom_fields": {"criticality": "high", "operational_owner": "network", "change_ticket": CHG["F4"]}}, f"SIMULATED circuit {cid}")
            continue
        for side, t in c["terminations"].items():
            if FP.term(L, cid, side) is None:
                P.create("circuits/circuit-terminations/", f"{cid}|term-{side}", {
                    "circuit": circ["id"], "term_side": side, "termination_type": "dcim.site", "termination_id": sites[t["site"]],
                    "xconnect_id": t["xconnect_id"], "pp_info": t["pp_info"], "tags": [L["id"]["tag"][TAG]],
                    "description": f"SIMULATED {'local' if side == 'A' else 'remote'} demarcation of {cid}"}, f"circuit termination {cid} {side}")
    plan_cables(P, L, "F4")
    return P


# ------------------------------------------------------------------ F5 optics
def optic_name(o):
    return f"OPT-{o['interface']}"


def plan_F5(L):
    P = E.Plan("F5")
    for o in SPEC["optics"]:
        dev = L["dev"].get(o["device"])
        iface = E.comp(L, "interfaces", o["device"]).get(o["interface"])
        if not dev or not iface:
            P.block(f"{o['device']}|{optic_name(o)}", "interface", None, o["interface"], "device/interface missing")
            continue
        have = next((x for x in L["inventory_items"] if x["device"]["id"] == dev["id"] and x["name"] == optic_name(o)), None)
        if have:
            if have.get("component_id") != iface["id"]:
                P.block(f"{o['device']}|{optic_name(o)}", "component", have.get("component_id"), iface["id"], "optic linked elsewhere")
            continue
        cl = SPEC["optic_classes"][o["class"]]
        P.create("dcim/inventory-items/", f"{o['device']}|{optic_name(o)}", {
            "device": dev["id"], "name": optic_name(o), "label": o["class"], "role": E.idref(L, "inventory_role", SPEC["inventory_role"]["slug"]),
            "status": "active", "component_type": "dcim.interface", "component_id": iface["id"],
            "asset_tag": f"SIM-AT-OPT-{o['device'].upper()}-{o['interface']}", "discovered": False, "description": cl["description"],
            "tags": [L["id"]["tag"][TAG]], "custom_fields": {"asset_identity_source": "simulated"}}, f"SIMULATED optic {o['class']}")
    return P


# ------------------------------------------------------------------ G path readiness gate
def evaluate(L):
    ms_a = FP.current_measurement_set(L)
    st = {"A": FP.path_status(L, "A", ms_a), "B": FP.path_status(L, "B")}
    dev = {}
    for name, d in SPEC["devices"].items():
        dev[name] = st[d["path"]]
    return st, dev


def plan_G(L):
    P = E.Plan("G")
    _, dev = evaluate(L)
    for name, r in dev.items():
        d = L["dev"].get(name)
        if d is None:
            continue
        want = "ready" if r["ready"] else "not_ready"
        if E.cfv(d, "readiness_state") != want:
            P.update("dcim/devices/", d, f"{name}|readiness", {"custom_fields": {"readiness_state": want}},
                     f"DCI path {r['path']} readiness: {want}" + (f" (failed: {', '.join(r['reasons'])})" if r["reasons"] else ""),
                     {"cf.readiness_state": E.cfv(d, "readiness_state")})
    return P


# ------------------------------------------------------------------ validation
def validate(sub, L):
    c = {}
    if sub == "F1":
        dts = {slug: L["id"]["dtype"].get(slug) for slug in SPEC["device_types"]}
        tpl = {}
        for slug, t in SPEC["device_types"].items():
            dt = dts[slug]
            ifs = {x["name"] for x in L["if_tpl"] if E.oid(x.get("device_type")) == dt}
            rps = {x["name"]: x for x in L["rp_tpl"] if E.oid(x.get("device_type")) == dt}
            fps = {x["name"]: x for x in L["fp_tpl"] if E.oid(x.get("device_type")) == dt}
            maps_ok = all(f["name"] in fps and [(E.oid(m["rear_port"]), m["rear_port_position"]) for m in fps[f["name"]].get("rear_ports") or []]
                          == [((rps.get(f["rear_port"]) or {}).get("id"), f["position"])] for f in front_port_specs(t))
            tpl[slug] = bool(dt) and {i["name"] for i in t.get("interfaces", [])} <= ifs and \
                all(r["name"] in rps and rps[r["name"]]["positions"] == r["positions"] for r in t.get("rear_ports", [])) and maps_ok
        c["device_types_with_templates_and_port_mappings"] = tpl
        c["roles"] = {s: s in L["id"]["role"] for s in SPEC["device_roles"]}
        c["tag"] = TAG in L["id"]["tag"]
        c["inventory_role"] = SPEC["inventory_role"]["slug"] in L["id"]["inventory_role"]
        c["provider"] = SPEC["provider"]["slug"] in L["id"]["provider"]
        c["circuit_type"] = SPEC["circuit_type"]["slug"] in L["id"]["circuit_type"]
        c["remote_site"] = SPEC["remote_site"]["slug"] in L["id"]["site"]
        c["no_cisco_dell_type_used"] = all(t["manufacturer"]["slug"] == "simulated-infrastructure" for t in L["dtypes"] if t["slug"] in SPEC["device_types"])
        items = list(tpl.values()) + list(c["roles"].values()) + [c[k] for k in ("tag", "inventory_role", "provider", "circuit_type", "remote_site",
                                                                                   "no_cisco_dell_type_used")]
        c["scope"] = {"unit": "F1 model objects", "expected": len(items), "current": sum(bool(x) for x in items)}
        c["pass"] = all(items)
    elif sub == "F2":
        rows = {}
        assigned = {a["object_id"] for a in L["assignments"] if a["object_type"] == "dcim.device"}
        for n, (name, d) in enumerate(SPEC["devices"].items(), start=1):
            dev = L["dev"].get(name)
            if not dev:
                rows[name] = False
                continue
            want_cf = device_cf(name, d)
            rows[name] = (FP.is_18f(dev) and dev.get("asset_tag") == asset_tag(n) and not dev.get("serial")
                          and all(E.cfv(dev, k) == v for k, v in want_cf.items())
                          and all(E.cfv(dev, k) in ok_vals for k, ok_vals in OPERATIONAL_ALLOWED.items())
                          and (E.cfv(dev, "replacement_state") == "none") == (E.cfv(dev, "replacement_authorized") is False)
                          and dev["device_type"]["slug"] == d["type"] and dev["role"]["slug"] == d["role"]
                          and (dev.get("owner") or {}).get("name") == d["owner"] and dev["id"] in assigned
                          and any(t["slug"] == TAG for t in dev["tags"])
                          and ((d["site"] == "remote" and dev["site"]["slug"] == SPEC["remote_site"]["slug"] and not dev.get("rack"))
                               or (d["site"] == "local" and (dev.get("rack") or {}).get("name") == d["rack"] and dev.get("position") == d["position"])))
        exp_fp = {n: len(front_port_specs(SPEC["device_types"][d["type"]])) for n, d in SPEC["devices"].items()}
        c["front_ports_instantiated"] = {n: len(E.comp(L, "front_ports", n)) == k for n, k in exp_fp.items()}
        c["devices"] = rows
        c["scope"] = {"unit": "18F devices complete", "expected": len(rows), "current": sum(rows.values())}
        c["pass"] = all(rows.values()) and all(c["front_ports_instantiated"].values())
    elif sub in ("F3", "F4"):
        rows = {}
        for label, cb in SPEC["cables"].items():
            if cb["sub"] != sub:
                continue
            x = next((y for y in L["cables"] if y.get("label") == label), None)
            at, a = FP.endpoint(L, cb["a"])
            bt, b = FP.endpoint(L, cb["b"])
            rows[label] = bool(x and a and b) and x.get("type") == cb["type"] and sorted(
                (t["object_type"], t["object_id"]) for t in x["a_terminations"] + x["b_terminations"]) == sorted([(at, a["id"]), (bt, b["id"])])
        if sub == "F3":
            seg = SPEC["paths"]["A"]["segments"][0]
            s = FP.trace_segment(L, seg)
            c["patch_trace"] = s
            c["patch_trace_end_to_end"] = FP.segment_ok(s, seg) and [h[1] for h in s["hops"]].count("frontport") == 2 \
                and [h[1] for h in s["hops"]].count("rearport") == 2
            rows["native_trace_interface_to_interface"] = c["patch_trace_end_to_end"]
        else:
            for cid, cc in SPEC["circuits"].items():
                circ = L["circuit"].get(cid)
                for side, t in cc["terminations"].items():
                    tt = FP.term(L, cid, side)
                    rows[f"{cid}:{side}"] = bool(circ and tt) and tt.get("xconnect_id") == t["xconnect_id"] and bool(tt.get("cable"))
            for pn in ("A", "B"):
                seg = SPEC["paths"][pn]["segments"][1]
                s = FP.trace_segment(L, seg)
                c[f"transport_trace_{pn}"] = s
                rows[f"transport_trace_{pn}"] = FP.segment_ok(s, seg)
        c["items"] = rows
        c["scope"] = {"unit": f"{sub} cables/terminations/traces valid", "expected": len(rows), "current": sum(rows.values())}
        c["pass"] = all(rows.values())
    elif sub == "F5":
        rows = {}
        for o in SPEC["optics"]:
            items = FP.optic_on(L, o["device"], o["interface"], active_only=False)
            mine = [x for x in items if x["name"] == optic_name(o) or re.fullmatch(re.escape(optic_name(o)) + r"-R\d+", x["name"])]
            active = [x for x in mine if E.val(x.get("status")) == "active"]
            rows[f"{o['device']}:{o['interface']}"] = (len(active) == 1 and active[0].get("label") == o["class"] and not active[0].get("serial")
                                                       and not active[0].get("part_id") and E.cfv(active[0], "asset_identity_source") == "simulated")
        c["items"] = rows
        c["scope"] = {"unit": "path interfaces with exactly one active generic-class optic", "expected": len(rows), "current": sum(rows.values())}
        c["pass"] = all(rows.values())
    elif sub == "G":
        st, dev = evaluate(L)
        rows = {n: (E.cfv(L["dev"][n], "readiness_state") == ("ready" if r["ready"] else "not_ready")) for n, r in dev.items() if n in L["dev"]}
        c["paths"] = {k: {"ready": v["ready"], "reasons": v["reasons"], "checks": v["checks"], "measurement_set": v["measurement_set"]}
                      for k, v in st.items()}
        c["devices_consistent"] = rows
        c["scope"] = {"unit": "18F devices whose readiness_state equals the path gate", "expected": len(SPEC["devices"]), "current": sum(rows.values())}
        c["pass"] = len(rows) == len(SPEC["devices"]) and all(rows.values())
    return c


def canary_check(sub, L):
    if sub == "F1":
        return all(validate("F1", L)["device_types_with_templates_and_port_mappings"].values())
    if sub in ("F2", "F5", "G"):
        dev = L["dev"].get("sim-dci-rtr-a")
        if sub == "F2":
            return bool(dev) and validate("F2", L)["devices"]["sim-dci-rtr-a"]
        if sub == "F5":
            return validate("F5", L)["items"]["sim-dci-rtr-a:qsfp28-0/0/0"]
        return bool(dev) and E.cfv(dev, "readiness_state") in ("ready", "not_ready")
    if sub == "F3":
        return validate("F3", L)["items"].get("SIM-DCI-A-PL-01", False)
    if sub == "F4":
        circ = L["circuit"].get("SIM-DCI-PRIMARY")
        return bool(circ) and bool(FP.term(L, "SIM-DCI-PRIMARY", "A")) and bool(FP.term(L, "SIM-DCI-PRIMARY", "Z"))
    return False


STAGE = D.Stage(name="18F physical media / DCI", prefix="18f", order=ORDER, change_references=CHG,
                plans={"F1": plan_F1, "F2": plan_F2, "F3": plan_F3, "F4": plan_F4, "F5": plan_F5, "G": plan_G},
                validate=validate, canary_check=canary_check,
                canary={"P": set(), "F1": set(), "F2": {"sim-dci-rtr-a"}, "F3": {"SIM-DCI-A-PL-01"}, "F4": {"SIM-DCI-PRIMARY"},
                        "F5": {"sim-dci-rtr-a"}, "G": {"sim-dci-rtr-a"}},
                precheck=precheck, actor="05-automation/66-stage18f-physical-media-dci.py")

if __name__ == "__main__":
    STAGE.main()
