"""
Stage 18C-1 - LIVE physical discovery of BRK-B01 (console, power, cooling, wireless).

READ-ONLY:
  * every NetBox API call goes through a session guard that refuses any
    method other than GET / HEAD / OPTIONS;
  * the core change-log count is captured before and after the run and
    must be identical (otherwise the script exits non-zero);
  * no ORM / nbshell access.

Outputs (raw evidence, immutable - refuses to overwrite):
  07-testing/raw/stage18c/18c1-physical-discovery.json
  08-evidence/logs/stage18c/18c1-physical-discovery.txt
"""

import collections
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ipam_experiment_common as common  # noqa: E402

PROJECT = Path(__file__).resolve().parent.parent
OUT_JSON = PROJECT / "07-testing/raw/stage18c/18c1-physical-discovery.json"
OUT_TXT = PROJECT / "08-evidence/logs/stage18c/18c1-physical-discovery.txt"
BRICK = "BRK-B01"
C = collections.Counter

# Optional "--dry-run <dir>": write to a scratch directory instead of the evidence paths.
if len(sys.argv) == 3 and sys.argv[1] == "--dry-run":
    OUT_JSON = Path(sys.argv[2]) / OUT_JSON.name
    OUT_TXT = Path(sys.argv[2]) / OUT_TXT.name

common.refuse_existing(OUT_JSON, OUT_TXT)

# ----------------------------------------------------------------- read-only API
nb = common.NetBox()
_request = nb.session.request


def _guarded(method, url, *args, **kwargs):
    if method.upper() not in ("GET", "HEAD", "OPTIONS"):
        raise RuntimeError(f"READ-ONLY GUARD: refused {method} {url}")
    kwargs.setdefault("timeout", 180)
    return _request(method, url, *args, **kwargs)


nb.session.request = _guarded
GETS = {"calls": 0}


def get(path, **params):
    GETS["calls"] += 1
    r = nb.session.get(nb.api(path), params=params)
    r.raise_for_status()
    return r.json()


def all_(path, **params):
    params.setdefault("limit", 500)
    j = get(path, **params)
    out = list(j["results"])
    while j.get("next"):
        GETS["calls"] += 1
        r = nb.session.get(j["next"])
        r.raise_for_status()
        j = r.json()
        out += j["results"]
    return out


def count(path, **params):
    return int(get(path, limit=1, **params)["count"])


def nm(v):
    if isinstance(v, dict):
        return v.get("name") or v.get("model") or v.get("value") or v.get("display")
    return v


def val(v):
    return v.get("value") if isinstance(v, dict) else v


def cf(obj, key):
    """Custom-field value; select fields are flattened to their value."""
    v = (obj.get("custom_fields") or {}).get(key)
    return v.get("value") if isinstance(v, dict) and "value" in v else v


def peer_str(p):
    obj = p.get("device") and p
    if obj:
        return f"{nm(p['device'])}:{p.get('name')}"
    return p.get("display") or p.get("name")


# ----------------------------------------------------------------- snapshot
started = datetime.now(timezone.utc).isoformat()
changes_before = count("core/object-changes/")
status = get("status/")

ENDPOINTS = """dcim/sites dcim/locations dcim/racks dcim/rack-reservations dcim/rack-types dcim/manufacturers
dcim/device-types dcim/device-roles dcim/platforms dcim/devices dcim/modules dcim/interfaces
dcim/console-ports dcim/console-server-ports dcim/console-port-templates dcim/console-server-port-templates
dcim/power-ports dcim/power-outlets dcim/power-port-templates dcim/power-outlet-templates
dcim/power-panels dcim/power-feeds dcim/cables dcim/cable-terminations dcim/cable-bundles
dcim/front-ports dcim/rear-ports dcim/cooling-sources dcim/cooling-feeds dcim/cooling-intakes
dcim/cooling-outflows dcim/cooling-intake-templates dcim/cooling-outflow-templates
wireless/wireless-lan-groups wireless/wireless-lans wireless/wireless-links""".split()
counts = {e: count(e + "/") for e in ENDPOINTS}

# ----------------------------------------------------------------- schema (live)
schema = get("schema/", format="json")
comps = schema["components"]["schemas"]
schema_paths = sorted(p for p in schema["paths"] if "{" not in p)


