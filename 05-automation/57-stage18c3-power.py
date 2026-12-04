"""
Stage 18C-3 - BRK-B01 redundant A/B power model (native NetBox power objects).

  Feed A -> Power Panel A -> PDU A (inlet) -> Outlet -> PSU1
  Feed B -> Power Panel B -> PDU B (inlet) -> Outlet -> PSU2

Usage:
  python 57-stage18c3-power.py --substage P  --mode precheck
  python 57-stage18c3-power.py --substage C1 --mode plan|canary|apply|verify     (C1..C6)

  C1 definitions: change_ticket extension, PDU role, SIMULATED PDU device type + templates
  C2 power panels A/B + one A and one B feed per in-scope rack (SIMULATED electrical values)
  C3 PDU devices (0U) A/B per rack + functional contacts (owner DCO Operations)
  C4 cables feed -> PDU inlet
  C5 cables PDU outlet -> device PSU (PSU1 -> PDU A, PSU2 -> PDU B)
  C6 power_redundancy_class = dual_a_b (fill-empty) after trace validation; PDU commissioning -> complete

Canary target: rack DUB-B01-R03 (2 feeds, 2 PDUs, 2 inlet cables, 4 PSU cables).
Engine rules (no DELETE, fill-empty, gates, invariants): see stage18c_engine.py.
"""

import sys
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
import stage18c_engine as E  # noqa: E402

SPEC = yaml.safe_load((E.PROJECT / "05-automation/config/stage18c3-power.yaml").read_text(encoding="utf-8"))
SIDES = ("a", "b")
DOM = SPEC["domains"]
T = SPEC["pdu_type"]
CANARY_RACK = "DUB-B01-R03"


# ===================================================================== naming / scope
def rack_short(rack):
    return rack.split("-")[-1]


def feed_name(rack, s):
    return SPEC["names"]["feed"].format(rack=rack, SIDE=s.upper())


def pdu_name(rack, s):
    return SPEC["names"]["pdu"].format(rack_lc=rack.lower(), side=s)


def outlet_name(n):
    return f"{T['outlets']['prefix']}{n}"


def scope_racks(L):
    return sorted({d["rack"]["name"] for d in E.operational_devices(L) if d["status"]["value"] == "active"})


def rack_devices(L, rack):
    """Operational devices in a rack, top U first: defines outlet numbering."""
    return [d for d in E.operational_devices(L) if d["rack"]["name"] == rack]


def owner_id(L):
    return L["id"]["owner"][SPEC["owner"]]


def chg(sub):
    return SPEC["change_references"][sub]


def pdu_type(L):
    return next((x for x in L["dtypes"] if x["slug"] == T["slug"]), None)


def type_complete(L):
    dt = pdu_type(L)
    if not dt:
        return None
    inlet = [x for x in L["pp_tpl"] if E.oid(x.get("device_type")) == dt["id"] and x["name"] == T["inlet"]["name"]]
    outs = [x for x in L["po_tpl"] if E.oid(x.get("device_type")) == dt["id"]]
    if len(inlet) != 1 or len(outs) != T["outlets"]["count"]:
        return None
    if any(E.oid(o.get("power_port")) != inlet[0]["id"] for o in outs):
        return None
    return dt


