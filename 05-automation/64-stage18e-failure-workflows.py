"""
Stage 18E - failure -> J5-style priority TT -> Break-Fix -> (authorised) replacement -> validation -> readiness -> return to service.

Three reproducible scenarios driven by the deterministic SIMULATED_MONITORING fixture (config/stage18e-monitoring-events.json):
  dimm     DIMM ECC failure on the simulated compute asset dub-b01-r03-sim-cmp-01   (replacement path, component DIMM-A1)
  media    media failure on the simulated storage asset dub-b01-r04-sim-sto-01      (replacement path, component DISK-02)
  network  uplink failure signal on ONE BRK-B01 canary dub-b01-r03-tor-a Ethernet1/49 (no replacement; monitoring state only:
           NO cabling, BGP intent, ASN, /31, loopback, rendered configuration or fabric model change)
  psu      PSU-A input loss on the simulated console server dub-b01-r02-cs-b: device stays serviceable through PSU-B (feed B),
           health degraded, readiness not_ready (redundancy lost), SIMULATED restoration, A/B redundancy validated, RTS.
           The Power A/B topology (cables, PDUs, feeds, panels) is NOT modified.

Ticket workflow: project-defined "J5-style" priority TT inspired by hyperscale DC operations - NOT an AWS system. There is no
external ITSM: the TT is SIMULATED and represented in the Source of Truth (device custom fields incident_ticket / tt_state /
tt_priority + one journal entry per transition) for research reproducibility. Physical remediation is SIMULATED_REMEDIATION:
no hardware was replaced; the replacement inventory item models the record a technician would create.

Safety contract (enforced in code):
  * every transition is a compare-and-set: the device must hold the expected FROM values; otherwise the step is BLOCKED and the
    run stops (no overwrite of an unexpected state);
  * every write goes through stage18c_engine.execute_op (read-back postcondition; non-convergent -> stop, never retried);
  * repair/replacement is refused (BLOCKED_BY_POLICY, no write) unless replacement_authorized=true AND
    replacement_state=replacement_authorized; the scenario performs one deliberate unauthorised attempt to prove the block;
  * original components are never deleted (failed -> decommissioning, retained); DELETE is refused at the HTTP layer;
  * duplicate events (same correlation_key as the active TT) are de-duplicated: no second TT;
  * idempotent: completed steps carry a journal marker "[TT-id] step NN" and are skipped; a second apply writes nothing.

Usage:  python 64-stage18e-failure-workflows.py --scenario dimm|media|network|psu --mode plan|apply|verify|idempotency
        apply requires a PASS Stage 18D final read-only validation (65 --stage 18d); media/network/psu apply also require a
        PASS verify of dimm (= workflow canary). idempotency = PASS only if 0 steps pending and 0 writes (nothing is written).
"""

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
import stage18d_engine as D  # noqa: E402
import stage18d_ops as OPS  # noqa: E402

E = D.E
D.configure("stage18e")
import ipam_experiment_common as common  # noqa: E402

SPEC = yaml.safe_load((E.PROJECT / "05-automation/config/stage18d-operational.yaml").read_text(encoding="utf-8"))
FIX = json.loads((E.PROJECT / "05-automation/config/stage18e-monitoring-events.json").read_text(encoding="utf-8"))
EVENTS = {e["event_id"]: e for e in FIX["events"]}
ACTOR = "05-automation/64-stage18e-failure-workflows.py"