def enum_of(component, field):
    p = comps.get(component, {}).get("properties", {}).get(field, {})
    if "properties" in p and "value" in p["properties"]:
        return [e for e in p["properties"]["value"].get("enum", []) if e]
    if "enum" in p:
        return [e for e in p["enum"] if e]
    for alt in p.get("allOf", []) + p.get("oneOf", []):
        ref = alt.get("$ref", "").split("/")[-1]
        if ref and "enum" in comps.get(ref, {}):
            return [e for e in comps[ref]["enum"] if e]
    return None


def request_fields(component):
    s = comps.get(component, {})
    return {"fields": sorted(s.get("properties", {}).keys()), "required": s.get("required", [])}


cooling_paths = [p for p in schema_paths if re.search(r"cool|therm|environ|sensor|temperat", p, re.I)]
schema_info = {
    "total_list_paths": len(schema_paths),
    "dcim_list_paths": [p for p in schema_paths if p.startswith("/api/dcim/")],
    "wireless_list_paths": [p for p in schema_paths if p.startswith("/api/wireless/")],
    "cooling_paths": cooling_paths,
    "request_models": {n: request_fields(n) for n in [
        "ConsolePortRequest", "ConsoleServerPortRequest", "ConsoleServerPortTemplateRequest",
        "PowerPortRequest", "PowerOutletRequest", "PowerOutletTemplateRequest",
        "PowerPanelRequest", "PowerFeedRequest", "CableRequest", "RackReservationRequest",
        "CoolingSourceRequest", "CoolingFeedRequest", "CoolingIntakeRequest", "CoolingOutflowRequest",
        "CoolingIntakeTemplateRequest", "CoolingOutflowTemplateRequest",
        "WirelessLANGroupRequest", "WirelessLANRequest", "WirelessLinkRequest"]},
    "enums": {
        "console_port.type": enum_of("ConsolePortRequest", "type"),
        "console_port.speed": enum_of("ConsolePortRequest", "speed"),
        "console_server_port.type": enum_of("ConsoleServerPortRequest", "type"),
        "power_port.type": enum_of("PowerPortRequest", "type"),
        "power_outlet.type": enum_of("PowerOutletRequest", "type"),
        "power_outlet.feed_leg": enum_of("PowerOutletRequest", "feed_leg"),
        "power_feed.type": enum_of("PowerFeedRequest", "type"),
        "power_feed.supply": enum_of("PowerFeedRequest", "supply"),
        "power_feed.phase": enum_of("PowerFeedRequest", "phase"),
        "power_feed.status": enum_of("PowerFeedRequest", "status"),
        "cable.type": enum_of("CableRequest", "type"),
        "cable.status": enum_of("CableRequest", "status"),
        "cooling_source.type": enum_of("CoolingSourceRequest", "type"),
        "cooling_source.status": enum_of("CoolingSourceRequest", "status"),
        "cooling_source.fluid_type": enum_of("CoolingSourceRequest", "fluid_type"),
        "cooling_feed.status": enum_of("CoolingFeedRequest", "status"),
        "cooling_feed.max_flow_unit": enum_of("CoolingFeedRequest", "max_flow_unit"),
        "cooling_intake.type": enum_of("CoolingIntakeRequest", "type"),
        "cooling_outflow.type": enum_of("CoolingOutflowRequest", "type"),
        "rack.airflow": enum_of("RackRequest", "airflow"),
        "rack.cooling_capability": enum_of("RackRequest", "cooling_capability"),
        "device.airflow": enum_of("DeviceRequest", "airflow"),
        "device.cooling_method": enum_of("DeviceRequest", "cooling_method"),
        "wireless_lan.status": enum_of("WirelessLANRequest", "status"),
        "wireless_lan.auth_type": enum_of("WirelessLANRequest", "auth_type"),
    },
    "rack_cooling_power_fields": sorted(k for k in comps.get("Rack", {}).get("properties", {})
                                        if re.search(r"cool|airflow|power|weight", k)),
    "device_cooling_fields": sorted(k for k in comps.get("Device", {}).get("properties", {})
                                    if re.search(r"cool|airflow", k)),
}