# ===================================================================== C1 definitions
def plan_C1(L):
    P = E.Plan("C1")
    E.cf_extension(P, L, SPEC["custom_field_extensions"])
    r = SPEC["role"]
    if r["slug"] not in L["id"]["role"]:
        P.create("dcim/device-roles/", f"dcim.devicerole:{r['slug']}",
                 {"name": r["name"], "slug": r["slug"], "color": r["color"], "description": r["description"],
                  "owner": owner_id(L)}, "device role for rack PDUs", True)
    if SPEC["manufacturer_slug"] not in L["id"]["manufacturer"]:
        P.block("manufacturer", "slug", None, SPEC["manufacturer_slug"], "simulation manufacturer from 18C-2 missing")
        return P
    dt = pdu_type(L)
    if dt is None:
        P.create("dcim/device-types/", f"dcim.devicetype:{T['slug']}",
                 {"manufacturer": L["id"]["manufacturer"][SPEC["manufacturer_slug"]], "model": T["model"], "slug": T["slug"],
                  "u_height": T["u_height"], "is_full_depth": False, "description": T["description"], "owner": owner_id(L),
                  "comments": "SIMULATED generic rack PDU type created by Stage 18C-3 (lab only). No electrical rating is claimed."},
                 "generic simulated 0U PDU device type", True)
    elif dt["model"] != T["model"] or float(dt["u_height"]) != float(T["u_height"]):
        P.block(f"dcim.devicetype:{T['slug']}", "model/u_height", (dt["model"], dt["u_height"]), (T["model"], T["u_height"]),
                "existing type differs")
    dt_ref = dt["id"] if dt else f"(new) dtype:{T['slug']}"
    inlet = next((x for x in L["pp_tpl"] if dt and E.oid(x.get("device_type")) == dt["id"] and x["name"] == T["inlet"]["name"]), None)
    if inlet is None:
        P.create("dcim/power-port-templates/", f"power-port-templates:{T['slug']}:{T['inlet']['name']}",
                 {"device_type": dt_ref, "name": T["inlet"]["name"], "type": T["inlet"]["type"],
                  "description": "SIMULATED PDU inlet (connector type only, no rating)"}, "PDU inlet template", True)
    inlet_ref = inlet["id"] if inlet else f"(new) pptpl:{T['inlet']['name']}"
    have = {x["name"]: x for x in L["po_tpl"] if dt and E.oid(x.get("device_type")) == dt["id"]}
    for n in range(1, T["outlets"]["count"] + 1):
        nm = outlet_name(n)
        if nm in have:
            if E.val(have[nm].get("type")) != T["outlets"]["type"] or (inlet and E.oid(have[nm].get("power_port")) != inlet["id"]):
                P.block(f"po-tpl:{nm}", "type/power_port", have[nm].get("type"), T["outlets"]["type"], "outlet template differs")
            continue
        P.create("dcim/power-outlet-templates/", f"power-outlet-templates:{T['slug']}:{nm}",
                 {"device_type": dt_ref, "name": nm, "type": T["outlets"]["type"], "power_port": inlet_ref},
                 "PDU outlet template linked to the inlet", True)
    return P


# ===================================================================== C2 panels + feeds
def plan_C2(L):
    P = E.Plan("C2")
    site = next(s for s in L["sites"] if s["name"] == SPEC["site"])
    loc = next(x for x in L["locations"] if x["name"] == SPEC["location"])
    for s in SIDES:
        pn = DOM[s]["panel"]
        pp = next((p for p in L["power_panels"] if p["name"] == pn), None)
        if pp is None:
            P.create("dcim/power-panels/", f"dcim.powerpanel:{pn}",
                     {"name": pn, "site": site["id"], "location": loc["id"], "owner": owner_id(L),
                      "description": f"SIMULATED power panel, power domain {s.upper()} for Data Hall B (lab model, no real rating)",
                      "custom_fields": {"change_ticket": chg("C2")}}, f"power panel domain {s.upper()}", True)
        elif E.oid(pp["site"]) != site["id"]:
            P.block(pn, "site", pp["site"], site["id"], "panel exists at another site")
    sf = SPEC["simulated_feed"]
    for rack in scope_racks(L):
        rk = L["rack"][rack]
        for s in SIDES:
            fn = feed_name(rack, s)
            f = next((x for x in L["power_feeds"] if x["name"] == fn), None)
            desired = {"status": sf["status"], "type": DOM[s]["feed_type"], "supply": sf["supply"], "phase": sf["phase"],
                       "voltage": sf["voltage"], "amperage": sf["amperage"], "max_utilization": sf["max_utilization"],
                       "rack": rk["id"]}
            if f is None:
                P.create("dcim/power-feeds/", f"{rack}|feed-{s}", {
                    "name": fn, "power_panel": E.idref(L, "panel", DOM[s]["panel"]), **desired, "owner": owner_id(L),
                    "description": (f"SIMULATED {sf['voltage']} V / {sf['amperage']} A / {sf['max_utilization']} % design ceiling "
                                    f"- power domain {s.upper()} for {rack}; not a real electrical rating"),
                    "custom_fields": {"failure_domain": s, "change_ticket": chg("C2")},
                }, f"power feed domain {s.upper()} for {rack}")
            else:
                if E.oid(f["power_panel"]) != L["id"]["panel"].get(DOM[s]["panel"]):
                    P.block(fn, "power_panel", f["power_panel"]["name"], DOM[s]["panel"], "feed on another panel")
                E.fill(P, "dcim/power-feeds/", f, f"{rack}|feed-{s}", {**desired, "custom_fields": {"failure_domain": s}},
                       "fill-empty power feed attributes")
    return P