SCENARIOS = {
    "dimm": {"device": "dub-b01-r03-sim-cmp-01", "tt": "TT-18E-0001", "rpl": "RPL-18E-0001", "chg": "CHG-18E-1-DIMM",
             "event": "EVT-18E-0001", "duplicate": "EVT-18E-0002", "clear": "EVT-18E-0003",
             "component": "DIMM-A1", "replacement": "DIMM-A1-R1", "failed_health": "failed", "replace": True,
             "approver": "DCO Operations (simulated approver role)",
             "diagnosis": "DIMM-A1 uncorrectable ECC above threshold -> component replacement required",
             "remediation": "SIMULATED_REMEDIATION: DIMM-A1 removed (retained as decommissioning), DIMM-A1-R1 installed"},
    "media": {"device": "dub-b01-r04-sim-sto-01", "tt": "TT-18E-0002", "rpl": "RPL-18E-0002", "chg": "CHG-18E-2-MEDIA",
              "event": "EVT-18E-0011", "duplicate": None, "clear": "EVT-18E-0012",
              "component": "DISK-02", "replacement": "DISK-02-R1", "failed_health": "degraded", "replace": True,
              "approver": "DCO Operations (simulated approver role)",
              "diagnosis": "DISK-02 SMART predictive failure + media errors; array degraded but serving -> disk replacement required",
              "remediation": "SIMULATED_REMEDIATION: DISK-02 removed (retained as decommissioning), DISK-02-R1 installed, rebuild"},
    "network": {"device": "dub-b01-r03-tor-a", "tt": "TT-18E-0003", "rpl": None, "chg": "CHG-18E-3-NETWORK",
                "event": "EVT-18E-0021", "duplicate": None, "clear": "EVT-18E-0022",
                "component": "Ethernet1/49", "replacement": None, "failed_health": "degraded", "replace": False, "approver": None,
                "diagnosis": "Ethernet1/49 (fabric-A uplink to dub-b01-spine-a) down with CRC errors; fabric-B uplink intact -> "
                             "on-site optic reseat/clean, no hardware replacement",
                "remediation": "SIMULATED_REMEDIATION: optic reseated and fibre cleaned on Ethernet1/49; NO change to SoT cabling, "
                               "BGP intent, ASN, /31, loopback or rendered configuration"},
    "psu": {"device": "dub-b01-r02-cs-b", "tt": "TT-18E-0004", "rpl": None, "chg": "CHG-18E-4-PSU",
            "event": "EVT-18E-0031", "duplicate": None, "clear": "EVT-18E-0032",
            "component": "PSU1", "replacement": None, "failed_health": "degraded", "replace": False, "approver": None,
            "diagnosis": "PSU1 (A-side, PDU-A / feed A) lost input; PSU2 (B-side) carries the load -> device serviceable, redundancy "
                         "lost; restore A-side input (no replacement)",
            "remediation": "SIMULATED_REMEDIATION: A-side input restored (outlet/PSU reseat simulated); NO change to SoT power cabling, "
                           "PDUs, power feeds or panels"},
}
for _k, _v in SCENARIOS.items():
    _v["component_kind"] = {"dimm": "inventory_item", "media": "inventory_item", "network": "interface", "psu": "power_port"}[_k]
GATE_ORDER = ["dimm", "media", "network", "psu"]


def comp_spec(sc):
    return {"kind": SCENARIOS[sc]["component_kind"], "name": SCENARIOS[sc]["component"]}


def out(*a):
    E.out(*a)