# ----------------------------------------------------------------- reference objects
sites = all_("dcim/sites/")
locations = all_("dcim/locations/")
roles = all_("dcim/device-roles/")
dtypes = all_("dcim/device-types/")
manufacturers = all_("dcim/manufacturers/")
platforms = all_("dcim/platforms/")
custom_fields = all_("extras/custom-fields/")
choice_sets = all_("extras/custom-field-choice-sets/")
tags = all_("extras/tags/")
devices = all_("dcim/devices/")
racks = all_("dcim/racks/")
reservations = all_("dcim/rack-reservations/")
cables = all_("dcim/cables/")
console_ports = all_("dcim/console-ports/")
console_server_ports = all_("dcim/console-server-ports/")
power_ports = all_("dcim/power-ports/")
power_outlets = all_("dcim/power-outlets/")
power_panels = all_("dcim/power-panels/")
power_feeds = all_("dcim/power-feeds/")
cp_templates = all_("dcim/console-port-templates/")
csp_templates = all_("dcim/console-server-port-templates/")
pp_templates = all_("dcim/power-port-templates/")
po_templates = all_("dcim/power-outlet-templates/")
interfaces = all_("dcim/interfaces/")
ip_addresses = all_("ipam/ip-addresses/")
prefixes = all_("ipam/prefixes/")
vlans = all_("ipam/vlans/")
asns = all_("ipam/asns/")
cooling = {e: all_(e + "/") for e in ENDPOINTS if "cooling" in e}
wlan_groups = all_("wireless/wireless-lan-groups/")
wlans = all_("wireless/wireless-lans/")
wlinks = all_("wireless/wireless-links/")

dtype_by_id = {t["id"]: t for t in dtypes}
ips_by_if = collections.defaultdict(list)
for ip in ip_addresses:
    if ip.get("assigned_object_type") == "dcim.interface" and ip.get("assigned_object_id"):
        ips_by_if[ip["assigned_object_id"]].append(ip)

# ----------------------------------------------------------------- BRK-B01 devices
brk = sorted([d for d in devices if cf(d, "brick_id") == BRICK], key=lambda d: d["name"])
by_dev = lambda items: collections.defaultdict(list, {})  # noqa: E731
if_by_dev = collections.defaultdict(list)
for i in interfaces:
    if_by_dev[i["device"]["id"]].append(i)
cp_by_dev = collections.defaultdict(list)
for p in console_ports:
    cp_by_dev[p["device"]["id"]].append(p)
csp_by_dev = collections.defaultdict(list)
for p in console_server_ports:
    csp_by_dev[p["device"]["id"]].append(p)
pp_by_dev = collections.defaultdict(list)
for p in power_ports:
    pp_by_dev[p["device"]["id"]].append(p)
po_by_dev = collections.defaultdict(list)
for p in power_outlets:
    po_by_dev[p["device"]["id"]].append(p)


def port_summary(p):
    return {
        "name": p["name"], "type": val(p.get("type")), "cable": (p.get("cable") or {}).get("id"),
        "link_peers": [peer_str(x) for x in (p.get("link_peers") or [])],
        "connected_endpoints": [peer_str(x) for x in (p.get("connected_endpoints") or [])],
        "mark_connected": p.get("mark_connected"),
        **({"maximum_draw": p.get("maximum_draw"), "allocated_draw": p.get("allocated_draw")}
           if "maximum_draw" in p else {}),
        **({"speed": val(p.get("speed"))} if "speed" in p else {}),
    }