# ===================================================================== C3 PDUs
def plan_C3(L):
    P = E.Plan("C3")
    dt = type_complete(L)
    role = L["id"]["role"].get(SPEC["role"]["slug"])
    if not dt or not role:
        P.block("pdu_type", "definitions", None, T["slug"], "PDU type/templates/role incomplete (C1)")
        return P
    site = next(s for s in L["sites"] if s["name"] == SPEC["site"])
    loc = next(x for x in L["locations"] if x["name"] == SPEC["location"])
    pc = SPEC["pdu_common"]
    for rack in scope_racks(L):
        rk = L["rack"][rack]
        need = len(rack_devices(L, rack))
        if need > T["outlets"]["count"]:
            P.block(rack, "outlets", need, T["outlets"]["count"], "more devices than PDU outlets")
        for s in SIDES:
            nm = pdu_name(rack, s)
            d = L["dev"].get(nm)
            if d is None:
                P.create("dcim/devices/", f"{rack}|pdu-{s}", {
                    "name": nm, "device_type": dt["id"], "role": role, "site": site["id"], "location": loc["id"],
                    "rack": rk["id"], "status": pc["status"], "owner": owner_id(L),
                    "tags": [L["id"]["tag"][t] for t in pc["tags"]],
                    "custom_fields": {**pc["custom_fields"], "failure_domain": s, "change_ticket": chg("C3")},
                    "description": f"SIMULATED 0U rack PDU - power domain {s.upper()} - {rack}",
                }, f"0U PDU domain {s.upper()} in {rack}")
                dev_ref = f"(new) device:{nm}"
            else:
                for f, cur, exp in (("device_type", E.oid(d["device_type"]), dt["id"]), ("rack", E.oid(d.get("rack")), rk["id"])):
                    if cur != exp:
                        P.block(nm, f, cur, exp, "existing device differs - not overwritten")
                dev_ref = d["id"]
            have = {(a["contact"]["id"], a["role"]["id"]) for a in L["assignments"]
                    if a["object_type"] == "dcim.device" and d and a["object_id"] == d["id"]}
            for c in SPEC["contacts"]:
                key = (L["id"]["contact"][c["contact"]], L["id"]["contact_role"][c["role"]])
                if key not in have:
                    P.create("tenancy/contact-assignments/", f"{rack}|pdu-{s}|contact:{c['role']}",
                             {"object_type": "dcim.device", "object_id": dev_ref, "contact": key[0], "role": key[1],
                              "priority": c["priority"]}, f"functional contact {c['contact']} as {c['role']}")
    return P


