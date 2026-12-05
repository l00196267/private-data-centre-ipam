"""
Stage 18F shared logic: physical-media audit, native NetBox path tracing of the SIMULATED DCI paths, path readiness and the
Source-of-Truth question set. Pure functions where possible (unit-tested offline in test_stage18f.py).

Reuse (unchanged): stage18c_engine (HTTP, read-back execute_op, DELETE refused, traces) and stage18d_engine (18D-r2 protected
snapshot, immutable r2 baseline check, mode-aware fail-closed results).

Isolation of 18F objects from the protected 18D-r2 set (why no protected hash can move):
  * 18F devices carry brick_id SIM-DCI-01 -> not brownfield (brownfield = no brick_id), not BRK-B01 operational/network scope;
  * no 18F interface is named Ethernet* -> no 18F cable can match the protected fabric-cable rule;
  * no IP address, prefix, VLAN, ASN or config context is created -> T01-T10 and routing intent untouched;
  * 18F devices are not cabled to power, OOB or console -> Power A/B and OOB/console topologies untouched;
  * only the manufacturer "Simulated Infrastructure" is used -> Cisco/Dell types and templates untouched.
"""

import json
import sys
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
import stage18d_engine as D  # noqa: E402

E = D.E
SPEC = yaml.safe_load((E.PROJECT / "05-automation/config/stage18f-physical-media-dci.yaml").read_text(encoding="utf-8"))
FIX = json.loads((E.PROJECT / "05-automation/config/stage18f-optical-fixtures.json").read_text(encoding="utf-8"))
NA = "N/A"
BRICK = SPEC["brick"]

E.ENDPOINTS.update({
    "front_ports": "dcim/front-ports/", "rear_ports": "dcim/rear-ports/", "fp_tpl": "dcim/front-port-templates/",
    "rp_tpl": "dcim/rear-port-templates/", "providers": "circuits/providers/", "circuit_types": "circuits/circuit-types/",
    "circuits": "circuits/circuits/", "circuit_terminations": "circuits/circuit-terminations/",
    "module_bays": "dcim/module-bays/", "device_bays": "dcim/device-bays/",
})
E.OBJ_TYPE.update({
    "dcim/front-ports": "dcim.frontport", "dcim/rear-ports": "dcim.rearport", "dcim/front-port-templates": "dcim.frontporttemplate",
    "dcim/rear-port-templates": "dcim.rearporttemplate", "dcim/interface-templates": "dcim.interfacetemplate",
    "circuits/providers": "circuits.provider", "circuits/circuit-types": "circuits.circuittype", "circuits/circuits": "circuits.circuit",
    "circuits/circuit-terminations": "circuits.circuittermination", "dcim/sites": "dcim.site",
})
D.JOURNAL_TYPES.update({"circuits.circuit", "circuits.provider", "dcim.site"})   # circuit terminations do not support journaling (NetBox HTTP 400)

_base_load = E.load


def load():
    L = _base_load()
    L["id"]["site"] = {s["slug"]: s["id"] for s in L["sites"]}
    L["id"]["provider"] = {p["slug"]: p["id"] for p in L["providers"]}
    L["id"]["circuit_type"] = {c["slug"]: c["id"] for c in L["circuit_types"]}
    L["circuit"] = {c["cid"]: c for c in L["circuits"]}
    for key in ("front_ports", "rear_ports"):
        for x in L[key]:
            L["by_dev"].setdefault(key, {}).setdefault(x["device"]["name"], {})[x["name"]] = x
    return L


E.load = load


# ===================================================================== scope helpers
def is_18f(d):
    return E.cfv(d, "brick_id") == BRICK


def f_devices(L):
    return [L["dev"][n] for n in SPEC["devices"] if n in L["dev"]]


def site_slug(where):
    return SPEC["remote_site"]["slug"] if where == "remote" else None


def term(L, cid, side):
    return next((t for t in L["circuit_terminations"] if t["circuit"]["cid"] == cid and t["term_side"] == side), None)


def endpoint(L, ep):
    """[device, kind, name] or [circuit, cid, side] -> (object_type, live object or None)."""
    if ep[0] == "circuit":
        return "circuits.circuittermination", term(L, ep[1], ep[2])
    kind = {"interface": ("dcim.interface", "interfaces"), "frontport": ("dcim.frontport", "front_ports"),
            "rearport": ("dcim.rearport", "rear_ports")}[ep[1]]
    return kind[0], E.comp(L, kind[1], ep[0]).get(ep[2])