def device_record(d):
    t = dtype_by_id[d["device_type"]["id"]]
    ifs = if_by_dev[d["id"]]
    cabled = [i for i in ifs if i.get("cable")]
    loop = next((i for i in ifs if i["name"].lower() == "loopback0"), None)
    mgmt_ifs = [i for i in ifs if i.get("mgmt_only") or re.match(r"mgmt", i["name"], re.I)]
    asn_id = cf(d, "bgp_asn")
    asn_val = None
    if isinstance(asn_id, dict):
        asn_val = asn_id.get("asn") or asn_id.get("display")
    return {
        "id": d["id"], "name": d["name"], "role": nm(d["role"]), "device_type": t["model"],
        "manufacturer": nm(t["manufacturer"]), "platform": nm(d.get("platform")), "status": val(d["status"]),
        "brick_id": cf(d, "brick_id"), "fabric_domain": cf(d, "fabric_domain"),
        "site": nm(d["site"]), "location": nm(d.get("location")), "rack": nm(d.get("rack")),
        "position": d.get("position"), "u_height": t["u_height"], "face": val(d.get("face")),
        "airflow_device": val(d.get("airflow")), "airflow_device_type": val(t.get("airflow")),
        "cooling_method": val(d.get("cooling_method")),
        "owner": nm(d.get("owner")), "operational_owner": cf(d, "operational_owner"),
        "lifecycle_state": cf(d, "lifecycle_state"), "commissioning_state": cf(d, "commissioning_state"),
        "console_required": cf(d, "console_required"), "power_redundancy_class": cf(d, "power_redundancy_class"),
        "management_method": cf(d, "management_method"), "failure_domain": cf(d, "failure_domain"),
        "bgp_asn": asn_val, "bgp_asn_raw": asn_id,
        "loopback0": [ip["address"] for ip in ips_by_if.get(loop["id"], [])] if loop else [],
        "primary_ip4": (d.get("primary_ip4") or {}).get("address"),
        "oob_ip": (d.get("oob_ip") or {}).get("address"),
        "mgmt_interfaces": [{"name": i["name"], "type": val(i["type"]), "mgmt_only": i.get("mgmt_only"),
                             "ips": [ip["address"] for ip in ips_by_if.get(i["id"], [])],
                             "cable": (i.get("cable") or {}).get("id")} for i in mgmt_ifs],
        "serial": d.get("serial"), "asset_tag": d.get("asset_tag"),
        "tags": [x["slug"] for x in d.get("tags", [])],
        "interfaces_total": len(ifs),
        "interfaces_by_type": dict(C(val(i["type"]) for i in ifs)),
        "interfaces_cabled": len(cabled),
        "connected_interfaces": [{"interface": i["name"], "cable": i["cable"]["id"],
                                  "link_peers": [peer_str(x) for x in i.get("link_peers") or []],
                                  "connected_endpoints": [peer_str(x) for x in i.get("connected_endpoints") or []]}
                                 for i in sorted(cabled, key=lambda x: x["name"])],
        "console_ports": [port_summary(p) for p in cp_by_dev[d["id"]]],
        "console_server_ports": [port_summary(p) for p in csp_by_dev[d["id"]]],
        "power_ports": [port_summary(p) for p in pp_by_dev[d["id"]]],
        "power_outlets": [port_summary(p) for p in po_by_dev[d["id"]]],
    }


brk_records = [device_record(d) for d in brk]
all_records = [device_record(d) for d in sorted(devices, key=lambda d: d["name"])]

# ----------------------------------------------------------------- racks
brk_rack_ids = {r["id"] for r in racks if cf(r, "brick_id") == BRICK} | {d["rack"]["id"] for d in brk if d.get("rack")}
used_rack_ids = {d["rack"]["id"] for d in devices if d.get("rack")}
rack_detail = []
for r in sorted([r for r in racks if r["id"] in brk_rack_ids | used_rack_ids], key=lambda r: r["name"]):
    units = get(f"dcim/racks/{r['id']}/elevation/", face="front", exclude="", limit=200)
    units = units["results"] if isinstance(units, dict) else units
    # Elevation is returned in half-U steps (42.5, 42.0, ...): a whole U is occupied if any half is.
    occupied = sorted({int(float(u["id"])) for u in units if u.get("occupied")})
    free = sorted(set(range(1, int(r["u_height"]) + 1)) - set(occupied))
    devs = sorted([{"name": d["name"], "role": nm(d["role"]), "position": d.get("position"),
                    "u_height": dtype_by_id[d["device_type"]["id"]]["u_height"], "face": val(d.get("face")),
                    "brick_id": cf(d, "brick_id")}
                   for d in devices if (d.get("rack") or {}).get("id") == r["id"]],
                  key=lambda x: -(x["position"] or 0))
    res = [{"units": x["units"], "description": x.get("description"), "status": val(x.get("status"))}
           for x in reservations if x["rack"]["id"] == r["id"]]
    rack_detail.append({
        "id": r["id"], "name": r["name"], "role": nm(r.get("role")), "group": nm(r.get("group")),
        "location": nm(r.get("location")), "status": val(r.get("status")), "u_height": r["u_height"],
        "starting_unit": r.get("starting_unit"), "desc_units": r.get("desc_units"),
        "rack_type": nm(r.get("rack_type")), "form_factor": val(r.get("form_factor")),
        "airflow": val(r.get("airflow")), "cooling_capability": val(r.get("cooling_capability")),
        "cooling_capacity": r.get("cooling_capacity"), "max_weight": r.get("max_weight"),
        "brick_id": cf(r, "brick_id"), "owner": nm(r.get("owner")),
        "operational_owner": cf(r, "operational_owner"), "commissioning_state": cf(r, "commissioning_state"),
        "failure_domain": cf(r, "failure_domain"), "is_brk_b01": r["id"] in brk_rack_ids,
        "devices": devs, "occupied_units": occupied, "occupied_count": len(occupied),
        "free_count": len(free), "free_units_top10": sorted(free, reverse=True)[:10],
        "reservations": res, "power_feeds": [f["name"] for f in power_feeds if (f.get("rack") or {}).get("id") == r["id"]],
        "cooling_feeds": [f["name"] for f in cooling["dcim/cooling-feeds"] if (f.get("rack") or {}).get("id") == r["id"]],
    })