# ===================================================================== C4 feed -> PDU inlet
def plan_C4(L):
    P = E.Plan("C4")
    for rack in scope_racks(L):
        for s in SIDES:
            feed = next((x for x in L["power_feeds"] if x["name"] == feed_name(rack, s)), None)
            inlet = E.comp(L, "power_ports", pdu_name(rack, s)).get(T["inlet"]["name"])
            if not feed or not inlet:
                P.block(f"{rack}|feed-{s}", "prerequisite", None, "feed + PDU inlet", "C2/C3 incomplete")
                continue
            E.plan_cable(P, chg("C4"), f"{rack}|inlet-{s}", "dcim.powerfeed", feed, "dcim.powerport", inlet, SPEC["cable_type"],
                         SPEC["names"]["inlet_cable_label"].format(rack_short=rack_short(rack), SIDE=s.upper()), owner_id(L),
                         f"Power domain {s.upper()}: {feed['name']} -> {pdu_name(rack, s)} {T['inlet']['name']}")
    return P


# ===================================================================== C5 outlet -> PSU
def plan_C5(L):
    P = E.Plan("C5")
    for rack in scope_racks(L):
        for n, d in enumerate(rack_devices(L, rack), start=1):
            for s in SIDES:
                psu = E.comp(L, "power_ports", d["name"]).get(DOM[s]["psu"])
                outlet = E.comp(L, "power_outlets", pdu_name(rack, s)).get(outlet_name(n))
                tgt = f"{rack}|{d['name']}|{DOM[s]['psu']}"
                if not psu:
                    P.block(tgt, "power_port", None, DOM[s]["psu"], "device has no such PSU")
                    continue
                if not outlet:
                    P.block(tgt, "outlet", None, outlet_name(n), "PDU outlet missing (C3)")
                    continue
                E.plan_cable(P, chg("C5"), tgt, "dcim.poweroutlet", outlet, "dcim.powerport", psu, SPEC["cable_type"],
                             SPEC["names"]["outlet_cable_label"].format(rack_short=rack_short(rack), SIDE=s.upper(), n=n),
                             owner_id(L), f"Power domain {s.upper()}: {pdu_name(rack, s)} {outlet_name(n)} -> {d['name']} {DOM[s]['psu']}")
    return P


# ===================================================================== report + C6
def power_report(L, with_traces=True):
    rows, ok = [], True
    for d in E.operational_devices(L):
        rack = d["rack"]["name"]
        r = {"device": d["name"], "role": d["role"]["slug"], "rack_u": f"{rack}/U{int(d['position'])}",
             "power_redundancy_class": E.cfv(d, "power_redundancy_class")}
        for s in SIDES:
            pp = E.comp(L, "power_ports", d["name"]).get(DOM[s]["psu"]) or {}
            path = E.power_path(L, pp) if with_traces else None
            r[DOM[s]["psu"]] = path
            r[f"{s}_ok"] = bool(path) and path["pdu"] == pdu_name(rack, s) and path["feed"] == feed_name(rack, s) \
                and path["feed_failure_domain"] == s and path["panel"] == DOM[s]["panel"]
        r["dual_path_ok"] = r["a_ok"] and r["b_ok"] and r["PSU1"]["feed"] != r["PSU2"]["feed"]
        ok = ok and r["dual_path_ok"]
        rows.append(r)
    g = E.global_integrity(L)
    ok = ok and len(rows) == 20 and not g["cable_termination_conflicts"] and not g["duplicate_cable_labels"]
    summary = {"devices": len(rows), "psu1_to_domain_a": f"{sum(r['a_ok'] for r in rows)}/{len(rows)}",
               "psu2_to_domain_b": f"{sum(r['b_ok'] for r in rows)}/{len(rows)}",
               "dual_power_paths": f"{sum(r['dual_path_ok'] for r in rows)}/{len(rows)}", **g}
    return {"pass": ok, "summary": summary, "rows": rows}


def pdus(L):
    return [L["dev"].get(pdu_name(rk, s)) for rk in scope_racks(L) for s in SIDES]