# ===================================================================== steps
def steps(sc):
    """Ordered transitions. dev: {field: (from_allowed_tuple, to)}; inv: inventory actions; check: read-only checks."""
    s, fh, ev = SCENARIOS[sc], SCENARIOS[sc]["failed_health"], SCENARIOS[sc]["event"]
    rep = s["replace"]
    L = []
    add = lambda n, name, **k: L.append({"n": n, "name": name, **k})  # noqa: E731
    add(1, "EVENT_INGESTED_HEALTH_" + fh.upper(), kind="danger",
        dev={"health_state": (("healthy",), fh), "last_health_event": ((None, ""), ev)},
        inv=[("status", s["component"], ("active",), "failed")] if rep else [],
        text=lambda c: f"SIMULATED_MONITORING {ev} {EVENTS[ev]['event_type']} severity={EVENTS[ev]['severity']} on "
                       f"{s['component']}: health healthy -> {fh}. Correlation key {EVENTS[ev]['correlation_key']}.")
    add(2, "DUPLICATE_EVENT_DEDUPLICATED", kind=None, check="dedupe")
    add(3, "TT_OPEN", kind="warning",
        dev={"incident_ticket": ((None, ""), s["tt"]), "tt_state": ((None, ""), "open"), "tt_priority": ((None, ""), "{priority}"),
             "readiness_state": (("ready",), "not_ready")},
        text=lambda c: f"J5-style priority TT {s['tt']} OPEN priority={c['priority'].upper()} (severity {EVENTS[ev]['severity']} x "
                       f"criticality {c['corr']['criticality']}); readiness gate -> not_ready ({', '.join(c['gate_reasons'])}).")
    add(4, "TT_TRIAGED", kind="info", dev={"tt_state": (("open",), "triaged")},
        text=lambda c: f"TRIAGED via NetBox SoT lookup: rack {c['corr']['rack']} U{c['corr']['position_u']}, owner {c['corr']['owner']}, "
                       f"mgmt {c['corr']['management_ip']}, power {c['power_short']}, console {c['console_short']}.")
    add(5, "TT_ASSIGNED", kind="info", dev={"tt_state": (("triaged",), "assigned")},
        text=lambda c: f"ASSIGNED to native owner {c['corr']['owner']} (operational_owner={c['corr']['operational_owner']}).")
    add(6, "BREAK_FIX_OPENED_IN_PROGRESS", kind="info", dev={"tt_state": (("assigned",), "in_progress")},
        text=lambda c: f"Break-Fix opened under {s['tt']}. Diagnosis: {s['diagnosis']}.")
    if rep:
        add(7, "REPLACEMENT_REQUESTED", kind="warning",
            dev={"replacement_state": (("none",), "replacement_requested"), "replacement_ticket": ((None, ""), s["rpl"])},
            text=lambda c: f"REPLACEMENT_REQUESTED {s['rpl']} for {s['component']}; repair is BLOCKED until explicit authorisation.")
        add(8, "UNAUTHORISED_REPLACEMENT_ATTEMPT_BLOCKED", kind=None, check="authorization_block")
        add(9, "REPLACEMENT_AUTHORIZED", kind="success",
            dev={"replacement_authorized": ((None, False), True), "replacement_state": (("replacement_requested",), "replacement_authorized")},
            text=lambda c: f"REPLACEMENT_AUTHORIZED {s['rpl']} by {s['approver']} (explicit authorisation state recorded).")
    add(10, "REPAIR_OR_REPLACEMENT", kind="info", guard="authorized" if rep else None,
        dev={"health_state": ((fh,), "under_repair"), **({"replacement_state": (("replacement_authorized",), "repair_or_replacement")} if rep else {})},
        inv=[("create", s["replacement"]), ("status", s["component"], ("failed",), "decommissioning")] if rep else [],
        text=lambda c: s["remediation"] + ".")
    add(11, "VALIDATING", kind="info",
        dev={"health_state": (("under_repair",), "validating"), "tt_state": (("in_progress",), "validating"),
             "last_health_event": ((ev,), s["clear"]), **({"replacement_state": (("repair_or_replacement",), "validating")} if rep else {})},
        text=lambda c: f"VALIDATING: SIMULATED_MONITORING {s['clear']} {EVENTS[s['clear']]['event_type']} observed_state="
                       f"{EVENTS[s['clear']]['observed_state']}.")
    add(12, "HEALTH_CHECKS_PASS_HEALTHY", kind="success", guard="health_checks", dev={"health_state": (("validating",), "healthy")},
        text=lambda c: f"Health checks PASS: {json.dumps(c['health_checks'])}.")
    add(13, "READINESS_GATE_PASS_READY", kind="success", guard="readiness", dev={"readiness_state": (("not_ready",), "ready")},
        text=lambda c: f"Readiness gate PASS (allowing own validating TT {s['tt']}): {json.dumps(c['gate_checks'])}.")
    add(14, "RETURN_TO_SERVICE", kind="success",
        dev={"replacement_state": (("validating",), "return_to_service")} if rep else {},
        text=lambda c: "RETURN_TO_SERVICE: asset READY/HEALTHY" + (f"; replacement {s['rpl']} complete." if rep else "; no replacement was required."))
    add(15, "TT_RESOLVED", kind="info", dev={"tt_state": (("validating",), "resolved")},
        text=lambda c: f"TT {s['tt']} RESOLVED.")
    add(16, "TT_CLOSED", kind="success", dev={"tt_state": (("resolved",), "closed")},
        text=lambda c: f"TT {s['tt']} CLOSED. Lifecycle state untouched ({c['corr']['lifecycle_state']}).")
    return L


# ===================================================================== helpers
def journals(dev_id):
    return E.get_all("extras/journal-entries/", assigned_object_type="dcim.device", assigned_object_id=dev_id)


def marker(sc, n):
    return f"[{SCENARIOS[sc]['tt']}] step {n:02d} "


def done_steps(sc, js):
    return {st["n"] for st in steps(sc) if any(j["comments"].startswith(marker(sc, st["n"])) for j in js)}