def free_slot(rack, height=1):
    occ = set(rack["occupied_units"])
    top = rack["u_height"]
    return [u for u in range(top - height + 1, 0, -1) if all((u + k) not in occ for k in range(height))]


candidates = {}
for rk in rack_detail:
    if rk["is_brk_b01"]:
        fs = free_slot(rk)
        candidates[rk["name"]] = {"free_1u_highest": fs[:6], "adjacent_below_network": [
            u for u in fs if any(d["position"] and u == int(d["position"]) - 1 for d in rk["devices"])]}

# ----------------------------------------------------------------- console / power capability
def templates_for(tlist):
    out = collections.defaultdict(list)
    for t in tlist:
        key = nm(t.get("device_type")) or nm(t.get("module_type"))
        out[key].append({"name": t["name"], "type": val(t.get("type")),
                         **({"maximum_draw": t.get("maximum_draw"), "allocated_draw": t.get("allocated_draw")}
                            if "maximum_draw" in t else {}),
                         **({"power_port": nm(t.get("power_port")), "feed_leg": val(t.get("feed_leg"))}
                            if "feed_leg" in t else {})})
    return dict(out)


device_types = [{"id": t["id"], "manufacturer": nm(t["manufacturer"]), "model": t["model"], "slug": t["slug"],
                 "u_height": t["u_height"], "is_full_depth": t.get("is_full_depth"),
                 "airflow": val(t.get("airflow")), "cooling_method": val(t.get("cooling_method")),
                 "device_count": t.get("device_count"),
                 "template_counts": {k: t.get(k) for k in t if k.endswith("_template_count")}}
                for t in dtypes]

console_capability = {
    "console_ports_total": len(console_ports),
    "console_ports_cabled": sum(1 for p in console_ports if p.get("cable")),
    "console_ports_by_type": dict(C(val(p.get("type")) for p in console_ports)),
    "console_ports_by_device_role": dict(C(nm(next(d for d in devices if d["id"] == p["device"]["id"])["role"])
                                           for p in console_ports)),
    "console_server_ports_total": len(console_server_ports),
    "console_server_role": next(({"name": r["name"], "slug": r["slug"], "device_count": r.get("device_count")}
                                 for r in roles if r["slug"] == "console-server"), None),
    "console_server_devices": [d["name"] for d in devices if d["role"]["slug"] == "console-server"],
    "device_types_with_console_server_templates": sorted({nm(t.get("device_type")) for t in csp_templates}),
    "console_port_templates": templates_for(cp_templates),
    "console_server_port_templates": templates_for(csp_templates),
}
power_capability = {
    "power_ports_total": len(power_ports),
    "power_ports_cabled": sum(1 for p in power_ports if p.get("cable")),
    "power_ports_by_type": dict(C(val(p.get("type")) for p in power_ports)),
    "power_ports_draw_set": sum(1 for p in power_ports if p.get("maximum_draw") or p.get("allocated_draw")),
    "power_ports_by_device": {d["name"]: [p["name"] for p in pp_by_dev[d["id"]]] for d in devices if pp_by_dev[d["id"]]},
    "devices_without_power_ports": [d["name"] for d in devices if not pp_by_dev[d["id"]]],
    "power_outlets_total": len(power_outlets),
    "power_panels": [{"name": p["name"], "site": nm(p["site"]), "location": nm(p.get("location"))} for p in power_panels],
    "power_feeds": [{"name": f["name"], "panel": nm(f["power_panel"]), "rack": nm(f.get("rack"))} for f in power_feeds],
    "pdu_like_devices": [d["name"] for d in devices if po_by_dev[d["id"]] or re.search(r"pdu", d["role"]["slug"] + d["name"], re.I)],
    "pdu_role_exists": any(re.search(r"pdu|power", r["slug"]) for r in roles),
    "power_port_templates": templates_for(pp_templates),
    "power_outlet_templates": templates_for(po_templates),
    "power_redundancy_class_fill": dict(C(str(cf(d, "power_redundancy_class")) for d in devices)),
}