def plan_C6(L):
    P = E.Plan("C6")
    rep = power_report(L)
    if not rep["pass"]:
        P.block("BRK-B01", "power validation", rep["summary"], "all dual paths", "power trace validation failing - no commissioning")
        return P
    for d in E.operational_devices(L):
        cur = E.cfv(d, "power_redundancy_class")
        if E.empty(cur):
            P.update("dcim/devices/", d, d["name"], {"custom_fields": {"power_redundancy_class": SPEC["device_power_class"]}},
                     "PSU1 traces to power domain A and PSU2 to domain B (native trace) - fill-empty",
                     {"power_redundancy_class": cur})
        elif cur != SPEC["device_power_class"]:
            P.block(d["name"], "power_redundancy_class", cur, SPEC["device_power_class"], "different value - not overwritten")
    for rk in scope_racks(L):
        for s in SIDES:
            d = L["dev"].get(pdu_name(rk, s))
            cur = E.cfv(d, "commissioning_state")
            if cur == "deployment":
                P.update("dcim/devices/", d, f"{rk}|pdu-{s}", {"custom_fields": {"commissioning_state": "complete",
                                                                                 "change_ticket": chg("C6")}},
                         "PDU commissioning deployment -> complete after full dual-path trace validation",
                         {"commissioning_state": cur, "change_ticket": E.cfv(d, "change_ticket")})
            elif cur != "complete":
                P.block(d["name"], "commissioning_state", cur, "complete", "unexpected state")
    return P


PLANS = {"C1": plan_C1, "C2": plan_C2, "C3": plan_C3, "C4": plan_C4, "C5": plan_C5, "C6": plan_C6}
CANARY = {"P": set(), "C1": set(), "C2": {CANARY_RACK}, "C3": {CANARY_RACK}, "C4": {CANARY_RACK}, "C5": {CANARY_RACK},
          "C6": {CANARY_RACK, "dub-b01-r03-tor-a", "dub-b01-r03-tor-b"}}


# ===================================================================== validation
def validate(sub, L):
    c = {}
    racks = scope_racks(L)
    if sub == "C1":
        c["cf_extended"] = E.cf_extended(L, SPEC["custom_field_extensions"])
        c["role"] = SPEC["role"]["slug"] in L["id"]["role"]
        c["pdu_type_complete"] = bool(type_complete(L))
        c["pass"] = all(c["cf_extended"].values()) and c["role"] and c["pdu_type_complete"]
    elif sub == "C2":
        feeds = {}
        for rk in racks:
            for s in SIDES:
                f = next((x for x in L["power_feeds"] if x["name"] == feed_name(rk, s)), None)
                feeds[feed_name(rk, s)] = bool(f) and f["power_panel"]["name"] == DOM[s]["panel"] and E.cfv(f, "failure_domain") == s \
                    and E.oid(f.get("rack")) == L["rack"][rk]["id"] and E.val(f.get("type")) == DOM[s]["feed_type"] \
                    and (f.get("owner") or {}).get("name") == SPEC["owner"]
        c["panels"] = {DOM[s]["panel"]: DOM[s]["panel"] in L["id"]["panel"] for s in SIDES}
        c["feeds_ok"] = f"{sum(feeds.values())}/{len(feeds)}"
        c["pass"] = all(c["panels"].values()) and all(feeds.values()) and len(feeds) == 2 * len(racks)
    elif sub == "C3":
        recs = {}
        for rk in racks:
            for s in SIDES:
                d = L["dev"].get(pdu_name(rk, s))
                contacts = sum(1 for a in L["assignments"] if d and a["object_type"] == "dcim.device" and a["object_id"] == d["id"])
                recs[pdu_name(rk, s)] = bool(d) and len(E.comp(L, "power_outlets", d["name"])) == T["outlets"]["count"] \
                    and T["inlet"]["name"] in E.comp(L, "power_ports", d["name"]) and contacts == 3 \
                    and d["owner"]["name"] == SPEC["owner"] and E.cfv(d, "failure_domain") == s and d["rack"]["name"] == rk
        c["pdus_ok"] = f"{sum(recs.values())}/{len(recs)}"
        c["pass"] = all(recs.values()) and len(recs) == 2 * len(racks)
    elif sub == "C4":
        rec = {}
        for rk in racks:
            for s in SIDES:
                f = next((x for x in L["power_feeds"] if x["name"] == feed_name(rk, s)), {})
                rec[feed_name(rk, s)] = E.link_peers(f) == [(pdu_name(rk, s), T["inlet"]["name"])]
        g = E.global_integrity(L)
        c["feed_to_pdu_inlet"] = f"{sum(rec.values())}/{len(rec)}"
        c.update(g)
        c["pass"] = all(rec.values()) and not g["cable_termination_conflicts"] and not g["duplicate_cable_labels"]
    elif sub == "C5":
        rep = power_report(L)
        c["summary"], c["detail"] = rep["summary"], rep["rows"]
        c["pass"] = rep["pass"]
    elif sub == "C6":
        rep = power_report(L)
        c["summary"], c["detail"] = rep["summary"], rep["rows"]
        c["dual_a_b"] = f"{sum(1 for d in E.operational_devices(L) if E.cfv(d, 'power_redundancy_class') == 'dual_a_b')}/20"
        c["pdus_complete"] = f"{sum(1 for d in pdus(L) if d and E.cfv(d, 'commissioning_state') == 'complete')}/{2 * len(racks)}"
        c["pass"] = rep["pass"] and c["dual_a_b"] == "20/20" and c["pdus_complete"] == f"{2 * len(racks)}/{2 * len(racks)}"
    return c