def refresh(L, devname):
    """Re-read the scenario device and its inventory items (the only objects a scenario writes) - authoritative GETs."""
    d = E.get(f"dcim/devices/{L['dev'][devname]['id']}/")
    L["dev"][devname] = d
    L["devices"] = [d if x["id"] == d["id"] else x for x in L["devices"]]
    L["inventory_items"] = [x for x in L["inventory_items"] if x["device"]["id"] != d["id"]] + E.get_all("dcim/inventory-items/", device_id=d["id"])
    return d


def item(L, dev, name):
    return next((x for x in L["inventory_items"] if x["device"]["name"] == dev and x["name"] == name), None)


def short_power(corr):
    p = corr["power"]
    return "; ".join(f"{k}->{(v or {}).get('pdu')}/{(v or {}).get('feed')} ({(v or {}).get('failure_domain')})" for k, v in p.items())


def short_console(corr):
    c = corr["console"]
    return f"{c['port']} -> {c['console_server'][0]}:{c['console_server'][1]}" if isinstance(c, dict) else str(c)


def context(sc, L, d):
    s = SCENARIOS[sc]
    corr = OPS.correlate(L, d, comp_spec(sc))
    ev = EVENTS[s["event"]]
    gate = OPS.readiness(L, d, allow_ticket=s["tt"], baseline=baseline())
    return {"corr": corr, "priority": OPS.priority(SPEC, ev["severity"], corr["criticality"]), "power_short": short_power(corr),
            "console_short": short_console(corr), "gate_reasons": gate["reasons"], "gate_checks": gate["checks"], "gate": gate}


def baseline():
    return D.baseline_r2()[0]


def health_checks(sc, L, d):
    s = SCENARIOS[sc]
    clear = EVENTS[s["clear"]]
    c = {"clear_event_observed_healthy": clear["observed_state"] == "healthy" and clear["correlation_key"] == EVENTS[s["event"]]["correlation_key"]}
    if s["replace"]:
        new, old = item(L, d["name"], s["replacement"]), item(L, d["name"], s["component"])
        c["replacement_component_active"] = bool(new) and E.val(new.get("status")) == "active"
        c["failed_component_retained_not_active"] = bool(old) and E.val(old.get("status")) == "decommissioning"
    elif s["component_kind"] == "power_port":
        cur, base = E.snapshots(L)["protected_component_sha256"], baseline()
        p1 = E.power_path(L, E.comp(L, "power_ports", d["name"]).get("PSU1") or {})
        p2 = E.power_path(L, E.comp(L, "power_ports", d["name"]).get("PSU2") or {})
        c["psu1_reaches_feed_a"] = bool(p1) and p1.get("feed_failure_domain") == "a"
        c["psu2_reaches_feed_b"] = bool(p2) and p2.get("feed_failure_domain") == "b"
        c["power_topology_unchanged_vs_r2_baseline"] = cur["power_topology"] == base["power_topology"]
    else:
        cur, base = E.snapshots(L)["protected_component_sha256"], baseline()
        corr = OPS.correlate(L, d, {"kind": "interface", "name": s["component"]})["component"]
        c["interface_cable_peer_unchanged"] = corr["cable"] == "BRK-B01-A-01" and corr["peer"] == ("dub-b01-spine-a", "Ethernet1/1")
        c["fabric_routing_model_unchanged"] = all(cur[k] == base[k] for k in ("fabric_cables", "asns", "underlay_and_loopback_ips",
                                                                              "config_contexts", "brk_non_mgmt_interfaces"))
    return c


def device_state(d, fields):
    return {f: E.cfv(d, f) for f in fields}


def norm(v):
    return None if v in ("", None) else v