def cable_end(term):
    return {"object_type": term.get("object_type"),
            "object": peer_str(term.get("object") or {}) if term.get("object") else term.get("object_id")}


cable_info = {
    "total": len(cables),
    "by_type": dict(C(val(c.get("type")) for c in cables)),
    "by_status": dict(C(val(c.get("status")) for c in cables)),
    "labelled": sum(1 for c in cables if c.get("label")),
    "termination_object_types": dict(C(t.get("object_type") for c in cables
                                       for t in (c.get("a_terminations") or []) + (c.get("b_terminations") or []))),
    "brk_b01_cables": sum(1 for c in cables if any(
        nm((t.get("object") or {}).get("device") or {}) in {d["name"] for d in brk}
        for t in (c.get("a_terminations") or []) + (c.get("b_terminations") or []))),
    "sample": [{"id": c["id"], "label": c.get("label"), "type": val(c.get("type")),
                "a": [cable_end(t) for t in c.get("a_terminations") or []],
                "b": [cable_end(t) for t in c.get("b_terminations") or []]} for c in cables[:3]],
}
# Live trace sample (GET) for one cabled fabric interface.
trace_sample = None
cab_if = next((i for i in interfaces if i.get("cable") and i["device"]["name"].startswith("dub-b01-r03-tor-a")), None)
if cab_if:
    tr = get(f"dcim/interfaces/{cab_if['id']}/trace/")
    trace_sample = {"interface": f"{cab_if['device']['name']}:{cab_if['name']}", "segments": len(tr),
                    "far_end": [peer_str(x) for x in (tr[-1][2] or [])] if tr and tr[-1][2] else None}

# ----------------------------------------------------------------- cooling
cooling_info = {
    "native_endpoints": cooling_paths,
    "object_counts": {e: len(v) for e, v in cooling.items()},
    "rack_fields_fill": {f: dict(C(str(val(r.get(f))) for r in racks)) for f in ("airflow", "cooling_capability", "cooling_capacity")},
    "device_fields_fill": {f: dict(C(str(val(d.get(f))) for d in devices)) for f in ("airflow", "cooling_method")},
    "device_type_fields_fill": {f: {t["model"]: val(t.get(f)) for t in dtypes} for f in ("airflow", "cooling_method")},
    "cooling_custom_fields": [x["name"] for x in custom_fields if re.search(r"cool|therm|environ", x["name"], re.I)],
}

# ----------------------------------------------------------------- wireless
wireless_ifs = [i for i in interfaces if str(val(i["type"])).startswith("ieee802.11") or i.get("rf_role")]
wireless_info = {
    "wireless_lan_groups": [g["name"] for g in wlan_groups], "wireless_lans": [w["ssid"] for w in wlans],
    "wireless_links": len(wlinks), "wireless_interfaces": [f"{i['device']['name']}:{i['name']}" for i in wireless_ifs],
    "ap_roles": [r["name"] for r in roles if re.search(r"access.?point|\bap\b|wireless", r["name"], re.I)],
    "ap_device_types": [t["model"] for t in dtypes if re.search(r"access.?point|\bap\b|wireless|catalyst 91", t["model"], re.I)],
}

# ----------------------------------------------------------------- management addressing context
mgmt_prefixes = [{"prefix": p["prefix"], "vrf": nm(p.get("vrf")), "status": val(p["status"]), "role": nm(p.get("role")),
                  "vlan": (p.get("vlan") or {}).get("vid") if p.get("vlan") else None, "description": p.get("description")}
                 for p in prefixes if nm(p.get("role")) == "Management"]