# ===================================================================== media audit (18F-0 / 18F-1)
def media_class_of_cable(rules, ctype):
    if ctype in rules["copper_cables"]:
        return "copper"
    if ctype in rules["fibre_cables"]:
        return "fibre"
    if ctype in rules["integrated_cables"]:
        return "integrated"
    if ctype == "power":
        return "power"
    return "unknown"


def media_finding(rules, iface_type, cable_type):
    """Coherence of one interface end against its cable media. Returns None when coherent, else a finding string."""
    cls = media_class_of_cable(rules, cable_type)
    if iface_type in rules["copper_interfaces"]:
        return None if cls == "copper" else f"copper interface {iface_type} on {cable_type or 'untyped'} cable"
    if iface_type in rules["pluggable_interfaces"]:
        if cls == "copper":
            return f"RJ45/copper cable {cable_type} on pluggable interface {iface_type}"
        return None if cls in ("fibre", "integrated") else f"pluggable interface {iface_type} on {cable_type or 'untyped'} cable"
    if iface_type in ("virtual", "lag"):
        return f"virtual/LAG interface {iface_type} carries a cable"
    return f"generic or unmapped interface type {iface_type}"


def media_audit(L, scope_ids):
    rules = SPEC["media_rules"]
    cab = {c["id"]: c for c in L["cables"]}
    findings, coherent, by_type = [], 0, {}
    for i in L["interfaces"]:
        if i["device"]["id"] not in scope_ids:
            continue
        t = E.val(i["type"])
        by_type[t] = by_type.get(t, 0) + 1
        if t in ("other",):
            findings.append({"object": f"{i['device']['name']}:{i['name']}", "finding": "generic interface type 'other'"})
        if not i.get("cable"):
            continue
        c = cab.get(i["cable"]["id"]) or {}
        f = media_finding(rules, t, c.get("type") or "")
        if f:
            findings.append({"object": f"{i['device']['name']}:{i['name']}", "cable": c.get("label"), "finding": f})
        else:
            coherent += 1
    return {"interface_types": by_type, "cabled_interfaces_coherent": coherent, "findings": findings}


# ===================================================================== native traces
def _obj_label(o):
    url = str(o.get("url") or "")
    if "/circuit-terminations/" in url:
        return ("circuit", (o.get("circuit") or {}).get("cid"), o.get("term_side"))
    kind = ("interface" if "/interfaces/" in url else "frontport" if "/front-ports/" in url else
            "rearport" if "/rear-ports/" in url else "other")
    return ((o.get("device") or {}).get("name"), kind, o.get("name"))


def summarise_trace(tr):
    """NetBox trace (list of [near_terminations, cable, far_terminations]) -> ordered hops + cable labels + far end."""
    hops, cables = [], []
    for near, cable, far in tr:
        for x in (near if isinstance(near, list) else [near]):
            if x:
                hops.append(_obj_label(x))
        if cable:
            cables.append({"label": cable.get("label"), "type": E.val(cable.get("type")) if isinstance(cable.get("type"), dict) else cable.get("type")})
        for x in (far if isinstance(far, list) else [far]):
            if x:
                hops.append(_obj_label(x))
    far_end = E._end(tr[-1][2]) if tr else {}
    return {"hops": hops, "cables": cables, "far_end": _obj_label(far_end) if far_end else None}


def segment_ok(summary, seg):
    """Pure: the traced segment ends at the declared far interface and every hop of the segment is cabled."""
    want = (seg["to"][0], "interface", seg["to"][1])
    return bool(summary) and summary["far_end"] == want and all(c["label"] for c in summary["cables"])


def trace_segment(L, seg):
    i = E.comp(L, "interfaces", seg["from"][0]).get(seg["from"][1])
    if not i or not i.get("cable"):
        return None
    return summarise_trace(E.trace("interfaces", i["id"]))


# ===================================================================== path validation + readiness
def optic_on(L, dev, iface, active_only=True):
    i = E.comp(L, "interfaces", dev).get(iface) or {}
    return [x for x in L["inventory_items"] if x.get("component_type") == "dcim.interface" and x.get("component_id") == i.get("id")
            and (not active_only or E.val(x.get("status")) == "active")]


def fixture_ok(ms, rng):
    """Pure: one SIMULATED measurement set against the SIMULATED expected range."""
    return (ms.get("label") == "SIMULATED" and rng["tx_dbm"][0] <= ms["tx_dbm"] <= rng["tx_dbm"][1]
            and rng["rx_dbm"][0] <= ms["rx_dbm"] <= rng["rx_dbm"][1] and ms["link_loss_db"] <= rng["max_link_loss_db"]
            and ms["connector_inspection"] == "PASS" and ms["polarity"] == "PASS")