# ===================================================================== questions (final validator contract)
def answer_questions(sc, L, d, js):
    s = SCENARIOS[sc]
    c = OPS.correlate(L, d, comp_spec(sc))
    ev = EVENTS[s["event"]]
    texts = [j["comments"] for j in sorted(js, key=lambda j: j["id"]) if j["comments"].startswith(f"[{s['tt']}]")]
    has = lambda n: any(t.startswith(marker(sc, n)) for t in texts)  # noqa: E731
    gate = OPS.readiness(L, d, baseline=baseline())
    comp_obj = c.get("component", {})
    return {
        "WHAT failed?": f"{ev['event_type']} on {s['component']} ({ev['message']}; source {ev['source']})",
        "WHERE is it?": f"{c['site']} / {c['rack']} U{c['position_u']} / device {c['device']} ({c['role']}, {c['device_type']})",
        "WHO owns it?": f"{c['owner']} (operational_owner={c['operational_owner']}, criticality={c['criticality']}, tier={c['service_tier']})",
        "WHAT service/fabric is affected?": (f"brick {c['brick']}, {c['role']} (OOB/console service for the B-side devices); failure domain A "
                                             f"power path {comp_obj.get('failed_path')}; serviceable via {comp_obj.get('surviving_path')}"
                                             if s["component_kind"] == "power_port" else
                                             f"brick {c['brick']}, fabric {c['fabric_domain']}, ASN {c['bgp_asn']}, loopback {c['loopback']}; "
                                             f"link {comp_obj.get('cable')} -> peer {comp_obj.get('peer')} (ASN {comp_obj.get('peer_asn')}), "
                                             f"/31 {comp_obj.get('link_prefix')} local {comp_obj.get('local_ips')}"
                                             if s["component_kind"] == "interface" else
                                             f"brick {c['brick']}, {c['role']} service tier {c['service_tier']} (fabric {c['fabric_domain']}); "
                                             f"component {comp_obj.get('name')} role {comp_obj.get('role')}"),
        "WHAT is its management IP?": f"{c['management_ip']} on {c['management_interface']} via {c['management_switch']}",
        "HOW do I reach console?": short_console(c),
        "HOW is it powered?": short_power(c) + f" (class {c['power_redundancy_class']})",
        "WHAT ticket exists?": f"{c['ticket']['id']} priority {c['ticket']['priority']} state {c['ticket']['state']} (simulated J5-style TT; "
                               f"{len(texts)} journal transitions)",
        "WHAT is its current health?": c["health_state"],
        "IS replacement authorized?": (f"{'yes' if c['replacement']['authorized'] is True else 'no'} - {c['replacement']['ticket']} "
                                       f"authorized={c['replacement']['authorized']} "
                                       f"(state {c['replacement']['state']}; authorisation step recorded: {has(9)})"
                                       if s["replace"] else "not required (no replacement in this scenario; replacement_state none)"),
        "HAS remediation occurred?": f"{'yes' if has(10) else 'no'} - SIMULATED_REMEDIATION (no physical hardware action)",
        "HAS validation passed?": f"{'yes' if has(12) else 'no'} - health checks step 12; clear event {s['clear']}",
        "CAN it return to service?": f"{'yes' if gate['ready'] and has(14) else 'no'} - readiness gate ready={gate['ready']} "
                                     f"reasons={gate['reasons']}; readiness_state={c['readiness_state']}",
    }