mgmt_vlans = [{"vid": v["vid"], "name": v["name"], "role": nm(v.get("role"))} for v in vlans if nm(v.get("role")) == "Management"]

# ----------------------------------------------------------------- choice sets of relevant custom fields
rel_cf = {"console_required", "power_redundancy_class", "failure_domain", "management_method",
          "operational_owner", "lifecycle_state", "commissioning_state", "fabric_domain"}
cf_info = {}
cs_by_id = {c["id"]: c for c in choice_sets}
for x in custom_fields:
    if x["name"] in rel_cf:
        cs = cs_by_id.get((x.get("choice_set") or {}).get("id"))
        cf_info[x["name"]] = {"type": val(x["type"]), "object_types": x["object_types"],
                              "choices": [c[0] for c in (cs or {}).get("extra_choices") or []] if cs else None}

# ----------------------------------------------------------------- brownfield risks (facts only)
names = {d["name"] for d in devices}
risks = {
    "devices_without_brick": [d["name"] for d in devices if not cf(d, "brick_id")],
    "brk_devices_in_racks_without_brick_id": sorted({r["rack"] for r in brk_records
                                                     if not next(x for x in rack_detail if x["name"] == r["rack"])["brick_id"]}),
    "existing_console_or_power_cables": sum(1 for c in cables if any(
        t.get("object_type") in ("dcim.consoleport", "dcim.consoleserverport", "dcim.powerport",
                                 "dcim.poweroutlet", "dcim.powerfeed")
        for t in (c.get("a_terminations") or []) + (c.get("b_terminations") or []))),
    "name_collisions_console_server": [n for n in names if re.search(r"cons|oob|cs-", n, re.I)],
    "name_collisions_pdu": [n for n in names if re.search(r"pdu", n, re.I)],
    "rack_reservations": len(reservations),
    "brownfield_racks_mixed": [r["name"] for r in rack_detail if not r["is_brk_b01"]],
    "power_ports_without_draw": sum(1 for p in power_ports if not p.get("maximum_draw")),
    "console_ports_mark_connected": sum(1 for p in console_ports if p.get("mark_connected")),
    "power_ports_mark_connected": sum(1 for p in power_ports if p.get("mark_connected")),
}

changes_after = count("core/object-changes/")
finished = datetime.now(timezone.utc).isoformat()
unchanged = changes_before == changes_after

payload = {
    "stage": "18C-1", "title": "Live physical discovery (read-only)", "brick": BRICK,
    "started_utc": started, "finished_utc": finished,
    "netbox_version": status.get("netbox-version"), "plugins": status.get("plugins"),
    "read_only_proof": {"method_guard": "GET/HEAD/OPTIONS only", "api_get_calls": GETS["calls"],
                        "object_changes_before": changes_before, "object_changes_after": changes_after,
                        "unchanged": unchanged},
    "endpoint_counts": counts,
    "org": {"sites": [s["name"] for s in sites], "locations": [l["name"] for l in locations],
            "manufacturers": [m["name"] for m in manufacturers], "platforms": [p["name"] for p in platforms],
            "device_roles": [{"name": r["name"], "slug": r["slug"], "device_count": r.get("device_count")} for r in roles],
            "tags": [t["slug"] for t in tags]},
    "device_types": device_types,
    "brk_b01": {"device_count": len(brk), "by_role": dict(C(r["role"] for r in brk_records)),
                "by_fabric": dict(C(str(r["fabric_domain"]) for r in brk_records)), "devices": brk_records},
    "all_devices": all_records,
    "racks": rack_detail,
    "console_server_position_candidates": candidates,
    "cables": cable_info, "trace_sample": trace_sample,
    "console": console_capability, "power": power_capability,
    "cooling": cooling_info, "wireless": wireless_info,
    "management_addressing": {"prefixes": mgmt_prefixes, "vlans": mgmt_vlans},
    "custom_fields": cf_info, "schema": schema_info, "brownfield_risk_facts": risks,
}
common.write_json(OUT_JSON, payload)

# ----------------------------------------------------------------- text log
L = []
p = L.append
p("=" * 100)
p("STAGE 18C-1 - LIVE PHYSICAL DISCOVERY (READ-ONLY)")
p("=" * 100)
p(f"started  {started}\nfinished {finished}\nNetBox {payload['netbox_version']} plugins={payload['plugins']}")
p(f"read-only: GET calls {GETS['calls']}; object-changes before {changes_before} after {changes_after} unchanged={unchanged}")
p("\n-- endpoint counts")
for k, v in counts.items():
    p(f"  {k:42s} {v}")