def canary_check(sub, L):
    if sub == "C1":
        return validate("C1", L)["pass"]
    rk = CANARY_RACK
    if sub == "C2":
        return all(any(x["name"] == feed_name(rk, s) and E.cfv(x, "failure_domain") == s for x in L["power_feeds"]) for s in SIDES)
    if sub == "C3":
        return all(pdu_name(rk, s) in L["dev"] and len(E.comp(L, "power_outlets", pdu_name(rk, s))) == T["outlets"]["count"] for s in SIDES)
    if sub == "C4":
        return all(E.link_peers(next(x for x in L["power_feeds"] if x["name"] == feed_name(rk, s))) == [(pdu_name(rk, s), T["inlet"]["name"])]
                   for s in SIDES)
    rows = [r for r in power_report(L)["rows"] if r["rack_u"].startswith(rk + "/")]
    if sub == "C5":
        return len(rows) == 2 and all(r["dual_path_ok"] for r in rows)
    if sub == "C6":
        return all(r["power_redundancy_class"] == "dual_a_b" for r in rows) and \
            all(E.cfv(L["dev"][pdu_name(rk, s)], "commissioning_state") == "complete" for s in SIDES)
    return False


# ===================================================================== precheck (read-only)
def precheck(L):
    R = {"checks": {}, "facts": {}}
    ck, fx = R["checks"], R["facts"]
    ops = E.operational_devices(L)
    racks = scope_racks(L)
    fx["operational_devices"] = [{"device": d["name"], "role": d["role"]["slug"], "rack": d["rack"]["name"], "u": d["position"],
                                  "psus": sorted(E.comp(L, "power_ports", d["name"])),
                                  "power_redundancy_class": E.cfv(d, "power_redundancy_class")} for d in ops]
    fx["scope_racks_derived"] = racks
    ck["20_operational_devices"] = len(ops) == 20
    ck["scope_racks_equal_R01_R09"] = racks == SPEC["expected_racks"]
    r10 = [d["name"] for d in L["devices"] if (d.get("rack") or {}).get("name") == "DUB-B01-R10"]
    fx["R10_devices"] = r10
    ck["R10_empty_not_modelled"] = not r10
    ck["psu1_psu2_present_uncabled"] = all(set(E.comp(L, "power_ports", d["name"])) == {"PSU1", "PSU2"}
                                           and not any(p.get("cable") for p in E.comp(L, "power_ports", d["name"]).values()) for d in ops)
    ck["power_redundancy_class_empty"] = all(E.empty(E.cfv(d, "power_redundancy_class")) for d in ops)
    fx["outlets_needed_per_rack"] = {rk: len(rack_devices(L, rk)) for rk in racks}
    ck["outlets_sufficient"] = max(fx["outlets_needed_per_rack"].values()) <= T["outlets"]["count"]
    names_feeds = {feed_name(rk, s) for rk in racks for s in SIDES}
    names_pdus = {pdu_name(rk, s) for rk in racks for s in SIDES}
    ck["panel_feed_pdu_names_unused"] = not ({p["name"] for p in L["power_panels"]} & {DOM[s]["panel"] for s in SIDES}) and \
        not ({f["name"] for f in L["power_feeds"]} & names_feeds) and not (set(L["dev"]) & names_pdus)
    fx["existing_power_objects"] = {"panels": len(L["power_panels"]), "feeds": len(L["power_feeds"]),
                                    "outlets": len(L["power_outlets"]), "outlet_templates": len(L["po_tpl"])}
    ck["pdu_role_and_type_absent"] = SPEC["role"]["slug"] not in L["id"]["role"] and T["slug"] not in L["id"]["dtype"]
    ck["simulation_manufacturer_reusable"] = SPEC["manufacturer_slug"] in L["id"]["manufacturer"]
    ck["owner_dco_and_contacts_exist"] = SPEC["owner"] in L["id"]["owner"] and all(
        c["contact"] in L["id"]["contact"] and c["role"] in L["id"]["contact_role"] for c in SPEC["contacts"])
    ck["location_exists"] = any(x["name"] == SPEC["location"] for x in L["locations"])
    # live schema supports the design (no field required that we would have to invent)
    fs, ps = E.options("dcim/power-feeds/"), E.options("dcim/power-panels/")
    sf = SPEC["simulated_feed"]
    choice = lambda f: [x["value"] for x in fs.get(f, {}).get("choices", [])]  # noqa: E731
    fx["power_feed_required_fields"] = sorted(k for k, v in fs.items() if v.get("required"))
    fx["power_panel_required_fields"] = sorted(k for k, v in ps.items() if v.get("required"))
    ck["schema_supports_feed_design"] = (set(fx["power_feed_required_fields"]) <= {"power_panel", "name"}
                                        and sf["supply"] in choice("supply") and sf["phase"] in choice("phase")
                                        and {"primary", "redundant"} <= set(choice("type")) and all(k in fs for k in ("voltage", "amperage", "max_utilization", "rack")))
    fd = next(c for c in L["custom_fields"] if c["name"] == "failure_domain")
    ck["failure_domain_cf_on_powerfeed"] = "dcim.powerfeed" in fd["object_types"]
    cs = {x["name"]: [c[0] for c in x.get("extra_choices") or []] for x in E.get_all("extras/custom-field-choice-sets/")}
    prc = next(c for c in L["custom_fields"] if c["name"] == "power_redundancy_class")
    ck["dual_a_b_choice_exists"] = "dual_a_b" in cs.get((prc.get("choice_set") or {}).get("name"), [])
    g = E.global_integrity(L)
    ck["no_cable_conflicts_or_dup_labels"] = not g["cable_termination_conflicts"] and not g["duplicate_cable_labels"]
    fx["planned_objects"] = {"panels": 2, "feeds": 2 * len(racks), "pdus": 2 * len(racks), "inlet_cables": 2 * len(racks),
                             "psu_cables": 2 * len(ops)}
    R["pass"] = all(ck.values())
    return R


STAGE = E.Stage(name="18C-3", prefix="18c3", order=SPEC["order"], change_references=SPEC["change_references"],
                plans=PLANS, validate=validate, canary_check=canary_check, canary=CANARY, precheck=precheck,
                actor="05-automation/57-stage18c3-power.py")

if __name__ == "__main__":
    STAGE.main()