def expected_neighbour(path_name):
    p = SPEC["paths"][path_name]
    return list(p["remote_router"])


def path_devices(path_name):
    p = SPEC["paths"][path_name]
    names = []
    for seg in p["segments"]:
        for n in (seg["from"][0], seg["to"][0]):
            if n not in names:
                names.append(n)
    extra = [n for n, d in SPEC["devices"].items() if d["path"] == path_name and n not in names]
    return names + extra


def path_status(L, path_name, measurement_set=None, traces=None, allow_ticket=None):
    """All checks for one DCI path. traces: optional precomputed {segment name: summary} (offline tests)."""
    p = SPEC["paths"][path_name]
    c, detail = {}, {}
    segs = {}
    for seg in p["segments"]:
        s = (traces or {}).get(seg["name"]) if traces is not None else trace_segment(L, seg)
        segs[seg["name"]] = s
        c[f"segment_{seg['name'].split(' ')[0]}_traced"] = segment_ok(s, seg)
    detail["segments"] = segs
    circ = L["circuit"].get(p["circuit"])
    ta, tz = term(L, p["circuit"], "A"), term(L, p["circuit"], "Z")
    c["circuit_active"] = bool(circ) and E.val(circ.get("status")) == "active"
    c["circuit_provider_sim"] = bool(circ) and circ["provider"]["name"] == SPEC["provider"]["name"]
    c["circuit_terminations_a_z_cabled"] = bool(ta and tz and ta.get("cable") and tz.get("cable"))
    c["demarcation_xconnect_recorded"] = bool(ta and tz and ta.get("xconnect_id") and tz.get("xconnect_id") and ta.get("pp_info"))
    tr = segs.get("optical-transport")
    c["transport_passes_channel_and_circuit"] = bool(tr) and any(h[0] == "circuit" and h[1] == p["circuit"] for h in tr["hops"]) \
        and sum(1 for h in tr["hops"] if h[1] == "frontport" and h[2] == p["channel"]) == 2
    ends = [seg["from"] for seg in p["segments"]] + [seg["to"] for seg in p["segments"]]
    c["optics_present_on_every_path_interface"] = all(len(optic_on(L, d, i)) == 1 for d, i in ends)
    devs = [L["dev"].get(n) for n in path_devices(path_name)]
    c["devices_present"] = all(devs)
    c["devices_lifecycle_active"] = all(d and E.cfv(d, "lifecycle_state") == "active" for d in devs)
    c["devices_healthy"] = all(d and E.cfv(d, "health_state") == "healthy" for d in devs)
    c["no_open_tt"] = all(d and (E.cfv(d, "tt_state") in (None, "closed") or (allow_ticket and E.cfv(d, "incident_ticket") == allow_ticket
                                                                               and E.cfv(d, "tt_state") == "validating")) for d in devs)
    c["owner_known"] = all(d and d.get("owner") for d in devs)
    if measurement_set is not None:
        ms = FIX["measurement_sets"][measurement_set]
        c["optical_tx_rx_in_simulated_range"] = fixture_ok(ms, FIX["expected_range"])
        c["lldp_expected_neighbour_observed"] = ms.get("lldp_observed") == expected_neighbour(path_name)
    else:
        c["optical_tx_rx_in_simulated_range"] = NA
        c["lldp_expected_neighbour_observed"] = NA
    reasons = [k for k, v in c.items() if v is False]
    return {"path": path_name, "ready": not reasons, "checks": c, "reasons": reasons, "detail": detail,
            "measurement_set": measurement_set, "expected_neighbour": expected_neighbour(path_name)}


def current_measurement_set(L):
    """Which SIMULATED fixture set describes path A now: derived from the device's last health event (never live telemetry)."""
    d = L["dev"].get("sim-dci-rtr-a") or {}
    ev = E.cfv(d, "last_health_event")
    events = {e["event_id"]: e for e in FIX["events"]}
    return events[ev]["measurement_set"] if ev in events else "baseline"