p(f"\n-- BRK-B01 devices: {len(brk)} by role {payload['brk_b01']['by_role']} by fabric {payload['brk_b01']['by_fabric']}")
p(f"  {'name':22s} {'role':13s} {'type':18s} {'platform':13s} {'rack':12s} {'U':>4s} {'h':>3s} {'face':5s} "
  f"{'fab':9s} {'asn':6s} {'loopback0':16s} {'primary_ip4':16s} if/cab cp(cab) pp(cab) owner/lifecycle")
for r in brk_records:
    p(f"  {r['name']:22s} {r['role']:13s} {r['device_type']:18s} {str(r['platform']):13s} {r['rack']:12s} "
      f"{str(r['position']):>4s} {str(r['u_height']):>3s} {str(r['face']):5s} {str(r['fabric_domain']):9s} "
      f"{str(r['bgp_asn']):6s} {','.join(r['loopback0']):16s} {str(r['primary_ip4']):16s} "
      f"{r['interfaces_total']}/{r['interfaces_cabled']} "
      f"{len(r['console_ports'])}({sum(1 for x in r['console_ports'] if x['cable'])}) "
      f"{len(r['power_ports'])}({sum(1 for x in r['power_ports'] if x['cable'])}) "
      f"{r['owner']}/{r['lifecycle_state']}")
p("\n-- racks (BRK-B01 + any rack holding a device)")
for rk in rack_detail:
    p(f"  {rk['name']:12s} brk={str(rk['brick_id']):8s} role={str(rk['role']):9s} loc={str(rk['location']):12s} "
      f"{rk['u_height']}U occupied={rk['occupied_units']} free={rk['free_count']} reservations={len(rk['reservations'])} "
      f"airflow={rk['airflow']} cooling={rk['cooling_capability']}/{rk['cooling_capacity']} feeds={rk['power_feeds']}")
    for d in rk["devices"]:
        p(f"      U{d['position']} h{d['u_height']} {d['face']} {d['name']} ({d['role']})")
p("\n-- console server position candidates (free 1U, highest first)")
for k, v in candidates.items():
    p(f"  {k}: {v}")
p("\n-- cables")
p(f"  {json.dumps({k: cable_info[k] for k in ('total', 'by_type', 'by_status', 'labelled', 'termination_object_types', 'brk_b01_cables')})}")
p(f"  trace sample: {trace_sample}")
p("\n-- console")
p("  " + json.dumps({k: v for k, v in console_capability.items()}, default=str))
p("\n-- power")
p("  " + json.dumps({k: v for k, v in power_capability.items() if k != "power_ports_by_device"}, default=str))
p("\n-- cooling")
p("  " + json.dumps(cooling_info, default=str))
p("  required fields: " + json.dumps({k: schema_info["request_models"][k]["required"]
                                      for k in schema_info["request_models"] if "Cooling" in k}))
p("  enums: " + json.dumps({k: v for k, v in schema_info["enums"].items() if "cool" in k or "airflow" in k}))
p("\n-- wireless")
p("  " + json.dumps(wireless_info))
p("\n-- management addressing")
p("  " + json.dumps(payload["management_addressing"]))
p("\n-- power/console schema enums")
p("  " + json.dumps({k: v for k, v in schema_info["enums"].items() if k.split(".")[0] in
                     ("console_port", "console_server_port", "power_port", "power_outlet", "power_feed", "cable")}))
p("  required: " + json.dumps({k: v["required"] for k, v in schema_info["request_models"].items() if "Cooling" not in k}))
p("\n-- custom fields (relevant)")
p("  " + json.dumps(cf_info))
p("\n-- brownfield risk facts")
p("  " + json.dumps(risks))
p(f"\nRESULT: read-only {'PASS' if unchanged else 'FAIL'}")
OUT_TXT.parent.mkdir(parents=True, exist_ok=True)
OUT_TXT.write_text("\n".join(L) + "\n", encoding="utf-8")
print("\n".join(L))
print(f"\nwritten: {OUT_JSON}\nwritten: {OUT_TXT}")
sys.exit(0 if unchanged else 1)