# ===================================================================== runner
def run(sc, mode):
    s = SCENARIOS[sc]
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    name = f"18e-{sc}-{mode}-{stamp}"
    E.EVID.mkdir(parents=True, exist_ok=True)
    out("=" * 100)
    out(f"Stage 18E | scenario={sc} | mode={mode} | {stamp} | TT {s['tt']} | change reference {s['chg']}")
    out("=" * 100)
    if mode == "apply" and sc != "dimm":
        f = sorted(E.EVID.glob("18e-dimm-verify-*.json"))
        if not f or json.loads(f[-1].read_text(encoding="utf-8")).get("result") != "PASS":
            sys.exit("GATE: workflow canary (dimm) has no PASS verify evidence")
    if mode == "apply":
        f = sorted((E.PROJECT / "07-testing/raw/stage18d").glob("18d-final-validation-*.json"))
        if not f or json.loads(f[-1].read_text(encoding="utf-8")).get("result") != "PASS":
            sys.exit("GATE: Stage 18D final read-only validation has no PASS evidence")
    if mode == "idempotency":
        f = sorted(E.EVID.glob(f"18e-{sc}-verify-*.json"))
        if not f or json.loads(f[-1].read_text(encoding="utf-8")).get("result") != "PASS":
            sys.exit(f"GATE: {sc} has no PASS verify evidence")
    L = E.load()
    inv_before = E.invariants(L)
    if not E.t_ok(inv_before):
        sys.exit("PRECHECK FAILED: T01-T10 invariants do not hold")
    d = L["dev"][s["device"]]
    js = journals(d["id"])
    done = done_steps(sc, js)
    records, blocked, policy_blocks, dedupe, snapshots = [], [], [], [], {}
    stop = None
    for st in steps(sc):
        if st["n"] in done:
            continue
        if mode != "apply":
            records.append({"step": st["n"], "name": st["name"], "status": "PENDING"})
            continue
        d = refresh(L, s["device"])
        ctx = context(sc, L, d)
        rec = {"step": st["n"], "name": st["name"], "writes": []}
        # ---------------- read-only checks
        if st.get("check") == "dedupe":
            dup = s["duplicate"]
            if dup:
                e2 = EVENTS[dup]
                active = E.cfv(d, "last_health_event")
                same = e2["correlation_key"] == EVENTS[active]["correlation_key"] if active in EVENTS else False
                rec.update(status="DEDUPLICATED" if same else "NEW_INCIDENT", event=dup, correlation_key=e2["correlation_key"],
                           active_event=active, writes=[])
                dedupe.append(rec)
                if not same:
                    stop = "duplicate event did not correlate to the active incident"
            else:
                rec.update(status="NOT_APPLICABLE (fixture has no duplicate for this scenario)")
            records.append(rec)
            if stop:
                break
            continue
        if st.get("check") == "authorization_block":
            attempt = {"custom_fields": {"replacement_state": "repair_or_replacement"}}
            authorized = E.cfv(d, "replacement_authorized") is True and E.cfv(d, "replacement_state") == "replacement_authorized"
            rec.update(status=E.BLOCKED_BY_POLICY if not authorized else "UNEXPECTED_AUTHORIZED", attempted_payload=attempt,
                       state_at_attempt=device_state(d, ("replacement_state", "replacement_authorized", "replacement_ticket")),
                       rule="repair/replacement requires replacement_authorized=true AND replacement_state=replacement_authorized",
                       http_calls=0)
            policy_blocks.append(rec)
            records.append(rec)
            if authorized:
                stop = "authorisation block test did not block"
                break
            continue
        # ---------------- guards
        if st.get("guard") == "authorized":
            if not (E.cfv(d, "replacement_authorized") is True and E.cfv(d, "replacement_state") == "replacement_authorized"):
                rec.update(status=E.BLOCKED_BY_POLICY, why="replacement not authorised")
                records.append(rec)
                stop = "repair attempted without authorisation"
                break
        if st.get("guard") == "health_checks":
            if not s["replace"]:
                L = E.load()          # fabric/routing/power model checked against fresh live objects
                d = L["dev"][s["device"]]
            hc = health_checks(sc, L, d)
            ctx["health_checks"] = hc
            rec["health_checks"] = hc
            if not all(hc.values()):
                rec.update(status="FAIL", why="health checks failed")
                records.append(rec)
                stop = "health checks failed"
                break
        if st.get("guard") == "readiness":
            # gate evaluated on the state as it will be: health is already healthy (step 12); own TT is validating
            rec["readiness"] = ctx["gate"]
            if not ctx["gate"]["ready"]:
                rec.update(status="FAIL", why=f"readiness gate failed: {ctx['gate']['reasons']}")
                records.append(rec)
                stop = "readiness gate failed"
                break
        if st["n"] == 3:
            gate = ctx["gate"]
            if gate["ready"]:
                rec.update(status="FAIL", why="gate says ready while health is failed/degraded")
                records.append(rec)
                stop = "readiness gate inconsistent"
                break
        if st["n"] == 1:
            snapshots["sot_lookup_at_failure_before_write"] = ctx["corr"]
            if s["component_kind"] == "power_port":
                surv = ctx["corr"]["power"].get("PSU2") or {}
                rec["serviceable_via_psu_b"] = surv.get("failure_domain") == "b"
                if not rec["serviceable_via_psu_b"]:
                    rec.update(status="FAIL", why="PSU-B path not valid - device would not remain serviceable")
                    records.append(rec)
                    stop = "no surviving power path"
                    break
        # ---------------- compare-and-set on the device
        want = {f: (to if to != "{priority}" else ctx["priority"]) for f, (_, to) in st.get("dev", {}).items()}
        bad = {f: {"expected_from": list(fr), "live": E.cfv(d, f)} for f, (fr, _) in st.get("dev", {}).items()
               if norm(E.cfv(d, f)) not in tuple(norm(x) for x in fr) and E.cfv(d, f) != want[f]}
        if bad:
            rec.update(status="BLOCKED", why="unexpected FROM state (compare-and-set)", conflict=bad)
            blocked.append(rec)
            records.append(rec)
            stop = "compare-and-set conflict"
            break
        if want:
            op = {"kind": "update", "endpoint": "dcim/devices/", "object_id": d["id"], "target": f"{s['device']}|{st['name']}",
                  "payload": {"custom_fields": want}, "current": device_state(d, want), "reason": st["name"]}
            r = E.execute_op(op)
            rec["writes"].append(r)
            if r["outcome"] not in (E.HTTP_SUCCESS_AND_CONVERGED, E.ALREADY_DESIRED_STATE):
                rec["status"] = r.get("status", r["outcome"])
                records.append(rec)
                stop = f"device write {r['outcome']}"
                break
        # ---------------- inventory actions
        for a in st.get("inv", []):
            if a[0] == "status":
                _, nm, fr, to = a
                it = item(L, s["device"], nm)
                if it is None or (E.val(it.get("status")) not in fr and E.val(it.get("status")) != to):
                    rec.update(status="BLOCKED", why=f"inventory {nm} not in expected state {fr}")
                    stop = "inventory compare-and-set conflict"
                    break
                r = E.execute_op({"kind": "update", "endpoint": "dcim/inventory-items/", "object_id": it["id"], "target": f"{s['device']}|{nm}",
                                  "payload": {"status": to}, "current": {"status": E.val(it.get("status"))}, "reason": st["name"]})
            else:
                _, nm = a
                if item(L, s["device"], nm):
                    continue
                orig = item(L, s["device"], s["component"])
                r = E.execute_op({"kind": "create", "endpoint": "dcim/inventory-items/", "target": f"{s['device']}|{nm}", "reason": st["name"],
                                  "payload": {"device": d["id"], "name": nm, "role": E.oid(orig.get("role")), "status": "active",
                                              "asset_tag": f"SIM-AT-{s['device'].upper()}-{nm}", "discovered": False,
                                              "description": f"SIMULATED replacement for {s['component']} under {s['rpl']} (no real hardware)",
                                              "custom_fields": {"asset_identity_source": "simulated"}}})
            rec["writes"].append(r)
            if r["outcome"] not in (E.HTTP_SUCCESS_AND_CONVERGED, E.ALREADY_DESIRED_STATE):
                stop = f"inventory write {r['outcome']}"
                break
        if stop:
            rec.setdefault("status", "FAIL")
            records.append(rec)
            break
        # ---------------- journal marker (the TT transition record)
        d = refresh(L, s["device"])
        ctx2 = {**ctx, "corr": OPS.correlate(L, d, comp_spec(sc))}
        text = (marker(sc, st["n"]) + f"{st['name']} [{(E.cfv(d, 'tt_priority') or ctx['priority']).upper()}] {st['text'](ctx2)} "
                f"Change {s['chg']}. Actor {ACTOR} (shared API identity). Evidence 07-testing/raw/stage18e/{name}.json")
        j = E.execute_op({"kind": "create", "endpoint": "extras/journal-entries/", "target": f"{s['device']}|journal|{st['n']}",
                          "reason": "TT transition record", "payload": {"assigned_object_type": "dcim.device", "assigned_object_id": d["id"],
                                                                        "kind": st["kind"], "comments": text}})
        rec["journal"] = {"outcome": j["outcome"], "id": j.get("object_id")}
        rec["state_after"] = device_state(d, ("health_state", "readiness_state", "tt_state", "tt_priority", "incident_ticket",
                                              "replacement_state", "replacement_authorized", "replacement_ticket", "last_health_event"))
        rec["status"] = "DONE" if j["outcome"] == E.HTTP_SUCCESS_AND_CONVERGED else "JOURNAL_" + j["outcome"]
        records.append(rec)
        out(f"  step {st['n']:02d} {st['name']:<42} {rec['status']:<12} {json.dumps({k: v for k, v in rec['state_after'].items() if v not in (None, '')})[:150]}")
        if j["outcome"] != E.HTTP_SUCCESS_AND_CONVERGED:
            stop = "journal write did not converge"
            break
        if st["n"] == 1:
            snapshots["questions_at_failure"] = answer_questions(sc, L, d, journals(d["id"]))
    for r in records:
        if r.get("status") in ("DEDUPLICATED", E.BLOCKED_BY_POLICY, "PENDING") or str(r.get("status", "")).startswith("NOT_APPLICABLE"):
            out(f"  step {r['step']:02d} {r['name']:<42} {r['status']}")
    L = E.load()
    d = L["dev"][s["device"]]
    js = journals(d["id"])
    inv_after = E.invariants(L)
    ok = E.inv_ok(inv_before, inv_after)
    remaining = [st["n"] for st in steps(sc) if st["n"] not in done_steps(sc, js) and st.get("check") is None]
    q = answer_questions(sc, L, d, js)
    final = device_state(d, ("health_state", "readiness_state", "tt_state", "incident_ticket", "replacement_state",
                             "replacement_authorized", "lifecycle_state", "commissioning_state"))
    exp = {"health_state": "healthy", "readiness_state": "ready", "tt_state": "closed", "incident_ticket": s["tt"],
           "replacement_state": "return_to_service" if s["replace"] else "none", "lifecycle_state": "active"}
    final_ok = all(final.get(k) == v for k, v in exp.items())
    items = {x["name"]: E.val(x.get("status")) for x in L["inventory_items"] if x["device"]["id"] == d["id"]}
    writes = [w for r in records for w in r.get("writes", []) if w["outcome"] != E.ALREADY_DESIRED_STATE] + \
             [r["journal"] for r in records if r.get("journal")]
    non_conv = [w for r in records for w in r.get("writes", []) if w["outcome"] in (E.HTTP_FAILURE, E.HTTP_SUCCESS_BUT_NOT_CONVERGED)]
    if mode == "plan":
        result = "PLANNED"
    elif mode == "idempotency":
        result = "PASS" if (not remaining and not writes and final_ok and all(ok.values())) else "FAIL"
    elif mode == "verify":
        result = "PASS" if (not remaining and final_ok and all(ok.values())) else "FAIL"
    else:
        result = "PASS" if (not stop and not remaining and final_ok and all(ok.values()) and not non_conv and not blocked) else "FAIL"
    out(f"Steps total={len(steps(sc))} already_done={len(done)} executed_writes={len(writes)} remaining={remaining} stop={stop}")
    out("Final state      :", json.dumps(final))
    out("Inventory        :", json.dumps(items))
    out("Invariant checks :", json.dumps(ok))
    for k, v in q.items():
        out(f"  Q {k:<36} {v}"[:400])
    out(f"RESULT: {result}")
    payload = {"stage": "18E", "scenario": sc, "mode": mode, "timestamp_utc": stamp, "result": result, "ticket": s["tt"],
               "replacement_ticket": s["rpl"], "change_reference": s["chg"], "device": s["device"], "events": {
                   "failure": EVENTS[s["event"]], "duplicate": EVENTS.get(s["duplicate"]) if s["duplicate"] else None,
                   "clear": EVENTS[s["clear"]]},
               "labels": {"monitoring": "SIMULATED_MONITORING", "remediation": "SIMULATED_REMEDIATION",
                          "ticketing": "simulated J5-style priority TT represented in the Source of Truth (no external ITSM)"},
               "steps_already_done": sorted(done), "records": records, "policy_blocks": policy_blocks, "deduplication": dedupe,
               "blocked": blocked, "stop": stop, "remaining_steps": remaining, "final_state": final, "expected_final_state": exp,
               "final_state_ok": final_ok, "inventory_items": items, "snapshots": snapshots, "questions": q,
               "journal_transitions": [{"id": j["id"], "kind": E.val(j.get("kind")), "created": j.get("created"), "comments": j["comments"]}
                                       for j in sorted(js, key=lambda j: j["id"]) if j["comments"].startswith(f"[{s['tt']}]")],
               "invariants_before": inv_before, "invariants_after": inv_after, "invariant_checks": ok,
               "max_attempts_per_target_action": E.MAX_ATTEMPTS_PER_TARGET_ACTION}
    common.refuse_existing(E.EVID / f"{name}.json", E.LOGS / f"{name}.txt")
    common.write_json(E.EVID / f"{name}.json", payload)
    out(f"Evidence: 07-testing/raw/stage18e/{name}.json")
    E.LOGS.mkdir(parents=True, exist_ok=True)
    (E.LOGS / f"{name}.txt").write_text("\n".join(E.LOGBUF) + "\n", encoding="utf-8")
    sys.exit(0 if result in ("PASS", "PLANNED") else 1)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--scenario", required=True, choices=GATE_ORDER)
    ap.add_argument("--mode", required=True, choices=("plan", "apply", "verify", "idempotency"))
    a = ap.parse_args()
    run(a.scenario, a.mode)