# ===================================================================== Source-of-Truth questions (18F-9)
def answer_questions(L, measurement_set=None):
    p = SPEC["paths"]["A"]
    dev = L["dev"].get("sim-dci-rtr-a") or {}
    iface = E.comp(L, "interfaces", "sim-dci-rtr-a").get("qsfp28-0/0/0") or {}
    optics = optic_on(L, "sim-dci-rtr-a", "qsfp28-0/0/0")
    allopt = optic_on(L, "sim-dci-rtr-a", "qsfp28-0/0/0", active_only=False)
    ms_name = measurement_set or current_measurement_set(L)
    ms = FIX["measurement_sets"][ms_name]
    st = path_status(L, "A", ms_name)
    seg1 = st["detail"]["segments"].get("local-client (patching canary)") or {}
    tr = st["detail"]["segments"].get("optical-transport") or {}
    circ = L["circuit"].get(p["circuit"]) or {}
    ta, tz = term(L, p["circuit"], "A") or {}, term(L, p["circuit"], "Z") or {}
    events = {e["event_id"]: e for e in FIX["events"]}
    cur = events.get(E.cfv(dev, "last_health_event")) or events["EVT-18F-0001"]
    # the incident's FAILURE event (same correlation key, not healthy); the current event may be the clear event
    ev = next(e for e in FIX["events"] if e["correlation_key"] == cur["correlation_key"] and e["observed_state"] != "healthy")
    cleared = f"; cleared by {cur['event_id']} ({cur['event_type']})" if cur["observed_state"] == "healthy" else ""
    pb = path_status(L, "B")
    return {
        "WHAT failed?": f"{ev['event_id']} {ev['event_type']} on {ev['component']} ({ev['message']}; source {ev['source']}){cleared}",
        "WHERE is it?": f"{dev.get('site', {}).get('name')} / {(dev.get('rack') or {}).get('name')} U{dev.get('position')} / {dev.get('name')}",
        "WHO owns it?": f"{(dev.get('owner') or {}).get('name')} (operational_owner={E.cfv(dev, 'operational_owner')}, criticality={E.cfv(dev, 'criticality')})",
        "WHAT interface?": f"sim-dci-rtr-a:qsfp28-0/0/0 ({E.val(iface.get('type'))})",
        "WHAT optic/media?": "; ".join(f"{o['name']} [{o.get('label')}] status={E.val(o.get('status'))}" for o in allopt)
                             + f" | cable media {[c['type'] for c in seg1.get('cables', [])]}",
        "WHAT connector?": "LC duplex (patch leads / front ports), MPO-12 (backbone rear ports), LC (DWDM line)",
        "WHAT patch path?": " -> ".join(f"{h[0]}:{h[2]}" for h in seg1.get("hops", [])),
        "WHAT physical path?": f"cables {[c['label'] for c in seg1.get('cables', [])] + [c['label'] for c in tr.get('cables', [])]}",
        "WHAT circuit?": f"{circ.get('cid')} status={E.val(circ.get('status'))} A xconnect {ta.get('xconnect_id')} ({ta.get('pp_info')}) / "
                         f"Z xconnect {tz.get('xconnect_id')}; channel {p['channel']} (synthetic)",
        "WHAT provider?": f"{(circ.get('provider') or {}).get('name')} (SIMULATED, fictitious)",
        "WHAT remote endpoint?": f"{p['remote_router'][0]}:{p['remote_router'][1]} at {SPEC['remote_site']['name']} (via "
                                 f"{tr.get('far_end')})",
        "WHAT expected neighbour?": f"{st['expected_neighbour'][0]}:{st['expected_neighbour'][1]} (derived from the SoT path; "
                                   f"LLDP observed {ms.get('lldp_observed')} - SIMULATED fixture '{ms_name}')",
        "WHAT simulated TX/RX result?": f"SIMULATED fixture '{ms_name}': TX {ms['tx_dbm']} dBm, RX {ms['rx_dbm']} dBm, range TX "
                                       f"{FIX['expected_range']['tx_dbm']} RX {FIX['expected_range']['rx_dbm']} -> "
                                       f"{'IN RANGE' if fixture_ok(ms, FIX['expected_range']) else 'OUT OF RANGE'}",
        "WHAT incident?": f"{E.cfv(dev, 'incident_ticket')} state={E.cfv(dev, 'tt_state')} priority={E.cfv(dev, 'tt_priority')} "
                          f"(simulated priority TT in the SoT)",
        "WHAT health?": f"device {E.cfv(dev, 'health_state')}; path A {'ready' if st['ready'] else 'not ready ' + str(st['reasons'])}; "
                        f"path B {'ready' if pb['ready'] else 'not ready ' + str(pb['reasons'])}",
        "WHAT readiness?": f"readiness_state={E.cfv(dev, 'readiness_state')}; active optic {[o['name'] for o in optics]}",
    }
