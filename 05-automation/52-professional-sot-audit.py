"""
Professional Source-of-Truth audit of the LIVE NetBox instance. The audit ORIGINATED at Stage 18A and is regenerated
at every checkpoint: its output records `audit_origin_stage` (18A) separately from `current_checkpoint`, which is the
latest stage whose processed final validation is PASS. The frozen Stage 18A result stays in
07-testing/processed/professional-ipam-audit-18a-baseline.json (never rewritten).

READ-ONLY:
  * every NetBox API call goes through a session guard that refuses any
    method other than GET / HEAD / OPTIONS;
  * prefix utilisation is read with the native ORM method
    Prefix.get_utilization() through `manage.py nbshell` (read-only query);
  * config rendering is NOT re-executed (render-config is a POST); the
    rendering capability is evidenced by the frozen 16F/17A artefacts;
  * the core change-log count is captured before and after the audit and
    must be identical.

Outputs (derived, overwritable):
  07-testing/processed/professional-ipam-audit.json
  03-architecture/professional-ipam-gap-analysis.md
"""

import collections
import ipaddress
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ipam_experiment_common as common  # noqa: E402

PROJECT = Path(__file__).resolve().parent.parent
OUT_JSON = PROJECT / "07-testing/processed/professional-ipam-audit.json"
OUT_MD = PROJECT / "03-architecture/professional-ipam-gap-analysis.md"
CONTAINER = os.getenv("NETBOX_CONTAINER", "netbox-lab-netbox-1").strip()
C = collections.Counter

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
    params.setdefault("limit", 200)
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
    if path.rstrip("/") == "core/object-changes":
        params["ordering"] = "id"     # count-only, see change-log adapter note in stage18c_engine (NetBox 4.7.1 SerializerNotFound)
    return int(get(path, limit=1, **params)["count"])


def object_changes_detail():
    """Change records for the governance facts. Observed NetBox 4.7.1 serialization limitation: pages containing internal
    port-mapping change records (dcim.portmapping / dcim.porttemplatemapping) return HTTP 500. Those types are excluded from
    DETAILED serialization only (ids resolved live); the server-side total count still includes them."""
    excl = {}
    for model in ("portmapping", "porttemplatemapping"):
        for o in get("core/object-types/", app_label="dcim", model=model)["results"]:
            if o.get("model") == model:
                excl[f"dcim.{model}"] = o["id"]
    rows = all_("core/object-changes/", ordering="id", **({"changed_object_type_id__n": sorted(excl.values())} if excl else {}))
    return rows, excl


def nm(obj, key):
    v = obj.get(key)
    if isinstance(v, dict):
        return v.get("name") or v.get("slug") or v.get("model") or v.get("display")
    return v


def filled(obj, field):
    return (obj.get("custom_fields") or {}).get(field) not in (None, "", [])


# ----------------------------------------------------------------- snapshot
started = datetime.now(timezone.utc).isoformat()
changes_before = count("core/object-changes/")
status = get("status/")

ENDPOINTS = """dcim/regions dcim/site-groups dcim/sites dcim/locations dcim/rack-groups dcim/rack-roles
dcim/rack-types dcim/racks dcim/rack-reservations dcim/manufacturers dcim/device-types dcim/module-types
dcim/device-roles dcim/platforms dcim/devices dcim/modules dcim/interfaces dcim/front-ports dcim/rear-ports
dcim/console-ports dcim/console-server-ports dcim/power-ports dcim/power-outlets dcim/power-panels
dcim/power-feeds dcim/cables dcim/virtual-chassis dcim/inventory-items dcim/mac-addresses
tenancy/tenant-groups tenancy/tenants tenancy/contact-groups tenancy/contact-roles tenancy/contacts
tenancy/contact-assignments ipam/rirs ipam/aggregates ipam/roles ipam/vrfs ipam/route-targets
ipam/asn-ranges ipam/asns ipam/prefixes ipam/ip-ranges ipam/ip-addresses ipam/vlan-groups ipam/vlans
ipam/services ipam/fhrp-groups wireless/wireless-lan-groups wireless/wireless-lans wireless/wireless-links
circuits/providers circuits/circuits virtualization/clusters virtualization/virtual-machines
vpn/tunnels vpn/l2vpns extras/tags extras/custom-fields extras/custom-field-choice-sets
extras/config-contexts extras/config-templates extras/journal-entries extras/saved-filters
extras/export-templates extras/custom-links extras/event-rules extras/webhooks extras/scripts
core/object-changes core/data-sources core/jobs users/owners users/owner-groups
dcim/cooling-sources dcim/cooling-feeds dcim/cooling-intakes dcim/cooling-outflows""".split()
counts = {ep: count(ep + "/") for ep in ENDPOINTS}

regions, site_groups, sites, locations = (all_(f"dcim/{x}/") for x in ("regions", "site-groups", "sites", "locations"))
rack_groups, rack_roles, rack_types = (all_(f"dcim/{x}/") for x in ("rack-groups", "rack-roles", "rack-types"))
racks = all_("dcim/racks/")
roles = all_("dcim/device-roles/")
platforms = all_("dcim/platforms/")
dtypes = all_("dcim/device-types/")
devices = all_("dcim/devices/")
interfaces = all_("dcim/interfaces/")
console_ports = all_("dcim/console-ports/")
power_ports = all_("dcim/power-ports/")
cables = all_("dcim/cables/")
prefixes = all_("ipam/prefixes/")
ips = all_("ipam/ip-addresses/")
vrfs = all_("ipam/vrfs/")
asns = all_("ipam/asns/")
asn_ranges = all_("ipam/asn-ranges/")
vlans = all_("ipam/vlans/")
vlan_groups = all_("ipam/vlan-groups/")
rirs = all_("ipam/rirs/")
custom_fields = all_("extras/custom-fields/")
tags = all_("extras/tags/")
config_contexts = all_("extras/config-contexts/")
config_templates = all_("extras/config-templates/")

# ----------------------------------------------------------------- organisation
site = sites[0] if sites else {}
org = {
    "regions": [r["name"] for r in regions], "site_groups": [s["name"] for s in site_groups],
    "sites": [s["name"] for s in sites], "locations": [l["name"] for l in locations],
    "site_facility_set": bool(site.get("facility")), "site_physical_address_set": bool(site.get("physical_address")),
    "site_time_zone": site.get("time_zone"), "site_asns_linked": len(site.get("asns") or []),
    "tenants": counts["tenancy/tenants"], "contacts": counts["tenancy/contacts"],
    "contact_assignments": counts["tenancy/contact-assignments"],
}

# ----------------------------------------------------------------- racks
dtype_u = {d["id"]: float(d.get("u_height") or 0) for d in dtypes}
rack_dev = C(d["rack"]["id"] for d in devices if d.get("rack"))
u_used = sum(dtype_u.get(d["device_type"]["id"], 0) for d in devices if d.get("rack") and d.get("position"))
b01_racks = [r for r in racks if r["name"].startswith("DUB-B01-")]
racks_f = {
    "total": len(racks), "status": dict(C(r["status"]["value"] for r in racks)),
    "by_role": dict(C(nm(r, "role") for r in racks)), "by_location": dict(C(nm(r, "location") for r in racks)),
    "rack_groups": len(rack_groups), "rack_types": [t.get("model") for t in rack_types],
    "u_height": dict(C(r["u_height"] for r in racks)), "total_u": sum(r["u_height"] for r in racks),
    "racks_with_devices": len(rack_dev), "u_used": u_used,
    "u_occupancy_pct": round(100 * u_used / max(1, sum(r["u_height"] for r in racks)), 3),
    "racks_with_any_custom_field": sum(1 for r in racks if any(v not in (None, "", []) for v in (r.get("custom_fields") or {}).values())),
    "b01_racks": len(b01_racks), "b01_racks_with_brick_id": sum(1 for r in b01_racks if filled(r, "brick_id")),
    "racks_with_tenant": sum(1 for r in racks if r.get("tenant")),
    "racks_with_facility_id": sum(1 for r in racks if r.get("facility_id")),
    "rack_reservations": counts["dcim/rack-reservations"],
}

# ----------------------------------------------------------------- devices
dev_cf = [f["name"] for f in custom_fields if "dcim.device" in f["object_types"]]
# BRK-B01 *fabric* (2 spines + 14 ToRs). Since Stage 18C the brick_id is also carried by BRK-B01 infrastructure
# (OOB switches, console servers, PDUs); those are assessed in the Stage 18C block and must not dilute fabric metrics
# (e.g. "devices with bgp_asn 16/38" would be a false negative: infrastructure devices run no BGP).
brk_all = [d for d in devices if (d.get("custom_fields") or {}).get("brick_id") == "BRK-B01"]
brk = [d for d in brk_all if nm(d, "role") in ("Spine Switch", "ToR Switch")]
brown = [d for d in devices if d not in brk]
spines = [d for d in brk if nm(d, "role") == "Spine Switch"]
tors = [d for d in brk if nm(d, "role") == "ToR Switch"]
positions = [(nm(d, "rack"), d.get("position"), (d.get("face") or {}).get("value")) for d in devices if d.get("position")]
devices_f = {
    "total": len(devices), "by_role": dict(C(nm(d, "role") for d in devices)),
    "by_status": dict(C(d["status"]["value"] for d in devices)),
    "manufacturers": counts["dcim/manufacturers"], "device_types": [d["model"] for d in dtypes],
    "device_roles": len(roles), "roles_without_devices": [r["name"] for r in roles if not r.get("device_count")],
    "platforms": [p["name"] for p in platforms], "devices_with_platform": sum(1 for d in devices if d.get("platform")),
    "devices_with_primary_ip4": sum(1 for d in devices if d.get("primary_ip4")),
    "devices_with_tenant": sum(1 for d in devices if d.get("tenant")),
    "devices_with_serial": sum(1 for d in devices if d.get("serial")),
    "devices_with_asset_tag": sum(1 for d in devices if d.get("asset_tag")),
    "devices_without_rack": [d["name"] for d in devices if not d.get("rack")],
    "duplicate_rack_positions": [p for p, n in C(positions).items() if n > 1],
    "custom_field_fill_rate": {f: f"{sum(filled(d, f) for d in devices)}/{len(devices)}" for f in dev_cf},
    "brownfield_devices_without_any_custom_field": [d["name"] for d in brown if not any(filled(d, f) for f in dev_cf)],
}
brk_f = {
    "devices": len(brk), "spines": len(spines), "tors": len(tors), "brick_id_devices_incl_infrastructure": len(brk_all),
    "fabric_split": dict(C((d["custom_fields"].get("fabric_domain") or {}).get("value") for d in brk)),
    "platform_set": sum(1 for d in brk if d.get("platform")),
    "primary_ip4_set": sum(1 for d in brk if d.get("primary_ip4")),
    "racks_used": sorted({nm(d, "rack") for d in brk}),
    "placement": [{"device": d["name"], "rack": nm(d, "rack"), "u": d.get("position"),
                   "fabric": (d["custom_fields"].get("fabric_domain") or {}).get("value"),
                   "lifecycle": (d["custom_fields"].get("lifecycle_state") or {}).get("value"),
                   "owner": (d["custom_fields"].get("operational_owner") or {}).get("value"),
                   "tags": [t["slug"] for t in d["tags"]]} for d in sorted(brk, key=lambda x: x["name"])],
    "metadata_complete": sum(1 for d in brk if all(filled(d, f) or isinstance((d.get("custom_fields") or {}).get(f), bool)
                                                   for f in ("brick_id", "fabric_domain", "lifecycle_state", "operational_owner",
                                                             "commissioning_state", "automation_owner", "desired_state"))),
    "tickets_populated": {f: sum(filled(d, f) for d in brk) for f in ("incident_ticket", "replacement_ticket", "change_ticket")},
    "replacement_authorized_true": sum(1 for d in brk if (d.get("custom_fields") or {}).get("replacement_authorized") is True),
}

# ----------------------------------------------------------------- interfaces / physical
if_by_id = {i["id"]: i for i in interfaces}
ip_by_if = collections.defaultdict(list)
for ip in ips:
    if ip.get("assigned_object_type") == "dcim.interface" and ip.get("assigned_object_id"):
        ip_by_if[ip["assigned_object_id"]].append(ip["address"])
cable_ip_consistent, cable_checked = 0, 0
for cab in cables:
    a, b = cab["a_terminations"], cab["b_terminations"]
    # routed fabric links only: OOB mgmt0 access cables (Stage 18C-2, label BRK-B01-OOB-*) carry no /31 by design
    if (len(a) == 1 and len(b) == 1 and a[0]["object_type"] == b[0]["object_type"] == "dcim.interface"
            and not str(cab.get("label") or "").startswith("BRK-B01-OOB-")):
        cable_checked += 1
        ia, ib = ip_by_if.get(a[0]["object_id"], []), ip_by_if.get(b[0]["object_id"], [])
        nets_a = {ipaddress.ip_interface(x).network for x in ia if x.endswith("/31")}
        nets_b = {ipaddress.ip_interface(x).network for x in ib if x.endswith("/31")}
        if nets_a and nets_a & nets_b:
            cable_ip_consistent += 1
trace = {}
cabled_if = next((i for i in interfaces if i.get("cable")), None)
if cabled_if:
    t = get(f"dcim/interfaces/{cabled_if['id']}/trace/")
    trace = {"interface": f"{cabled_if['device']['name']}:{cabled_if['name']}", "segments": len(t),
             "far_end": (t[-1][2][0].get("device", {}).get("name") + ":" + t[-1][2][0].get("name")) if t and t[-1][2] else None}
loopbacks = [i for i in interfaces if i["name"] == "Loopback0"]
physical = {
    "interfaces": len(interfaces), "interfaces_by_type": dict(C(i["type"]["value"] for i in interfaces)),
    "interfaces_cabled": sum(1 for i in interfaces if i.get("cable")),
    "interfaces_with_ip": sum(1 for i in interfaces if i.get("count_ipaddresses")),
    "interfaces_with_vlan_mode": sum(1 for i in interfaces if i.get("mode")),
    "wireless_interfaces": sum(1 for i in interfaces if i["type"]["value"].startswith("ieee802.11") or i["type"]["value"] == "other-wireless"),
    "loopback0_interfaces": len(loopbacks),
    "loopback0_with_slash32": sum(1 for i in loopbacks if any(x.endswith("/32") for x in ip_by_if.get(i["id"], []))),
    "cables": len(cables), "cable_status": dict(C(c_["status"]["value"] for c_ in cables)),
    "cable_types": dict(C(c_.get("type") for c_ in cables)), "cables_labelled": sum(1 for c_ in cables if c_.get("label")),
    "cable_termination_pairs": dict(C(f"{c_['a_terminations'][0]['object_type']}<->{c_['b_terminations'][0]['object_type']}"
                                      for c_ in cables if c_["a_terminations"] and c_["b_terminations"])),
    "interface_cables_checked_against_ipam": cable_checked, "interface_cables_with_matching_31": cable_ip_consistent,
    "sample_trace": trace,
    "console_ports": len(console_ports), "console_ports_cabled": sum(1 for p in console_ports if p.get("cable")),
    "console_server_ports": counts["dcim/console-server-ports"],
    "console_server_devices": sum(1 for d in devices if nm(d, "role") == "Console Server"),
    "devices_console_required_true": sum(1 for d in devices if (d.get("custom_fields") or {}).get("console_required") is True),
    "power_ports": len(power_ports), "power_ports_cabled": sum(1 for p in power_ports if p.get("cable")),
    "power_port_names": dict(C(p["name"] for p in power_ports)),
    "power_outlets": counts["dcim/power-outlets"], "power_panels": counts["dcim/power-panels"],
    "power_feeds": counts["dcim/power-feeds"],
    "power_redundancy_class_filled": sum(filled(d, "power_redundancy_class") for d in devices),
    "front_ports": counts["dcim/front-ports"], "rear_ports": counts["dcim/rear-ports"],
}

# ----------------------------------------------------------------- IPAM
vrf_name = {v["id"]: v["name"] for v in vrfs}
pfx_by_vrf = collections.defaultdict(list)
for p in prefixes:
    pfx_by_vrf[nm(p, "vrf") or "global"].append(ipaddress.ip_network(p["prefix"]))
cross_vrf_overlaps = []
for v, nets in pfx_by_vrf.items():
    if v == "global":
        continue
    for n in nets:
        cov = [g for g in pfx_by_vrf["global"] if n.subnet_of(g)]
        if cov and n.prefixlen == 16:
            cross_vrf_overlaps.append(f"{v}:{n} inside global {min(cov, key=lambda x: x.prefixlen)}")
dup_ips = [k for k, n in C((nm(i, "vrf"), i["address"].split("/")[0]) for i in ips).items() if n > 1]
containers_marked_active = [p["prefix"] for p in prefixes if p["status"]["value"] == "active" and (p.get("children") or 0) > 0]
pfx_cf = [f["name"] for f in custom_fields if "ipam.prefix" in f["object_types"]]
ip_cf = [f["name"] for f in custom_fields if "ipam.ipaddress" in f["object_types"]]

util = {"captured": False}
code = ("import json; from ipam.models import Prefix; "
        "print('UTIL_JSON=' + json.dumps({(str(p.vrf) if p.vrf else 'global') + '|' + str(p.prefix): "
        "[p.status, round(p.get_utilization(), 4)] for p in Prefix.objects.all()}))")
try:
    proc = subprocess.run(["docker", "exec", CONTAINER, "/opt/netbox/venv/bin/python",
                           "/opt/netbox/netbox/manage.py", "nbshell", "--command", code],
                          capture_output=True, text=True, timeout=180)
    m = re.search(r"^UTIL_JSON=(.+)$", proc.stdout, re.M)
    if proc.returncode == 0 and m:
        util = {"captured": True, "method": "native Prefix.get_utilization() via nbshell (read-only)",
                "per_prefix": json.loads(m.group(1))}
    else:
        util["reason"] = f"returncode={proc.returncode}"
except (OSError, subprocess.TimeoutExpired) as exc:
    util["reason"] = type(exc).__name__

leaf24 = [p for p in prefixes if p["prefix"].endswith("/24") and not nm(p, "vrf")]
available_leaf = {p["prefix"]: len(get(f"ipam/prefixes/{p['id']}/available-ips/", limit=0)) for p in leaf24}
available_pfx = {p["prefix"]: len(get(f"ipam/prefixes/{p['id']}/available-prefixes/"))
                 for p in prefixes if p["status"]["value"] == "container"}

ipam = {
    "rirs": [r["name"] for r in rirs], "aggregates": counts["ipam/aggregates"], "prefix_roles": counts["ipam/roles"],
    "vrfs": [{"name": v["name"], "rd": v.get("rd"), "enforce_unique": v.get("enforce_unique")} for v in vrfs],
    "route_targets": counts["ipam/route-targets"],
    "prefixes": len(prefixes), "prefix_status": dict(C(p["status"]["value"] for p in prefixes)),
    "prefix_by_vrf": dict(C(nm(p, "vrf") or "global" for p in prefixes)),
    "prefix_by_length": dict(C(p["prefix"].split("/")[1] for p in prefixes)),
    "prefixes_with_role": sum(1 for p in prefixes if p.get("role")),
    "prefixes_with_vlan": sum(1 for p in prefixes if p.get("vlan")),
    "prefixes_with_tenant": sum(1 for p in prefixes if p.get("tenant")),
    "prefixes_with_scope": sum(1 for p in prefixes if p.get("scope_type")),
    "prefixes_with_tags": sum(1 for p in prefixes if p.get("tags")),
    "prefixes_with_description": sum(1 for p in prefixes if p.get("description")),
    "prefixes_is_pool": sum(1 for p in prefixes if p.get("is_pool")),
    "prefix_custom_field_fill": {f: f"{sum(filled(p, f) for p in prefixes)}/{len(prefixes)}" for f in pfx_cf},
    "reserved_prefixes": [p["prefix"] for p in prefixes if p["status"]["value"] == "reserved"],
    "containers_marked_active": containers_marked_active,
    "cross_vrf_overlaps": cross_vrf_overlaps,
    "ip_ranges": counts["ipam/ip-ranges"],
    "ip_addresses": len(ips), "ip_status": dict(C(i["status"]["value"] for i in ips)),
    "ip_roles": dict(C((i.get("role") or {}).get("value") for i in ips)),
    "ip_by_vrf": dict(C(nm(i, "vrf") or "global" for i in ips)),
    "ip_by_mask": dict(C(i["address"].split("/")[1] for i in ips)),
    "ips_assigned_to_interface": sum(1 for i in ips if i.get("assigned_object_id")),
    "ips_with_dns_name": sum(1 for i in ips if i.get("dns_name")),
    "ips_with_tenant": sum(1 for i in ips if i.get("tenant")),
    "ip_custom_field_fill": {f: f"{sum(filled(i, f) for i in ips)}/{len(ips)}" for f in ip_cf},
    "duplicate_ips_same_vrf": dup_ips,
    "enforce_global_unique_evidence": "08-evidence/logs/t04-global-unique-setting.txt (ENFORCE_GLOBAL_UNIQUE=True); T04 HTTP 400",
    "available_ips_per_global_leaf_24": available_leaf,
    "available_child_prefixes_per_container": available_pfx,
    "utilisation": util,
    "vlan_groups": [g["name"] for g in vlan_groups], "vlans": len(vlans),
    "vlans_detail": [{"vid": v["vid"], "name": v["name"], "status": v["status"]["value"],
                      "role": nm(v, "role"), "tenant": nm(v, "tenant")} for v in vlans],
    "vlans_with_role": sum(1 for v in vlans if v.get("role")),
}

# ----------------------------------------------------------------- routing
cc = config_contexts[0] if config_contexts else {}
CC_ASSIGN_FIELDS = ("regions", "site_groups", "sites", "locations", "device_types", "roles", "platforms",
                    "cluster_types", "cluster_groups", "clusters", "tenant_groups", "tenants", "tags")
assign_keys = [k for k in CC_ASSIGN_FIELDS if cc.get(k)]
br = (cc.get("data") or {}).get("brk_routing", {})
cc_asns = set()
for dev, spec in (br.get("devices") or {}).items():
    cc_asns.add(spec.get("local_asn"))
    for n in spec.get("neighbors", []):
        cc_asns.add(n.get("remote_asn"))
cc_asns.discard(None)
asn_values = sorted(a["asn"] for a in asns)
tor_local = [spec.get("local_asn") for d, spec in (br.get("devices") or {}).items() if spec.get("role") == "tor"]
routing = {
    "asn_ranges": [{"name": r["name"], "start": r["start"], "end": r["end"]} for r in asn_ranges],
    "asns": asn_values, "asn_duplicates": [a for a, n in C(asn_values).items() if n > 1],
    "asns_linked_to_sites": sum(1 for a in asns if a.get("site_count")),
    "asn_descriptions_nonuniform": [a["asn"] for a in asns if a["asn"] >= 65111 and "ASN - " not in (a.get("description") or "")],
    "config_context_asns": sorted(cc_asns), "config_context_asns_equal_asn_objects": sorted(cc_asns) == asn_values,
    "tor_local_asns_unique": len(tor_local) == len(set(tor_local)), "tor_count_in_context": len(tor_local),
    "underlay_vrf": br.get("vrf"), "protocol": br.get("protocol"), "bfd": br.get("bfd"),
    "loopback_pool": next((p["prefix"] for p in prefixes if "loopback" in (p.get("description") or "").lower()), None),
    "loopbacks_slash32": ipam["ip_by_mask"].get("32", 0),
    "routed_link_slash31_prefixes": sum(1 for p in prefixes if p["prefix"].endswith("/31")),
    "routed_link_slash31_ips": ipam["ip_by_mask"].get("31", 0),
    "asn_to_device_binding": "config-context JSON only (no relational ASN<->device link in NetBox)",
}

# ----------------------------------------------------------------- configuration
rendered_dir = PROJECT / "08-evidence/rendered-configs/brk-b01-full"
push_libs = sorted({p.name for p in (PROJECT / "05-automation").glob("*.py")
                    if re.search(r"^\s*(import|from)\s+(netmiko|napalm|scrapli|paramiko|ncclient)\b",
                                 p.read_text(encoding="utf-8", errors="ignore"), re.M)})
config = {
    "config_templates": [{"name": t["name"], "chars": len(t.get("template_code") or ""), "data_source": t.get("data_source")} for t in config_templates],
    "template_assigned_via_platform": [p["name"] for p in platforms if p.get("config_template")],
    "template_assigned_via_role": [r["name"] for r in roles if r.get("config_template")],
    "config_contexts": [{"name": c_["name"], "weight": c_["weight"], "active": c_["is_active"]} for c_ in config_contexts],
    "config_context_assignment_criteria": assign_keys,
    "config_context_scope": "GLOBAL (no assignment criteria: applies to every device)" if not assign_keys else "scoped",
    "rendered_config_files": sorted(p.name for p in rendered_dir.glob("*.cfg")),
    "render_validation_evidence": "08-evidence/rendered-configs/brk-b01-full/brick-b01-full-render-validation.json",
    "render_reexecuted_in_18a": False,
    "device_push_modules_in_repo": push_libs,
}

# ----------------------------------------------------------------- governance
oc, oc_excl = object_changes_detail()
oc_total = count("core/object-changes/")
governance = {
    "object_changes": oc_total, "object_changes_detail_inspected": len(oc),
    "change_log_serializer_exclusions_for_detail_only": {"types": oc_excl, "records": oc_total - len(oc)}, "change_actions": dict(C(o["action"]["value"] for o in oc)),
    "change_users": len({o.get("user_name") for o in oc}), "change_requests": len({o["request_id"] for o in oc}),
    "ipaddress_deletes_logged": sum(1 for o in oc if o["changed_object_type"] == "ipam.ipaddress" and o["action"]["value"] == "delete"),
    "journal_entries": counts["extras/journal-entries"],
    "tags": {t["slug"]: t.get("tagged_items") for t in tags},
    "custom_fields": len(custom_fields), "custom_fields_required": sum(1 for f in custom_fields if f["required"]),
    "custom_field_object_types": {f["name"]: f["object_types"] for f in custom_fields},
    "choice_sets": counts["extras/custom-field-choice-sets"],
    "event_rules": counts["extras/event-rules"], "webhooks": counts["extras/webhooks"],
    "scripts": counts["extras/scripts"], "saved_filters": counts["extras/saved-filters"],
    "export_templates": counts["extras/export-templates"], "data_sources": counts["core/data-sources"],
}
wireless = {k: counts[f"wireless/{k}"] for k in ("wireless-lan-groups", "wireless-lans", "wireless-links")}
wireless["wireless_interfaces"] = physical["wireless_interfaces"]

# ----------------------------------------------------------------- ownership / governance (Stage 18B facts)
owners = all_("users/owners/")
assigns = all_("tenancy/contact-assignments/")
ranges = all_("ipam/ip-ranges/")
aggs = all_("ipam/aggregates/")
glob_reserved = {p["prefix"] for p in prefixes if not p.get("vrf") and p["status"]["value"] == "reserved"}
underlay_pf = [p for p in prefixes if nm(p, "vrf")]
brk_pf = [p for p in underlay_pf if "BRK-B01" in (p.get("description") or "")]
def cfval_(o, f):
    v = (o.get("custom_fields") or {}).get(f)
    return v.get("value") if isinstance(v, dict) else v


gov18 = {
    "owners": [o["name"] for o in owners], "owner_groups": counts["users/owner-groups"],
    "contact_roles": counts["tenancy/contact-roles"], "contacts": counts["tenancy/contacts"],
    "contact_assignments_by_type": dict(C(a["object_type"] for a in assigns)),
    "devices_with_owner": sum(1 for d in devices if d.get("owner")),
    "devices_with_contact": len({a["object_id"] for a in assigns if a["object_type"] == "dcim.device"}),
    "racks_with_owner": sum(1 for r in racks if r.get("owner")),
    "prefixes_with_owner": sum(1 for p in prefixes if p.get("owner")),
    "vlans_with_owner": sum(1 for v in vlans if v.get("owner")),
    "asns_with_owner": sum(1 for a in asns if a.get("owner")),
    "rfc1918_rir": any(r.get("slug") == "rfc-1918" for r in rirs),
    "aggregates": [a["prefix"] for a in aggs],
    "ip_ranges": [f"{r['start_address']}-{r['end_address']} {r['status']['value']}" for r in ranges],
    "underlay_unaccounted_in_global": [p["prefix"] for p in underlay_pf if p["prefix"].endswith("/16") and p["prefix"] not in glob_reserved],
    "underlay_prefixes_with_fabric": f"{sum(filled(p, 'fabric_domain') for p in underlay_pf)}/{len(underlay_pf)}",
    "brk_prefixes_with_brick_id": f"{sum(filled(p, 'brick_id') for p in brk_pf)}/{len(brk_pf)}",
    "prefixes_with_change_ticket": sum(filled(p, "change_ticket") for p in prefixes),
    "prefixes_with_environment": sum(filled(p, "environment") for p in prefixes),
    "prefix_environments": dict(C(cfval_(p, "environment") for p in prefixes)),
    "prefixes_with_valid_lifecycle_status": sum(1 for p in prefixes if p["status"]["value"] in ("container", "active", "reserved", "deprecated")),
    "prefix_owners_in_owner_group": sum(1 for p in prefixes if p.get("owner") and
                                        (next((o for o in owners if o["id"] == p["owner"]["id"]), {}).get("group") or {}).get("name")),
    "devices_with_bgp_asn": sum(filled(d, "bgp_asn") for d in devices),
    "brownfield_missing_lifecycle_or_owner": [d["name"] for d in brown if not filled(d, "lifecycle_state") or not d.get("owner")],
    "devices_missing_criticality": [d["name"] for d in devices if not filled(d, "criticality")],
    "config_context_scoped": bool(assign_keys),
}
facts_ipam_roles = sum(1 for p in prefixes if p.get("role"))

# ----------------------------------------------------------------- repository search
SKIP = {".venv", ".git", "__pycache__"}
# This audit's own script and outputs are excluded so they cannot count themselves.
SELF = {Path(__file__).resolve(), OUT_JSON.resolve(), OUT_MD.resolve(),
        (PROJECT / "08-evidence/logs/stage18a-professional-sot-audit-run.txt").resolve()}
BINARY = {".png", ".pdf", ".pyc", ".jpg", ".jpeg", ".gif", ".zip", ".xlsx", ".docx"}


def repo_hits(pattern, flags=re.I):
    rx, hits = re.compile(pattern, flags), []
    for p in PROJECT.rglob("*"):
        if (not p.is_file() or SKIP & set(p.relative_to(PROJECT).parts) or p.stat().st_size > 5_000_000
                or p.resolve() in SELF or p.suffix.lower() in BINARY):
            continue
        raw = p.read_bytes()
        text = raw.decode("utf-16", errors="ignore") if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else raw.decode("utf-8", errors="ignore")
        for n, line in enumerate(text.splitlines(), 1):
            if rx.search(line):
                hits.append(f"{p.relative_to(PROJECT).as_posix()}:{n}")
    return hits


TERMS = {"BFC": r"\bBFC\b", "J5": r"\bJ5\b", "Morpheus": r"morpheus", "break-fix": r"break[- ]?fix",
         "readiness gate": r"readiness", "return-to-service": r"return[- ]to[- ]service",
         "DIMM": r"\bDIMM\b", "trouble ticket": r"trouble[- ]ticket"}
repo = {k: repo_hits(v, 0 if k in ("BFC", "J5", "DIMM") else re.I) for k, v in TERMS.items()}
bfc_git = subprocess.run(["git", "-C", str(PROJECT), "log", "--all", "--oneline", "-G", r"\bBFC\b"],
                         capture_output=True, text=True).stdout.strip().splitlines()

changes_after = count("core/object-changes/")
facts = {"org": org, "racks": racks_f, "devices": devices_f, "brk_b01": brk_f, "physical": physical,
         "ipam": ipam, "routing": routing, "configuration": config, "governance": governance,
         "wireless": wireless, "ownership_governance": gov18, "repository_search": repo, "bfc_git_history_commits": bfc_git}

# ======================================================================= ASSESSMENT
D, P_, I_, R_, G_, W_ = devices_f, physical, ipam, routing, governance, wireless
ut = util.get("per_prefix", {})
gaps = []


def gap(component, area, expected, current, status_, evidence, risk, action, priority):
    gaps.append({"component": component, "area": area, "expected": expected, "current": current,
                 "status": status_, "evidence": evidence, "risk": risk, "action": action, "priority": priority})


# --- IPAM (P0)
gap("Address-space root (RIR / aggregates)", "IPAM", "RFC 1918 aggregate(s) under an RIR so all space is accounted from a root",
    f"RIRs: {I_['rirs']}; aggregates: {I_['aggregates']}; root is a 10.0.0.0/8 container prefix",
    "PARTIAL", "ipam/aggregates count=0; ipam/rirs", "Space outside 10/8 or across VRFs is not accountable from one root",
    "Create RFC1918 RIR + 10.0.0.0/8 aggregate; keep 10.0.0.0/8 container", "P0")
gap("Prefix hierarchy & status semantics", "IPAM", "containers=container, leaves=active, future=reserved, hierarchy consistent per VRF",
    f"status {I_['prefix_status']}; containers marked active: {I_['containers_marked_active']}",
    "PARTIAL", "ipam/prefixes status/children", "Active /16 and /27 containers count as allocations and distort utilisation/available space",
    "Set 10.60.0.0/16, 10.70.0.0/16, 10.60.1.64/27, 10.70.1.64/27, 10.60.254.0/23 to container (or mark pool) after canary", "P0")
gap("Underlay space vs corporate root", "IPAM", "Every block accounted once; cross-VRF reuse explicit",
    f"cross-VRF overlaps: {I_['cross_vrf_overlaps']}", "PARTIAL", "prefix tree per VRF",
    "10.60/16 and 10.70/16 exist only in DUB-FABRIC-UNDERLAY; the global 10.0.0.0/8 container does not show them as consumed -> could be re-allocated globally",
    "Add global 'reserved' placeholders (or aggregate-level accounting) for 10.60.0.0/16 and 10.70.0.0/16", "P0")
gap("Prefix role / purpose", "IPAM", "Every prefix has a role (mgmt, compute, storage, underlay-p2p, loopback, ...)",
    f"prefix roles defined: {I_['prefix_roles']}; prefixes with role: {I_['prefixes_with_role']}/{I_['prefixes']}",
    "MISSING", "ipam/roles count=0", "Purpose only in free-text description; not queryable or enforceable",
    "Create IPAM roles and assign to all 51 prefixes", "P0")
gap("Prefix ownership / tenant / environment", "IPAM", "Owner (tenant/contact) and environment per prefix",
    f"tenants: {org['tenants']}; prefixes with tenant: {I_['prefixes_with_tenant']}; prefix custom fields: {I_['prefix_custom_field_fill']}",
    "MISSING", "tenancy/tenants=0; prefix custom_fields all empty", "Cannot answer 'who owns this subnet' or 'which environment'",
    "Create tenants (Network, Compute, Storage, Platform) and environment field; populate prefixes", "P0")
gap("Prefix scope (site / location)", "IPAM", "Prefixes scoped to site/location", f"prefixes with scope: {I_['prefixes_with_scope']}/{I_['prefixes']}",
    "MISSING", "prefix.scope_type null on all", "Site/location association of address space not answerable", "Scope prefixes to Dublin site", "P0")
gap("Prefix <-> VLAN", "IPAM", "Each L2 subnet bound to its VLAN", f"prefixes with VLAN: {I_['prefixes_with_vlan']} (all 10 global /24 leaves)",
    "IMPLEMENTED", "prefix.vlan populated on 10/10 /24 leaves", "-", "Add VLAN roles (none defined)", "P2")
gap("Prefix <-> VRF", "IPAM", "Routed domains in VRFs with uniqueness enforced", f"VRFs: {I_['vrfs']}; route-targets: {I_['route_targets']}",
    "IMPLEMENTED", "ipam/vrfs enforce_unique=True; 33 underlay prefixes in VRF", "No RD (acceptable for a single underlay VRF)",
    "Optional RD / route targets when overlay VRFs are added", "P2")
gap("Brick / Fabric tagging of address space", "IPAM", "brick_id / fabric_domain on underlay prefixes",
    f"brick_id {I_['prefix_custom_field_fill'].get('brick_id')}, fabric_domain {I_['prefix_custom_field_fill'].get('fabric_domain')}",
    "PARTIAL", "fields exist for ipam.prefix but unpopulated; fabric only inferable from description/VRF", "BRK/fabric of a prefix not queryable",
    "Populate brick_id and fabric_domain on the 33 underlay prefixes", "P0")
gap("Utilisation", "IPAM", "Native, correct utilisation per prefix",
    f"native utilisation captured: {util.get('captured')}; e.g. 10.20.30.0/24 = {ut.get('global|10.20.30.0/24')}",
    "IMPLEMENTED", "Prefix.get_utilization() via nbshell; T07 validated 47.2441 %", "Container status errors distort parent figures",
    "Fix container status (above)", "P0")
gap("Available-address answer", "IPAM", "available-ips / available-prefixes endpoints", f"available IPs per global /24: {I_['available_ips_per_global_leaf_24']}",
    "IMPLEMENTED", "GET available-ips limit=0 (T07 pagination pitfall documented)", "Default page of 50 misleads clients", "Always use limit=0 in automation", "P0")
gap("Reservation semantics", "IPAM", "Reserved prefixes AND reserved IP ranges / IPs (gateways, VIPs, DHCP)",
    f"reserved prefixes: {I_['reserved_prefixes']}; IP ranges: {I_['ip_ranges']}; IP status: {I_['ip_status']}",
    "PARTIAL", "ipam/ip-ranges=0; no IP with status reserved", "Gateway/infra addresses can be handed out by next-available",
    "Create reserved IP ranges (.1-.9 gateway/infra) on each /24; mark gateways", "P0")
gap("Duplicate / conflict prevention", "IPAM", "Duplicates rejected at write time", f"duplicates in same VRF now: {len(I_['duplicate_ips_same_vrf'])}",
    "IMPLEMENTED", "ENFORCE_GLOBAL_UNIQUE=True; VRF enforce_unique; T04 HTTP 400", "-", "-", "P0")
gap("IP address ownership / DNS", "IPAM", "IP has owner/tenant and DNS name", f"IPs with tenant {I_['ips_with_tenant']}/{I_['ip_addresses']}, with dns_name {I_['ips_with_dns_name']}",
    "MISSING", "ip.tenant / dns_name empty", "Owner of an individual address only via device assignment", "Populate dns_name for infrastructure IPs; tenant where unassigned", "P1")
gap("Allocation / release / reuse history", "IPAM", "Every allocation and release traceable", f"object changes {G_['object_changes']}; IP deletes logged {G_['ipaddress_deletes_logged']}",
    "IMPLEMENTED", "core/object-changes; T08/T09 10/10 traced", "Single API user -> no per-person attribution; no change ticket on IPAM objects",
    "Per-person tokens; change_ticket field on prefix/IP", "P1")
gap("Declared-state reproducibility", "IPAM", "SoT export rebuildable deterministically", "T10: two cold rebuilds identical, re-apply created 0",
    "IMPLEMENTED", "07-testing/raw/t10-rebuild-result.json", "Scope: controlled IPAM subset only", "Extend export to DCIM/routing objects", "P2")

# --- DCIM
gap("Organisation hierarchy", "DCIM", "Region / site group / site / locations", f"{org['regions']} / {org['site_groups']} / {org['sites']} / {org['locations']}",
    "IMPLEMENTED", "dcim/regions,site-groups,sites,locations", "Site facility/physical address empty", "Fill site facility and address", "P2")
gap("Contacts / ownership", "DCIM", "Contacts and contact assignments to sites, racks, devices, prefixes",
    f"contacts {org['contacts']}, assignments {org['contact_assignments']}", "MISSING", "tenancy/contacts=0",
    "No escalation path; ownership is only a select value on 16 devices", "Create contact roles/contacts (Network, DCO, DCEO) and assign", "P1")
gap("Racks", "DCIM", "All racks modelled with role, group, location, type", f"{racks_f['total']} racks; roles {racks_f['by_role']}; {racks_f['rack_groups']} groups",
    "IMPLEMENTED", "dcim/racks", "-", "-", "P2")
gap("Rack metadata", "DCIM", "brick_id / owner / commissioning on racks", f"racks with any custom field {racks_f['racks_with_any_custom_field']}/{racks_f['total']}; B01 racks with brick_id {racks_f['b01_racks_with_brick_id']}/{racks_f['b01_racks']}",
    "MISSING", "rack custom_fields empty", "Rack-level Brick/ownership not queryable", "Populate brick_id/operational_owner/commissioning_state on DUB-B01 racks", "P1")
gap("Rack occupancy", "DCIM", "Device placement with U positions", f"{racks_f['racks_with_devices']} racks used; {racks_f['u_used']:.0f}/{racks_f['total_u']} U ({racks_f['u_occupancy_pct']} %); duplicate positions {D['duplicate_rack_positions']}",
    "IMPLEMENTED", "device.rack/position", "-", "-", "P2")
gap("Brownfield device metadata", "DCIM", "Every device has lifecycle/owner/criticality", f"devices without any custom field: {D['brownfield_devices_without_any_custom_field']}",
    "PARTIAL", "device custom_fields fill: " + ", ".join(f"{k}={v}" for k, v in list(D['custom_field_fill_rate'].items())[:4]),
    "7 of 23 devices cannot answer owner / lifecycle / criticality", "Populate the 7 brownfield devices (no overwrite of existing values)", "P1")
gap("Asset identity", "DCIM", "Serial / asset tag for replacement workflows", f"serial {D['devices_with_serial']}/{D['total']}, asset tag {D['devices_with_asset_tag']}/{D['total']}",
    "MISSING", "device.serial empty", "RMA / replacement cannot be correlated to a physical unit", "Add simulated serial/asset tags", "P1")
gap("BRK-B01 build", "DCIM", "2 spines + 14 ToRs, Fabric A/B, platform, metadata", f"spines {brk_f['spines']}, ToRs {brk_f['tors']}, fabric {brk_f['fabric_split']}, platform {brk_f['platform_set']}/16, metadata complete {brk_f['metadata_complete']}/16",
    "IMPLEMENTED", "dcim/devices brick_id=BRK-B01", "Primary IP not set", "Set Loopback0 as primary_ip4 on 16 BRK devices", "P1")

# --- Routing
gap("Loopbacks", "Routing", "One /32 Loopback0 per fabric device from a pool", f"Loopback0 {P_['loopback0_interfaces']}, with /32 {P_['loopback0_with_slash32']}; pool {R_['loopback_pool']}",
    "IMPLEMENTED", "dcim/interfaces Loopback0 + ipam role=loopback", "-", "-", "P2")
gap("Routed /31 links", "Routing", "/31 per fabric link, both ends assigned, consistent with cabling", f"{R_['routed_link_slash31_prefixes']} /31 prefixes, {R_['routed_link_slash31_ips']} IPs; cables with matching /31 {P_['interface_cables_with_matching_31']}/{P_['interface_cables_checked_against_ipam']}",
    "IMPLEMENTED", "cable <-> IPAM cross-check", "-", "-", "P2")
gap("ASN model", "Routing", "ASN range, unique ASNs, relational binding to devices", f"range {R_['asn_ranges']}; {len(R_['asns'])} ASNs; context==objects {R_['config_context_asns_equal_asn_objects']}; ToR unique {R_['tor_local_asns_unique']}; linked to sites {R_['asns_linked_to_sites']}",
    "PARTIAL", "ipam/asns + config-context brk_routing", "ASN<->device binding only in JSON; ASN 65111 description non-uniform; no site link",
    "Add device 'bgp_asn' (object custom field -> ipam.asn) and link ASNs to site; align 65111 description", "P1")
gap("Underlay VRF", "Routing", "Underlay in dedicated VRF", f"{R_['underlay_vrf']} enforce_unique", "IMPLEMENTED", "ipam/vrfs", "-", "-", "P2")

# --- Configuration
gap("Config template", "Configuration", "Template bound to platform", f"{config['config_templates']} via platform {config['template_assigned_via_platform']}",
    "IMPLEMENTED", "extras/config-templates; platform.config_template", "Template stored inline (no data source / Git)", "Move template to a Git data source", "P2")
gap("Config context scope", "Configuration", "Context scoped to the devices it describes", f"'{config['config_contexts'][0]['name'] if config['config_contexts'] else '-'}': {config['config_context_scope']}",
    "PARTIAL", "config context has no assignment criteria", "BRK-B01 routing intent is inherited by brownfield hypervisors/storage/core",
    "Scope context to tag 'brick' or platform Cisco NX-OS (canary first)", "P1")
gap("Config rendering", "Configuration", "Render candidate configs from SoT", f"{len(config['rendered_config_files'])} rendered configs frozen; validation evidence present",
    "IMPLEMENTED", config["render_validation_evidence"], "Not re-run in 18A (POST)", "-", "P2")
gap("Config deployment", "Configuration", "No push in this project (by design)", f"push modules in repo: {config['device_push_modules_in_repo']}",
    "NOT REQUIRED", "no netmiko/napalm/scrapli import", "-", "Keep render-only", "P3")

# --- Physical connectivity
gap("Interface cabling", "Physical", "All fabric links cabled and traceable", f"{P_['cables']} cables {P_['cable_types']}; labelled {P_['cables_labelled']}; trace {P_['sample_trace']}",
    "IMPLEMENTED", "dcim/cables + interfaces/{id}/trace", "Only spine<->ToR links; no server/core cabling", "Cable brownfield core/hypervisor/storage NICs", "P2")
gap("Console server & console cabling", "Physical", "Console server device, console server ports, console cables", f"console ports {P_['console_ports']} (cabled {P_['console_ports_cabled']}); console server ports {P_['console_server_ports']}; console server devices {P_['console_server_devices']}; console_required=True on {P_['devices_console_required_true']}",
    "MISSING", "dcim/console-server-ports=0", "Out-of-band access path for a failed switch cannot be answered", "Add console server per Brick + 16 console cables (canary)", "P1")
gap("Power A/B", "Physical", "Power panels, feeds A/B, PDU outlets, PSU1->A / PSU2->B", f"power ports {P_['power_ports']} (cabled {P_['power_ports_cabled']}); outlets {P_['power_outlets']}; panels {P_['power_panels']}; feeds {P_['power_feeds']}; power_redundancy_class filled {P_['power_redundancy_class_filled']}",
    "MISSING", "dcim/power-feeds=0", "Power redundancy of a device cannot be proven", "Model panels A/B, feeds, rack PDUs, cable PSU1/PSU2 (canary)", "P1")
gap("Patch panels", "Physical", "Front/rear ports for structured cabling", f"front {P_['front_ports']}, rear {P_['rear_ports']}", "FUTURE", "dcim/front-ports=0", "Low for a lab", "-", "P3")

# --- Wireless
gap("Operational wireless (Ops WLAN)", "Wireless",
    "Operational wireless domain separate from the wired production fabric: WLAN group, Operations SSID, dedicated VLAN + prefix, "
    "AP device(s), site/location, owner. Never attached to the Spine/ToR fabric.",
    f"{W_}", "FUTURE", "wireless/* = 0; no wireless interfaces",
    "No staff/operations connectivity modelled (low risk to IPAM integrity)",
    "DEFERRED (Stage 18C decision) - not required for authoritative private data-centre IPAM/DCIM core; must not delay submission. "
    "Optional later demonstrator: WLAN group 'DUB-OPS', SSID, VLAN + /24 in the management domain, AP in Data Hall A, owner DCO", "P2")
gap("Cooling / environmental", "Physical", "Cooling zones / environmental capacity associated with racks and power",
    "No native NetBox cooling object; no cooling custom fields; nothing modelled", "MISSING",
    "no cooling-related objects or fields in live schema", "Thermal capacity of a rack/row cannot be answered",
    "Model cooling zone per row/location as custom fields (NetBox has no native cooling model)", "P2")

# --- Governance
gap("Change log", "Governance", "Immutable change history with actor", f"{G_['object_changes']} changes, {G_['change_users']} user(s), {G_['change_requests']} requests",
    "PARTIAL", "core/object-changes", "One shared API identity: who changed what is not attributable to a person", "Per-operator tokens / service accounts", "P1")
gap("Journal", "Governance", "Operational notes on objects (incidents, maintenance)", f"journal entries {G_['journal_entries']}", "MISSING",
    "extras/journal-entries=0", "No operational narrative attached to assets", "Write journal entries from workflows", "P1")
gap("Custom-field schema", "Governance", "Governance fields defined and enforced", f"{G_['custom_fields']} fields, required {G_['custom_fields_required']}, {G_['choice_sets']} choice sets",
    "PARTIAL", "extras/custom-fields", "All optional -> incomplete records accepted", "Make core fields required after backfill; add validation", "P1")
gap("Tags", "Governance", "Tags used consistently", f"{G_['tags']}", "PARTIAL", "extras/tags", "managed-terraform/ansible, oob, brownfield unused", "Use or retire unused tags", "P2")
gap("Event-driven automation", "Governance", "Webhooks / event rules / scripts", f"event rules {G_['event_rules']}, webhooks {G_['webhooks']}, scripts {G_['scripts']}",
    "MISSING", "extras/event-rules=0", "SoT changes trigger nothing", "Event rule -> webhook for ticket/monitoring sync", "P2")
gap("Cloud sync fields", "Cloud", "aws_sync_state / terraform_managed reflect reality", f"aws_sync_state {I_['prefix_custom_field_fill'].get('aws_sync_state')}; terraform_managed on devices {D['custom_field_fill_rate'].get('terraform_managed')}",
    "FUTURE", "terraform/ not validated", "-", "Stage 10 Terraform/AWS", "P3")

# --- Operations (implementation requires executable logic + evidence)
OPS = [
    ("Operational health state", "MISSING", "No health/status source; alerting_enabled/telemetry_enabled are booleans only"),
    ("Console Server", "MISSING", "Role exists, 0 devices"),
    ("Console Server Ports", "MISSING", "0 objects"),
    ("Console cabling", "MISSING", "16 console ports, 0 cabled"),
    ("Redundant Power A/B", "MISSING", "32 PSU ports, 0 cabled, 0 feeds/panels"),
    ("Break-Fix TT", "MISSING", "incident_ticket field exists; populated on 0 devices; no workflow code"),
    ("J5-style priority TT", "MISSING", "0 repository occurrences; no code/evidence"),
    ("Morpheus-style readiness gate", "MISSING", "0 repository occurrences; commissioning_state field only"),
    ("DIMM failure workflow", "MISSING", "Only 'PENDING' steps in local tracker"),
    ("Media failure workflow", "MISSING", "No code/evidence"),
    ("Network failure workflow", "MISSING", "No code/evidence"),
    ("Replacement lifecycle", "PARTIAL", "replacement_ticket/replacement_authorized fields + tag replacement-controlled on 16; no state-transition logic"),
    ("Service ownership", "PARTIAL", "operational_owner/service_tier/criticality on 16 BRK devices; 0 contacts; no services"),
    ("Monitoring integration", "MISSING", "monitoring_profile field only; no monitoring system"),
    ("Return-to-service validation", "MISSING", "No code/evidence"),
]
for name, st, why in OPS:
    gap(name, "Operations", "Executable workflow with evidence of state transitions", why, st, "live API + repository search",
        "Operational claims cannot be demonstrated" if st != "UNDEFINED" else "Cannot implement an undefined term",
        "Define term with stakeholder before any work" if st == "UNDEFINED" else "Implement as Stage 18C+ workflow (after physical model)",
        "P1" if st != "UNDEFINED" else "P1 (blocked)")

# BFC: current project interpretation (the Stage 18A 'UNDEFINED' finding stays in historical evidence).
# Public abstraction only: a generic brick-based Clos core/fabric model. No provider-internal detail is modelled or claimed.
gap("BFC", "Routing", "Architectural meaning defined and represented in the SoT",
    "Defined at an abstract level as a brick-based Clos core/fabric architecture; represented by the BRK-B01 spine/ToR brick "
    "(loopbacks, /31 links, private ASNs, underlay VRF, traced cabling). Single brick; inter-brick core tier not modelled; "
    "proprietary implementation details intentionally excluded; not a reproduction of any provider's internal architecture",
    "PARTIAL", "BRK-B01 fabric objects + 03-architecture documentation",
    "Overclaiming risk if presented as a provider standard; public text uses the generic abstraction only",
    "Keep the generic abstraction; model a second brick / inter-brick core tier only if the research scope requires it", "P2")

# ----------------------------------------------------------------- computed re-assessment (rules over live facts)
O18 = gov18
n_pf, n_role = I_["prefixes"], I_["prefixes_with_role"]


EVID18 = {
    "Address-space root (RIR / aggregates)": f"ipam/aggregates count={counts['ipam/aggregates']}; ipam/rirs count={counts['ipam/rirs']}",
    "Prefix hierarchy & status semantics": "ipam/prefixes status / is_pool / children",
    "Underlay space vs corporate root": "global reserved prefixes vs VRF DUB-FABRIC-UNDERLAY /16",
    "Prefix role / purpose": f"ipam/roles count={counts['ipam/roles']}; prefix.role / vlan.role",
    "Prefix ownership / tenant / environment": f"prefix.owner; tenancy/tenants={org['tenants']}",
    "Prefix scope (site / location)": "prefix.scope_type / scope_id",
    "Brick / Fabric tagging of address space": "prefix custom_fields fabric_domain / brick_id",
    "Reservation semantics": f"ipam/ip-ranges count={counts['ipam/ip-ranges']}; reserved prefixes",
    "Contacts / ownership": f"users/owners={counts['users/owners']}; tenancy/contacts={counts['tenancy/contacts']}; tenancy/contact-assignments",
    "Rack metadata": "rack custom_fields + rack.owner",
    "Brownfield device metadata": "device custom_fields (brownfield tag)",
    "ASN model": "ipam/asns sites/description; device custom_field bgp_asn (object -> ipam.asn)",
    "Config context scope": "extras/config-contexts assignment criteria",
    "Journal": f"extras/journal-entries={G_['journal_entries']}",
    "Service ownership": "users/owners; tenancy/contact-assignments",
}


def setrow(component, status_, current):
    row = next(g for g in gaps if g["component"] == component)
    row["status"], row["current"] = status_, current
    if component in EVID18:
        row["evidence"] = EVID18[component]


def full(ratio):
    a, b = ratio.split("/")
    return a == b and b != "0"


setrow("Address-space root (RIR / aggregates)",
       "IMPLEMENTED" if O18["rfc1918_rir"] and "10.0.0.0/8" in O18["aggregates"] else "PARTIAL",
       f"RIRs: {I_['rirs']}; aggregates: {O18['aggregates']}")
setrow("Prefix hierarchy & status semantics", "IMPLEMENTED" if not I_["containers_marked_active"] else "PARTIAL",
       f"status {I_['prefix_status']}; containers marked active: {I_['containers_marked_active']}; pools: {I_['prefixes_is_pool']}")
setrow("Underlay space vs corporate root", "IMPLEMENTED" if not O18["underlay_unaccounted_in_global"] else "PARTIAL",
       f"underlay /16 without a global reservation: {O18['underlay_unaccounted_in_global']}")
setrow("Prefix role / purpose", "IMPLEMENTED" if n_role >= n_pf - 1 else ("PARTIAL" if n_role else "MISSING"),
       f"roles defined {counts['ipam/roles']}; prefixes with role {n_role}/{n_pf} (root 10.0.0.0/8 intentionally role-less); "
       f"VLANs with role {I_['vlans_with_role']}/{I_['vlans']}")
# Stage 18D-0: the 18B rule was a fixed ceiling ("PARTIAL if any owner") that never measured environment, lifecycle or change
# reference. The rule now measures every dimension of the chain prefix -> role -> environment -> owner -> administrative
# domain -> lifecycle -> change reference. Tenancy is NOT required: single organisation, administrative domain = native owner group.
pf_dims = {"owner": O18["prefixes_with_owner"], "administrative_domain (owner group)": O18["prefix_owners_in_owner_group"],
           "environment": O18["prefixes_with_environment"], "lifecycle (native status)": O18["prefixes_with_valid_lifecycle_status"],
           "change reference": O18["prefixes_with_change_ticket"]}
pf_full = all(v == n_pf for v in pf_dims.values()) and n_role >= n_pf - 1
setrow("Prefix ownership / tenant / environment",
       "IMPLEMENTED" if pf_full else ("PARTIAL" if O18["prefixes_with_owner"] else "MISSING"),
       "; ".join(f"{k} {v}/{n_pf}" for k, v in pf_dims.items()) + f"; role {n_role}/{n_pf} (root intentionally role-less); "
       f"environments {O18['prefix_environments']}; tenants {org['tenants']} (tenancy NOT REQUIRED: single administrative domain = native owner group)")
if pf_full:
    next(g for g in gaps if g["component"] == "Prefix ownership / tenant / environment").update(
        evidence="prefix.owner + owner.group; prefix custom field environment; prefix.status; change_ticket; "
                 "07-testing/raw/stage18d/18d0-*",
        risk="Single environment (simulated_lab): the field is ready for production/non-production when they exist",
        action="-", stage="18D-0")
setrow("Prefix scope (site / location)",
       "IMPLEMENTED" if I_["prefixes_with_scope"] == n_pf else ("PARTIAL" if I_["prefixes_with_scope"] else "MISSING"),
       f"prefixes with scope {I_['prefixes_with_scope']}/{n_pf}")
setrow("Brick / Fabric tagging of address space",
       "IMPLEMENTED" if full(O18["underlay_prefixes_with_fabric"]) and full(O18["brk_prefixes_with_brick_id"]) else "PARTIAL",
       f"underlay prefixes with fabric_domain {O18['underlay_prefixes_with_fabric']}; BRK-B01 prefixes with brick_id {O18['brk_prefixes_with_brick_id']}")
setrow("Reservation semantics", "IMPLEMENTED" if O18["ip_ranges"] and I_["reserved_prefixes"] else "PARTIAL",
       f"reserved prefixes {I_['reserved_prefixes']}; reserved IP ranges {len(O18['ip_ranges'])} (gateway/infra .1-.9, not utilised)")
setrow("Contacts / ownership",
       "IMPLEMENTED" if O18["contacts"] and O18["devices_with_owner"] == D["total"] and O18["devices_with_contact"] == D["total"]
       else ("PARTIAL" if O18["contacts"] else "MISSING"),
       f"owners {O18['owners']}; functional contacts {O18['contacts']}; assignments {O18['contact_assignments_by_type']}; "
       f"devices with owner {O18['devices_with_owner']}/{D['total']} and contact {O18['devices_with_contact']}/{D['total']}; "
       f"racks with owner {O18['racks_with_owner']}/{racks_f['total']}")
setrow("Rack metadata", "IMPLEMENTED" if racks_f["b01_racks_with_brick_id"] == racks_f["b01_racks"] else "MISSING",
       f"BRK-B01 racks with brick_id {racks_f['b01_racks_with_brick_id']}/{racks_f['b01_racks']}; racks with owner {O18['racks_with_owner']}/{racks_f['total']}")
setrow("Brownfield device metadata",
       "IMPLEMENTED" if not O18["brownfield_missing_lifecycle_or_owner"] and not O18["devices_missing_criticality"]
       else ("PARTIAL"),
       f"brownfield missing lifecycle/owner {O18['brownfield_missing_lifecycle_or_owner']}; "
       f"devices missing criticality (business input pending) {O18['devices_missing_criticality']}")
setrow("ASN model",
       "IMPLEMENTED" if O18["devices_with_bgp_asn"] == brk_f["devices"] and R_["asns_linked_to_sites"] == len(R_["asns"])
       and not R_["asn_descriptions_nonuniform"] else "PARTIAL",
       f"range {R_['asn_ranges']}; {len(R_['asns'])} ASNs; devices with bgp_asn {O18['devices_with_bgp_asn']}/{brk_f['devices']}; "
       f"ASNs linked to site {R_['asns_linked_to_sites']}/{len(R_['asns'])}; non-uniform descriptions {R_['asn_descriptions_nonuniform']}")
setrow("Config context scope", "IMPLEMENTED" if O18["config_context_scoped"] else "PARTIAL",
       f"'{config['config_contexts'][0]['name'] if config['config_contexts'] else '-'}': criteria {config['config_context_assignment_criteria'] or 'none (global)'}"
       f" tags={cc.get('tags')} (scope present since context creation; 18A reported it unscoped because the audit ignored string-valued tags)")
setrow("Journal", "IMPLEMENTED" if G_["journal_entries"] else "MISSING",
       f"journal entries {G_['journal_entries']} (written by governed automation applies)")
setrow("Service ownership", "PARTIAL", "native owners + functional contacts on devices/prefixes/racks; no service objects or service catalogue")
gap("Change references on governed objects", "Governance", "Each governed change carries a change reference",
    f"prefixes with change_ticket {O18['prefixes_with_change_ticket']}/{n_pf}; change_ticket object types "
    f"{governance['custom_field_object_types'].get('change_ticket')}",
    "IMPLEMENTED" if O18["prefixes_with_change_ticket"] else "MISSING", "extras/custom-fields change_ticket; object custom_fields",
    "Changes cannot be tied to an approved change", "change_ticket on prefix/IP/rack/ASN objects, set by each governed apply", "P1")

# ----------------------------------------------------------------- Stage 18C physical re-assessment (rules over live facts)
# Live counts + the latest read-only 18C-4 trace validation (07-testing/processed/stage18c-physical-connectivity.json).
PHYS_EVID = PROJECT / "07-testing/processed/stage18c-physical-connectivity.json"
v18c4 = json.loads(PHYS_EVID.read_text(encoding="utf-8")) if PHYS_EVID.exists() else {}
v4s = v18c4.get("summary", {})


def cfval(d, f):
    v = (d.get("custom_fields") or {}).get(f)
    return v.get("value") if isinstance(v, dict) else v


brk_ops = [d for d in devices if cfval(d, "brick_id") == "BRK-B01"
           and (d.get("role") or {}).get("slug") in ("spine-switch", "tor-switch", "management-switch", "console-server")]
brk_net_ids = {d["id"] for d in brk_ops if d["role"]["slug"] in ("spine-switch", "tor-switch")}
brk_ops_ids = {d["id"] for d in brk_ops}
cooling_feeds = all_("dcim/cooling-feeds/") if counts["dcim/cooling-feeds"] else []
c18 = {
    "brk_operational_devices": len(brk_ops),
    "console_servers_brk": sum(1 for d in brk_ops if d["role"]["slug"] == "console-server"),
    "brk_network_console_cabled": f"{sum(1 for p in console_ports if p['device']['id'] in brk_net_ids and p.get('cable'))}/"
                                  f"{sum(1 for p in console_ports if p['device']['id'] in brk_net_ids)}",
    "brk_psus_cabled": f"{sum(1 for p in power_ports if p['device']['id'] in brk_ops_ids and p.get('cable'))}/"
                       f"{sum(1 for p in power_ports if p['device']['id'] in brk_ops_ids)}",
    "brk_dual_a_b": f"{sum(1 for d in brk_ops if cfval(d, 'power_redundancy_class') == 'dual_a_b')}/{len(brk_ops)}",
    "brk_racks_cooling_capability": sum(1 for r in racks if r["name"].startswith("DUB-B01-") and r.get("cooling_capability")),
    "brk_racks_with_cooling_feed": len({(f.get("rack") or {}).get("id") for f in cooling_feeds if f.get("rack")}),
    "brk_devices_cooling_method": f"{sum(1 for d in brk_ops if d.get('cooling_method'))}/{len(brk_ops)}",
    "brownfield_power_ports": sum(1 for p in power_ports if not cfval(next((d for d in devices if d["id"] == p["device"]["id"]), {}), "brick_id")),
    "validation_18c4": {"result": v18c4.get("result"), "timestamp_utc": v18c4.get("timestamp_utc"), "evidence": v18c4.get("evidence"),
                        **{k: v4s.get(k) for k in ("devices_pass", "oob_path_valid", "mgmt_ip_valid", "console_path_valid",
                                                    "psu1_reaches_a", "psu2_reaches_b", "pdus_ok")}},
}
facts["stage18c"] = c18
v4ok = v18c4.get("result") == "PASS"
console_ok = (c18["console_servers_brk"] >= 2 and full(c18["brk_network_console_cabled"]) and v4ok
              and v4s.get("console_path_valid") == "16/16")
power_ok = (counts["dcim/power-panels"] >= 2 and counts["dcim/power-feeds"] >= 18 and full(c18["brk_psus_cabled"])
            and full(c18["brk_dual_a_b"]) and v4ok and v4s.get("psu1_reaches_a") == v4s.get("psu2_reaches_b") == "20/20")
# Cooling is assessed in two parts (Stage 18C-5 finding):
#  - topology: native cooling sources -> cooling feeds -> rack association, traced per device by 18C-4;
#  - metadata enrichment: rack.cooling_capability + device.cooling_method. In NetBox 4.7.1 rack.cooling_capability is
#    controlled by the RackType (Rack.RACKTYPE_FIELDS); the single RackType is shared by every rack, so it stays null
#    by scope decision (TYPE-CONTROLLED / NOT SET) and enrichment can only be PARTIAL - never counted as implemented.
racks_brk = [r for r in racks if r["id"] in {(d.get("rack") or {}).get("id") for d in brk_ops}]   # in-scope racks R01-R09
c18["brk_racks_cooling_capability_type_controlled_null"] = sum(1 for r in racks_brk if r.get("rack_type") and not r.get("cooling_capability"))
cooling_topology_ok = (counts["dcim/cooling-sources"] >= 2 and c18["brk_racks_with_cooling_feed"] >= 9 and v4ok
                       and v4s.get("cooling_feed_association") == "20/20")
cooling_enrichment_full = c18["brk_racks_cooling_capability"] >= 9 and full(c18["brk_devices_cooling_method"])
cooling_ok = cooling_topology_ok
EV18C = "07-testing/raw/stage18c/ (18c2-*, 18c3-*, 18c4-*, 18c5-*); 07-testing/processed/stage18c-physical-connectivity.json"
row = next(g for g in gaps if g["component"] == "Console server & console cabling")
row.update(current=f"BRK-B01: console servers {c18['console_servers_brk']}; network console ports cabled {c18['brk_network_console_cabled']}; "
                   f"console server ports {P_['console_server_ports']}; 18C-4 traced console paths {v4s.get('console_path_valid')} "
                   f"(validation {v18c4.get('result')}); brownfield not in scope")
if console_ok:
    row.update(status="IMPLEMENTED", evidence=EV18C, risk="-", action="Brownfield console model (future brownfield phase)")
row = next(g for g in gaps if g["component"] == "Power A/B")
row.update(current=f"panels {counts['dcim/power-panels']}, feeds {counts['dcim/power-feeds']}, outlets {counts['dcim/power-outlets']}; "
                   f"BRK-B01 operational PSUs cabled {c18['brk_psus_cabled']}; power_redundancy_class dual_a_b {c18['brk_dual_a_b']}; "
                   f"18C-4 PSU1->A {v4s.get('psu1_reaches_a')}, PSU2->B {v4s.get('psu2_reaches_b')}; electrical values SIMULATED; "
                   f"brownfield power ports {c18['brownfield_power_ports']} (not modelled)")
if power_ok:
    row.update(status="IMPLEMENTED", evidence=EV18C, risk="Simulated ratings: utilisation/budget cannot be computed (no PSU draw)",
               action="Real ratings + PSU draw when known; brownfield power model")
row = next(g for g in gaps if g["component"] == "Cooling / environmental")
row.update(status="IMPLEMENTED" if cooling_topology_ok else "PARTIAL",
           expected="Cooling topology: cooling sources -> feeds associated with racks (native objects, traceable per device)",
           current=(f"Stage 18A assumption: 'no native NetBox cooling object' (cooling would need custom fields). Stage 18C-1 live-schema "
                    f"correction: NetBox {status.get('netbox-version')} exposes native cooling objects and fields. Now: cooling sources "
                    f"{counts['dcim/cooling-sources']}, cooling feeds {counts['dcim/cooling-feeds']} (BRK racks served {c18['brk_racks_with_cooling_feed']}), "
                    f"racks with cooling_capability {c18['brk_racks_cooling_capability']}, devices with cooling_method {c18['brk_devices_cooling_method']}; "
                    f"intakes/outflows {counts['dcim/cooling-intakes']}/{counts['dcim/cooling-outflows']} (liquid only, not required); "
                    f"no capacity or measurement recorded"),
           evidence="dcim/cooling-sources, dcim/cooling-feeds, rack.cooling_capability, device.cooling_method; " + EV18C,
           risk="Topology/traceability only: thermal capacity is not recorded (no real data)" if cooling_ok else "Thermal capacity of a rack/row cannot be answered",
           action="Record real cooling capacity when known; aisle containment (no native field)" if cooling_ok
           else "Model native cooling sources/feeds per rack (native model exists in 4.7.1)")
for comp_, ok_, cur in (
        ("Console Server", console_ok, f"{c18['console_servers_brk']} BRK-B01 console servers (commissioning deployment -> complete)"),
        ("Console Server Ports", console_ok, f"{P_['console_server_ports']} console server ports"),
        ("Console cabling", console_ok, f"BRK-B01 network console ports cabled {c18['brk_network_console_cabled']}, traced {v4s.get('console_path_valid')}"),
        ("Redundant Power A/B", power_ok, f"PSUs cabled {c18['brk_psus_cabled']}; traced PSU1->A {v4s.get('psu1_reaches_a')}, "
                                          f"PSU2->B {v4s.get('psu2_reaches_b')}; PDU commissioning complete")):
    if ok_:
        next(g for g in gaps if g["component"] == comp_).update(
            status="IMPLEMENTED", current=cur + " (gated plan/canary/apply/verify with state-transition evidence)",
            evidence=EV18C, risk="-", action="-")
gap("Cooling metadata enrichment", "Physical", "rack.cooling_capability and device.cooling_method set on in-scope racks/devices",
    f"device cooling_method {c18['brk_devices_cooling_method']}; rack cooling_capability set {c18['brk_racks_cooling_capability']}/9, "
    f"TYPE-CONTROLLED / NOT SET {c18['brk_racks_cooling_capability_type_controlled_null']}/9 (NetBox 4.7.1 Rack.RACKTYPE_FIELDS; "
    f"shared RackType used by {sum(1 for r in racks if r.get('rack_type'))} racks - not modified, outside BRK-B01 scope)",
    "IMPLEMENTED" if cooling_enrichment_full else "PARTIAL",
    "18c5-K4-canary-20261204T230009Z (HTTP 200, not converged), 18c5-K4-verify (TYPE-CONTROLLED), 18c5-K5-* (cooling_method)",
    "Rack cooling capability not queryable per rack (topology still answers which source/feed serves each rack)",
    "Dedicated BRK RackType or shared-type change only with an explicit cross-brick decision", "P2")
gap("Brownfield physical components", "Physical", "Console/power components and cabling on the 7 brownfield devices",
    f"brownfield power ports {c18['brownfield_power_ports']}; dc-core-01/02 lack the console/power ports their device type defines (template drift)",
    "MISSING", "03-architecture/stage18c-physical-discovery.md section 9", "Brownfield physical redundancy cannot be answered",
    "Explicit component creation in a dedicated brownfield phase (no shared-type change)", "P2")
gap("OOB upstream", "Physical", "OOB switches uplinked to an OOB router/firewall", "OOB switch mgmt0 has an IP but no cable; no OOB upstream device",
    "FUTURE", "03-architecture/stage18c-physical-connectivity.md", "OOB reachability beyond the two OOB switches is not modelled",
    "Model OOB router/firewall and uplinks", "P2")

# ----------------------------------------------------------------- Stage 18D/18E operational re-assessment (rules over live facts)
# Live device fields + the read-only final validation of 65 (07-testing/processed/stage18d-operational-validation.json and
# stage18e-failure-validation.json). Every promotion below requires BOTH the live state and a PASS validation.
D_EVID = PROJECT / "07-testing/processed/stage18d-operational-validation.json"
E_EVID = PROJECT / "07-testing/processed/stage18e-failure-validation.json"
v18d = json.loads(D_EVID.read_text(encoding="utf-8")) if D_EVID.exists() else {}
v18e = json.loads(E_EVID.read_text(encoding="utf-8")) if E_EVID.exists() else {}
op_scope = [d for d in devices if cfval(d, "brick_id") == "BRK-B01" and ((d.get("role") or {}).get("slug") in
            ("spine-switch", "tor-switch", "management-switch", "console-server")
            or any(t.get("slug") == "simulated-test-asset" for t in d.get("tags") or []))]
sims = [d for d in op_scope if any(t.get("slug") == "simulated-test-asset" for t in d.get("tags") or [])]
scen = v18e.get("scenarios", {})
sc_ok = {k: (v.get("verify") or {}).get("result") == "PASS" for k, v in scen.items()}
ec = v18e.get("checks", {})
c18de = {
    "operational_scope_devices": len(op_scope), "simulated_test_assets": [d["name"] for d in sims],
    "synthetic_asset_tag": f"{sum(1 for d in op_scope if str(d.get('asset_tag') or '').startswith('SIM-AT-'))}/{len(op_scope)}",
    "asset_identity_source_simulated": f"{sum(1 for d in op_scope if cfval(d, 'asset_identity_source') == 'simulated')}/{len(op_scope)}",
    "real_serials_all_devices": f"{sum(1 for d in devices if d.get('serial'))}/{len(devices)}",
    "asset_tag_all_devices": f"{sum(1 for d in devices if d.get('asset_tag'))}/{len(devices)}",
    "health_state": f"{sum(1 for d in op_scope if cfval(d, 'health_state'))}/{len(op_scope)}",
    "health_healthy": f"{sum(1 for d in op_scope if cfval(d, 'health_state') == 'healthy')}/{len(op_scope)}",
    "readiness_ready": f"{sum(1 for d in op_scope if cfval(d, 'readiness_state') == 'ready')}/{len(op_scope)}",
    "tickets_on_devices": sorted(filter(None, (cfval(d, "incident_ticket") for d in devices))),
    "open_tickets": sorted(d["name"] for d in devices if cfval(d, "tt_state") not in (None, "closed")),
    "validation_18d": {"result": v18d.get("result"), "timestamp_utc": v18d.get("timestamp_utc")},
    "validation_18e": {"result": v18e.get("result"), "timestamp_utc": v18e.get("timestamp_utc"), "scenarios_verified": sc_ok},
}
facts["stage18de"] = c18de
vd_ok, ve_ok = v18d.get("result") == "PASS", v18e.get("result") == "PASS"
ident_ok = vd_ok and full(c18de["synthetic_asset_tag"]) and full(c18de["asset_identity_source_simulated"])
health_ok = vd_ok and full(c18de["health_state"])
wf_ok = ve_ok and len(sc_ok) == 4 and all(sc_ok.values())
auth_ok = wf_ok and ec.get("scenario_dimm_unauthorised_replacement_blocked") and ec.get("scenario_media_unauthorised_replacement_blocked")
EV18DE = ("07-testing/raw/stage18d/ (18d0-*, 18d-*, 18d5-*), 07-testing/raw/stage18e/ (18e-*, 18de-final-validation-*); "
          "07-testing/processed/stage18d-operational-validation.json, stage18e-failure-validation.json")
SIMNOTE = " SIMULATED: synthetic monitoring fixture, simulated J5-style TT in the SoT (no ITSM), SIMULATED_REMEDIATION."
row = next(g for g in gaps if g["component"] == "Asset identity")
row.update(current=f"operational scope (20 BRK-B01 operational + {len(sims)} simulated test assets): native asset_tag synthetic SIM-AT-* "
                   f"{c18de['synthetic_asset_tag']}, asset_identity_source=simulated {c18de['asset_identity_source_simulated']}; real serials "
                   f"{c18de['real_serials_all_devices']} (never faked); all devices with asset tag {c18de['asset_tag_all_devices']} "
                   f"(brownfield + PDUs without identity)")
if ident_ok:
    row.update(status="PARTIAL", evidence=EV18DE, risk="Identity is synthetic: RMA cannot reference a real unit; brownfield/PDUs have none",
               action="Real vendor serials when hardware exists; asset identity for brownfield and PDUs", stage="18D")
for comp_, ok_, cur in (
        ("Operational health state", health_ok, f"health_state on {c18de['health_state']} operational-scope assets (healthy "
                                                 f"{c18de['health_healthy']}); transitions driven by the 18E workflows; separate from "
                                                 f"lifecycle_state and commissioning_state; brownfield not in scope"),
        ("Break-Fix TT", wf_ok, f"Break-Fix opened/diagnosed/remediated/validated in 4 scenarios; tickets {c18de['tickets_on_devices']}; open {c18de['open_tickets']}"),
        ("J5-style priority TT", wf_ok, "project-defined priority TT (severity x criticality matrix, states OPEN..CLOSED), one journal entry per transition"),
        ("Morpheus-style readiness gate", wf_ok and vd_ok, f"generic readiness gate (10 applicability-aware checks); READY {c18de['readiness_ready']}; "
                                                          f"gate blocked READY while TT open/health not healthy"),
        ("DIMM failure workflow", sc_ok.get("dimm"), "SIMULATED DIMM ECC on simulated compute asset: failure -> TT -> authorised replacement -> RTS -> closed"),
        ("Media failure workflow", sc_ok.get("media"), "SIMULATED media failure on simulated storage asset: degraded -> TT -> authorised replacement -> RTS -> closed"),
        ("Network failure workflow", sc_ok.get("network"), "SIMULATED uplink failure signal on one BRK-B01 ToR: SoT correlation interface->cable->peer->ASN->/31; "
                                                          "no cabling/routing/config change"),
        ("Replacement lifecycle", auth_ok, "REQUESTED -> AUTHORIZED -> REPAIR_OR_REPLACEMENT -> VALIDATING -> RETURN_TO_SERVICE; unauthorised attempt "
                                          "BLOCKED_BY_POLICY with 0 HTTP calls; originals retained (decommissioning), never deleted"),
        ("Return-to-service validation", wf_ok, "health checks + readiness gate PASS required before RETURN_TO_SERVICE, TT RESOLVED, TT CLOSED")):
    if ok_:
        next(g for g in gaps if g["component"] == comp_).update(status="IMPLEMENTED", current=cur + "." + SIMNOTE, evidence=EV18DE,
                                                                risk="Simulation: inputs and tickets are synthetic", action="-", stage="18D/18E")
gap("PSU / power-redundancy failure workflow", "Operations", "Single-PSU failure handled with failure-domain awareness",
    "SIMULATED PSU-A input loss on a dual A/B device: serviceable via PSU-B, health degraded, readiness not_ready until A/B "
    "redundancy restored and validated; Power A/B topology unchanged." + SIMNOTE if sc_ok.get("psu") else "not exercised",
    "IMPLEMENTED" if sc_ok.get("psu") else "MISSING", EV18DE, "Simulation only", "-", "P1")
if wf_ok:
    next(g for g in gaps if g["component"] == "Monitoring integration").update(
        status="PARTIAL", stage="18D",
        current=("deterministic SIMULATED_MONITORING event model (event_id, timestamp, device, component, event_type, severity, "
                 "observed_state, source, correlation_key) ingested into SoT health/TT with de-duplication by correlation key; "
                 "no live monitoring system or telemetry"),
        evidence="05-automation/config/stage18e-monitoring-events.json; " + EV18DE,
        risk="No live signal: health reflects fixtures only", action="Connect a real monitoring source (alerts -> event model)")

# ----------------------------------------------------------------- Stage 18F physical media / optical / DCI re-assessment (rules over evidence)
# Every promotion requires the PASS read-only final validation of 68 (07-testing/processed/stage18f-physical-media-dci-validation.json)
# AND the specific check it relies on. Objects existing is never enough; simulated / conceptual parts are capped at PARTIAL.
F_EVID = PROJECT / "07-testing/processed/stage18f-physical-media-dci-validation.json"
v18f = json.loads(F_EVID.read_text(encoding="utf-8")) if F_EVID.exists() else {}
fck = v18f.get("checks", {})
f_ok = v18f.get("result") == "PASS"
fchk = lambda k: f_ok and fck.get(k) is True  # noqa: E731
EV18F = ("07-testing/raw/stage18f/ (18f-*, 18f-final-validation-*); 07-testing/processed/stage18f-physical-media-dci-validation.json; "
         "03-architecture/stage18f-physical-media-optical-dci.md")
SIMF = " SIMULATED / CONCEPTUAL academic model (fictitious provider, synthetic channels, fixture measurements)."
facts["stage18f"] = {"validation": {"result": v18f.get("result"), "timestamp_utc": v18f.get("timestamp_utc")},
                     "checks_passed": f"{sum(1 for v in fck.values() if v is True)}/{len(fck)}"}
media_ok = fchk("media_audit_no_findings_brk_b01_and_18f") and fchk("media_model_maps_to_native_netbox_enumerations")
patch_ok = fchk("patch_canary_trace_end_to_end")
dci_ok = fchk("dci_primary_path_valid") and fchk("dci_secondary_path_valid") and fchk("provider_circuit_demarcation_traceability") \
    and fchk("paths_independent_no_shared_device_or_circuit")
dwdm_ok = fchk("dwdm_channels_mapped_to_line_positions") and fchk("optical_transport_traces_pass_channel_and_circuit")
optval_ok = fchk("synthetic_measurements_labelled_simulated") and fchk("expected_neighbour_validation_represented")
opticwf_ok = all(fchk(k) for k in ("optic_scenario_verify_pass", "optic_scenario_idempotency_pass", "optic_unauthorised_replacement_blocked_0_http",
                                   "optic_scenario_closed", "readiness_restored_all_18f_devices"))
if patch_ok:
    next(g for g in gaps if g["component"] == "Patch panels").update(
        status="PARTIAL", current="one SIMULATED patching canary (SIM-PP-A / SIM-PP-B, 12xLC front -> MPO-12 rear, single-mode backbone); native "
                                  "trace interface -> front -> rear -> rear -> front -> interface; production fabric links not retrofitted." + SIMF,
        evidence=EV18F, risk="Only one structured path; fabric cabling records stay point-to-point",
        action="Structured patching for production links when real cabling records exist", stage="18F")
for comp_, area_, exp_, ok_, cur_, st_, risk_, act_, pr_ in (
        ("Physical media model", "Physical Media", "Interface / cable / connector media typed natively and coherent", media_ok,
         "media classes (RJ45 copper, serial console, DAC, AOC, SFP+/SFP28/QSFP+/QSFP28, 400G-class OSFP concept, LC, MPO, SMF, MMF) mapped to native "
         "NetBox enumerations; media audit of BRK-B01 + 18F: no RJ45 on production links, no speed/media mismatch, no generic types",
         "IMPLEMENTED", "Interface speed and fabric optic/length not recorded (protected objects not touched)", "-", "P2"),
        ("Pluggable optics inventory", "Physical Media", "Optics recorded per interface with class/connector/media", fchk("F5_live_validation_pass"),
         "generic-class optics (100G-LR4-CLASS, 400G-COHERENT-DWDM-CLASS) as inventory items linked natively to the 12 DCI path interfaces; no SKU/serial",
         "PARTIAL", "Simulated classes only; BRK-B01 fabric optics not modelled", "Real optic inventory from vendor data; fabric optics", "P2"),
        ("DCI provider circuits / cross-connect", "Optical/DCI", "Provider, circuits, A/Z terminations, demarcation and cross-connect", dci_ok,
         "provider SIM-CARRIER-A, circuits SIM-DCI-PRIMARY / SIM-DCI-SECONDARY, site-terminated A/Z with native xconnect_id / pp_info, cabled to "
         "DWDM line ports" + SIMF, "IMPLEMENTED", "Simulation: no real carrier data", "-", "P2"),
        ("Dual-path DCI traceability", "Optical/DCI", "Two independently traceable DCI paths", dci_ok,
         "paths A/B traced natively (router -> patching -> muxponder -> DWDM channel -> circuit -> remote end), no shared device/circuit/channel; "
         "route diversity is a simulated assumption" + SIMF, "IMPLEMENTED", "Diversity assumed, not engineered", "-", "P2"),
        ("Optical transport (DWDM concept)", "Optical/DCI", "Muxponder / mux-demux / channel representation", dwdm_ok,
         "passive mux/demux with 4 synthetic channel front ports mapped to LINE rear-port positions; muxponder 4x100G client / 400G-class line; "
         "client<->line association declared (NetBox trace stops at active devices)", "PARTIAL", "Conceptual: no optical engineering (power budget, ITU grid)",
         "Only if a real optical design becomes in scope", "P3"),
        ("Optical validation metadata", "Optical/DCI", "TX/RX, range, inspection, polarity, loss, expected vs observed neighbour", optval_ok,
         "one link: SIMULATED fixture values (TX/RX/range/loss/inspection/polarity) + expected neighbour derived from the SoT path vs fixture LLDP "
         "observation; never live telemetry", "PARTIAL", "Fixture values only", "Ingest real DOM/LLDP data", "P2"),
        ("High-speed optic failure workflow", "Operations", "Optic failure -> TT -> authorised replacement -> validation -> RTS", opticwf_ok,
         "SIMULATED optic degradation on DCI path A: SoT correlation (interface/optic/patch/circuit/remote end), serviceable via path B, unauthorised "
         "replacement BLOCKED (0 HTTP calls), authorised replacement, TX/RX fixture + expected neighbour + path traces validated, READY, RTS, CLOSED "
         "(18E state machine reused)" + SIMF, "IMPLEMENTED", "Simulation only", "-", "P2")):
    gap(comp_, area_, exp_, cur_ if ok_ else "not demonstrated", st_ if ok_ else "MISSING", EV18F if ok_ else "-", risk_, act_, pr_)
    if ok_:
        gaps[-1]["stage"] = "18F"

# ----------------------------------------------------------------- implementation stage per gap
STAGE_BY_COMPONENT = {
    "Asset identity": "18D", "Event-driven automation": "18D", "Patch panels": "18C",
    "Interface cabling": "18C", "Cooling / environmental": "18C", "Operational wireless (Ops WLAN)": "18C (optional)",
    "Console Server": "18C", "Console Server Ports": "18C", "Console cabling": "18C", "Redundant Power A/B": "18C",
    "Console server & console cabling": "18C", "Power A/B": "18C",
    "Operational health state": "18D", "Monitoring integration": "18D", "J5-style priority TT": "18D",
    "Break-Fix TT": "18D", "Morpheus-style readiness gate": "18E", "DIMM failure workflow": "18E",
    "Media failure workflow": "18E", "Network failure workflow": "18E", "Replacement lifecycle": "18E",
    "Return-to-service validation": "18E", "Service ownership": "18B", "BFC": "abstraction (18A term; generic Clos model)",
    "Cloud sync fields": "Cloud (Terraform -> AWS VPC IPAM)", "Config deployment": "-",
}
for g in gaps:
    if g["status"] in ("IMPLEMENTED",):
        g["stage"] = "done"
    else:
        g["stage"] = STAGE_BY_COMPONENT.get(g["component"], "18B" if g["area"] in ("IPAM", "DCIM", "Routing", "Configuration", "Governance") else "18B")

# ----------------------------------------------------------------- 20 SoT questions
Q = [
    ("What address space exists?", "YES", f"{I_['prefixes']} prefixes, hierarchy under 10.0.0.0/8 + underlay VRF; no aggregate"),
    ("What is allocated?", "YES", f"{I_['ip_addresses']} IPs; status {I_['ip_status']}"),
    ("What is available?", "YES", "available-ips / available-prefixes (limit=0)"),
    ("What is reserved?", "PARTIAL", f"2 reserved /16 prefixes; 0 IP ranges; 0 reserved IPs"),
    ("What is utilisation?", "YES (distorted parents)", "native get_utilization(); containers marked active"),
    ("Who owns it?", "PARTIAL", "operational_owner on 16/23 devices; 0 tenants, 0 contacts, prefixes none"),
    ("What service/environment uses it?", "PARTIAL", "VLAN names / descriptions only; no roles, tenants or services"),
    ("Which site/location/rack/device?", "PARTIAL", "devices: yes; prefixes: no scope"),
    ("Which VLAN?", "YES", "10/10 global leaves"),
    ("Which VRF?", "YES", "DUB-FABRIC-UNDERLAY / global"),
    ("Which Brick?", "PARTIAL", "devices yes (brick_id); racks and prefixes no"),
    ("Which Fabric?", "PARTIAL", "devices yes (fabric_domain + tags); prefixes only by description"),
    ("Which ASN?", "PARTIAL", "ASN objects exist; device binding only in config-context JSON"),
    ("Which lifecycle state?", "PARTIAL", "16/23 devices; not on prefixes/IPs (status only)"),
    ("Which operational owner?", "PARTIAL", "16/23 devices; 0 racks"),
    ("Which automation mechanism?", "PARTIAL", "automation_owner on 16 devices; prefixes empty"),
    ("Can conflicts be prevented?", "YES", "ENFORCE_GLOBAL_UNIQUE + VRF enforce_unique (T04)"),
    ("Can allocation history be traced?", "YES (no per-person actor)", f"{G_['object_changes']} changes, 1 user"),
    ("Can release/reallocation be traced?", "YES", "T08/T09 change-log evidence"),
    ("Can declared state be reproduced?", "YES (IPAM subset)", "T10 identical cold rebuilds"),
]

# ----------------------------------------------------------------- scorecard
SCORE = [
    ("IPAM", 3, "Controlled: hierarchy, VRF, VLAN binding, uniqueness enforced at write, available/utilisation APIs, history and reproducibility proven (T01-T10).",
     "Not 4: no roles, owners, tenants, scope, reserved ranges; containers mis-statused; underlay space not accounted in global root; fields unpopulated on prefixes.",
     "Roles + tenants + scope + reserved ranges + container fix + populated brick/fabric fields, then automated allocation through them."),
    ("DCIM", 2, "Structured: region/site/locations, 200 racks with roles/groups/type, 23 placed devices, no duplicate positions.",
     "Not 3: 7/23 devices without metadata, racks without metadata, no contacts, no serial/asset identity, custom fields not enforced.",
     "Backfill metadata, contacts and asset identity; make core fields required."),
    ("Routing Source of Truth", 3, "Controlled for BRK-B01: 16 /32 loopbacks, 28 /31 links consistent with 28 cables, unique ASNs from a range, underlay VRF, rendered configs validated.",
     "Not 4: ASN<->device binding only in JSON, context unscoped, single Brick only.",
     "Relational ASN binding and scoped context; generate context from SoT objects."),
    ("Physical Connectivity", 2, "Structured: 28 traceable labelled spine<->ToR cables.",
     "Not 3: 0 console cabling, 0 console server ports, 0 power cabling/feeds/panels; brownfield not cabled.",
     "Console server + power A/B model with traces (canary then full Brick)."),
    ("Wireless", 0, "Absent (0 objects). Classified FUTURE / P2: not required for IPAM integrity.",
     "No wireless domain modelled.", "Operational WLAN demonstrator (WLAN group, SSID, VLAN, prefix, AP, location, owner)."),
    ("Operations", 1, "Basic inventory: lifecycle/commissioning/replacement fields and tags on 16 devices.",
     "Not 2: no executable workflow, 0 tickets, 0 journal entries, no health state.",
     "Structured failure->ticket->replacement->validation workflow with evidence."),
    ("Automation", 3, "Controlled: idempotent Python precheck/apply/validate scripts, canaries, read-only guards, rendered configs; NetBox as API-driven SoT.",
     "Not 4: no event rules/webhooks/scripts in NetBox, nothing triggered by SoT changes, no CI.",
     "Event rules/webhooks or scheduled reconciliation; CI checks."),
    ("Governance", 2, "Structured: 2509 change records, 25 custom fields with 14 choice sets, tags.",
     "Not 3: single API identity, 0 journal, all custom fields optional, no change ticket on IPAM objects.",
     "Per-operator identity, required fields, journal usage, change references."),
    ("Cloud Integration", 1, "Basic: aws_sync_state/terraform_managed fields defined; terraform/ draft and read-only reconcile script exist (not validated).",
     "Not 2: no populated sync state, no validated Terraform plan/apply.", "Stage 10 Terraform/AWS with validated plan."),
    ("Monitoring/Observability", 0, "Absent: monitoring_profile/telemetry flags only; no monitoring system or health data.",
     "Fields alone are not capability.", "Integrate a monitoring source and map health to SoT objects."),
]

# ----------------------------------------------------------------- computed answers and maturity (rules)
row_status = {g["component"]: g["status"] for g in gaps}
QA = {
    "What address space exists?": ("YES", f"{n_pf} prefixes under aggregate(s) {O18['aggregates']} (RIR RFC 1918) + VRF DUB-FABRIC-UNDERLAY"),
    "What is utilisation?": ("YES" if not I_["containers_marked_active"] else "YES (distorted parents)",
                             "native get_utilization(); " + ("containers correctly typed" if not I_["containers_marked_active"]
                                                             else f"containers marked active: {I_['containers_marked_active']}")),
    "What is reserved?": ("YES" if row_status["Reservation semantics"] == "IMPLEMENTED" else "PARTIAL",
                          f"reserved prefixes {I_['reserved_prefixes']}; reserved IP ranges {len(O18['ip_ranges'])}"),
    "Who owns it?": ("YES" if O18["devices_with_owner"] == D["total"] and O18["prefixes_with_owner"] == n_pf else "PARTIAL",
                     f"native owner: devices {O18['devices_with_owner']}/{D['total']}, prefixes {O18['prefixes_with_owner']}/{n_pf}, "
                     f"racks {O18['racks_with_owner']}/{racks_f['total']}; contacts {O18['contacts']}"),
    "What service/environment uses it?": ("PARTIAL", f"prefix/VLAN roles {n_role}/{n_pf}; prefix environment {O18['prefixes_with_environment']}/{n_pf} "
                                                     f"{O18['prefix_environments']}; no service objects / service catalogue"),
    "Which site/location/rack/device?": ("YES" if I_["prefixes_with_scope"] == n_pf else "PARTIAL",
                                         f"devices placed; prefixes scoped {I_['prefixes_with_scope']}/{n_pf}"),
    "Which Brick?": ("YES" if racks_f["b01_racks_with_brick_id"] == racks_f["b01_racks"] and full(O18["brk_prefixes_with_brick_id"]) else "PARTIAL",
                     f"devices 16/16; racks {racks_f['b01_racks_with_brick_id']}/{racks_f['b01_racks']}; prefixes {O18['brk_prefixes_with_brick_id']}"),
    "Which Fabric?": ("YES" if full(O18["underlay_prefixes_with_fabric"]) else "PARTIAL",
                      f"devices fabric_domain + tags; underlay prefixes {O18['underlay_prefixes_with_fabric']}"),
    "Which ASN?": ("YES" if row_status["ASN model"] == "IMPLEMENTED" else "PARTIAL",
                   f"bgp_asn relational field on {O18['devices_with_bgp_asn']} devices"),
    "Which lifecycle state?": ("YES" if not O18["brownfield_missing_lifecycle_or_owner"] else "PARTIAL",
                               f"devices with lifecycle {D['custom_field_fill_rate'].get('lifecycle_state')}; prefixes via native status"),
    "Which operational owner?": ("YES" if D["custom_field_fill_rate"].get("operational_owner", "0/1").split("/")[0] == str(D["total"]) else "PARTIAL",
                                 f"devices {D['custom_field_fill_rate'].get('operational_owner')}; BRK-B01 racks with owner field"),
    "Which automation mechanism?": ("YES" if D["custom_field_fill_rate"].get("automation_owner", "0/1").split("/")[0] == str(D["total"]) else "PARTIAL",
                                    f"devices {D['custom_field_fill_rate'].get('automation_owner')}; prefixes {I_['prefix_custom_field_fill'].get('automation_owner')}"),
    "Can allocation history be traced?": ("YES (no per-person actor)",
                                          f"{G_['object_changes']} changes, {G_['change_users']} user; journal {G_['journal_entries']}; change refs on {O18['prefixes_with_change_ticket']} prefixes"),
}
Q = [(q, *QA[q]) if q in QA else (q, a, e) for q, a, e in Q]

dcim3 = (row_status["Contacts / ownership"] == "IMPLEMENTED" and row_status["Rack metadata"] == "IMPLEMENTED"
         and not O18["brownfield_missing_lifecycle_or_owner"])
gov3 = row_status["Journal"] == "IMPLEMENTED" and row_status["Change references on governed objects"] == "IMPLEMENTED" and bool(O18["owners"])
ipam4 = all(g["status"] == "IMPLEMENTED" for g in gaps if g["area"] == "IPAM" and g["priority"] == "P0")
SCORE = [list(s) for s in SCORE]
for s in SCORE:
    if s[0] == "IPAM" and ipam4:
        s[1:] = [4, "Automated: all IPAM P0 governance rows implemented and reconciled by idempotent automation.",
                 "Not 5: no event-driven integration of IPAM data; IP-level ownership/DNS still MISSING (P1); single (simulated) environment. "
                 "(Level-4 criterion defined in Stage 18B: all IPAM P0 rows IMPLEMENTED and reconciled by idempotent automation; "
                 "met after 18D-0 closed the environment dimension.)",
                 "IP-level ownership/DNS; event-driven sync; enforce required prefix metadata at write time."]
    elif s[0] == "IPAM" and O18["prefixes_with_owner"]:
        s[1:] = [3, "Controlled: hierarchy with aggregate, roles, native owners, scope, reservations, corrected container states, "
                    "uniqueness at write, history and reproducibility (T01-T10).",
                 ("Not 4: P0 rows still open: " + ", ".join(open_ipam_p0) if (open_ipam_p0 := [g["component"] for g in gaps if g["area"] == "IPAM" and g["priority"] == "P0" and g["status"] != "IMPLEMENTED"])
                  else "Not 4: all IPAM P0 rows closed (18D-0 environment dimension), but IP-level ownership/DNS is MISSING (P1), "
                       "governance fields are validated by report rather than enforced, and there is a single (simulated) environment."),
                 "Close the remaining P0 rows (environment dimension), then IP-level ownership/DNS." if open_ipam_p0
                 else "IP-level ownership/DNS; enforce required prefix metadata at write time."]
    elif s[0] == "DCIM" and dcim3:
        s[1:] = [3, "Controlled: every device has a native owner and functional contact, brownfield lifecycle/owner filled without overwrite, "
                    "BRK-B01 racks carry Brick/owner/commissioning metadata; governance validation report in 53.",
                 "Not 4: no serial/asset identity, criticality pending for brownfield, no physical power/console model.",
                 "Asset identity + physical model (18C) under automation."]
    elif s[0] == "Governance" and gov3:
        s[1:] = [3, "Controlled: native ownership model, journal entries and change references written by every governed apply, "
                    "gated plan/canary/apply/verify workflow with invariant checks.",
                 "Not 4: single shared API identity; custom fields still optional (validated by report, not enforced); no event rules.",
                 "Per-operator identities, enforced required fields, event-driven controls."]
    elif s[0] == "Routing Source of Truth" and row_status["ASN model"] == "IMPLEMENTED" and O18["config_context_scoped"]:
        s[3] = ("Not 4: single Brick only; routing intent (context JSON) is rendered but not validated against running state "
                "or pushed by automation.")
        s[4] = "Generate the routing context from SoT objects (bgp_asn, cables, prefixes) and validate rendered vs running state; a second Brick."
    elif s[0] == "Physical Connectivity" and console_ok and power_ok:
        s[1:] = [3, f"Controlled: BRK-B01 OOB, console and A/B power modelled with native objects and traced end-to-end for "
                    f"{v4s.get('devices_pass')} operational devices (18C-4), plus the 28 fabric cables; created by gated, idempotent "
                    f"automation with change references and journal entries" + ("; native cooling trace rack -> feed -> source." if cooling_ok else "."),
                 "Not 4: brownfield devices not cabled/powered, OOB upstream not modelled, no patch panels, electrical/thermal values simulated, "
                 "validation runs on demand (not continuous / event-driven).",
                 "Brownfield physical model, OOB upstream, continuous trace validation (scheduled or event-driven)."]
    elif s[0] == "Operations" and wf_ok and auth_ok and health_ok and vd_ok:
        s[1:] = [3, "Controlled: executable failure -> J5-style priority TT -> Break-Fix -> authorised replacement -> validation -> "
                    "readiness gate -> return-to-service workflow, exercised in 4 scenarios (DIMM, storage media, network link, PSU) with compare-and-set "
                    "transitions, read-back on every write, one journal entry per transition, replacement blocked without explicit "
                    "authorisation, duplicate-event suppression and verified idempotency (second apply = 0 writes)." + SIMNOTE,
                 "Not 4: events come from a deterministic fixture (no live monitoring), tickets are simulated in the SoT (no ITSM "
                 "integration), workflows run on demand (not event-driven), single shared API identity.",
                 "Live monitoring source -> event rules/webhooks -> TT; external ITSM; per-operator identity."]
    elif s[0] == "Operations":
        s[3] = (f"Not 2: no executable operational workflow, 0 tickets, no health state "
                f"(journal entries {G_['journal_entries']} record governance changes, not operational events).")
    elif s[0] == "Monitoring/Observability" and wf_ok:
        s[1:] = [1, "Basic: health_state per operational asset and a reproducible SIMULATED_MONITORING event model mapped to SoT objects "
                    "(device, component, correlation key) and consumed by the 18E workflows.",
                 "Not 2: no live monitoring system, telemetry or alert source; health reflects synthetic fixtures only.",
                 "Integrate a real monitoring source and map its alerts to the event model."]
for s in SCORE:
    if s[0] == "DCIM" and s[1] == 3 and console_ok and power_ok:
        s[2] = s[2] + (" Stage 18C: BRK-B01 OOB/console servers, PDUs, power panels/feeds" +
                       (", cooling sources/feeds" if cooling_ok else "") + " placed, owned and traced.")
        s[3] = ("Not 4: asset identity synthetic only (SIM-AT-* on the 22 operational-scope assets, no real serials), brownfield "
                "criticality pending, brownfield physical components and identity missing." if ident_ok else
                "Not 4: no serial/asset identity, brownfield criticality pending, brownfield physical components missing.")
        s[4] = "Real asset identity + brownfield physical model under automation."
    if s[0] == "Operations" and console_ok and power_ok and s[1] < 3:
        s[3] = s[3] + (" Stage 18C adds the physical prerequisites for break-fix (traced OOB/console/power paths), "
                       "but no operational workflow uses them yet.")
# Stage 18G (evidence-gated, level unchanged): a validated NetBox -> Terraform intent contract is not a cloud deployment.
G_EVID = PROJECT / "07-testing/processed/stage18g-terraform-foundation-validation.json"
v18g = json.loads(G_EVID.read_text(encoding="utf-8")) if G_EVID.exists() else {}
facts["stage18g"] = {"validation": {"result": v18g.get("result"), "timestamp_utc": v18g.get("timestamp_utc")},
                     "checks_passed": v18g.get("checks_passed")}
for s in SCORE:
    if s[0] == "Cloud Integration" and v18g.get("result") == "PASS":
        s[2] = ("Basic: Stage 18G validated NetBox -> Terraform intent contract (read-only export, overlap-free AWS child "
                "10.100.0.0/20 of the reserved 10.100.0.0/16, Terraform fmt/validate/test with a mocked provider); "
                "aws_sync_state/terraform_managed fields defined.")
        s[3] = "Not 2: no AWS object exists (no validated plan against AWS, no apply), sync state unpopulated."
        s[4] = "Stage 18H AWS VPC IPAM from the validated intent, then 18I reconciliation."
# Stage 18H-A (evidence-gated, level unchanged): a NetBox reservation and a validated REAL plan are still not an AWS object.
H_EVID = PROJECT / "07-testing/processed/stage18h-a-preflight-plan-validation.json"
v18h = json.loads(H_EVID.read_text(encoding="utf-8")) if H_EVID.exists() else {}
facts["stage18h_a"] = {"validation": {"result": v18h.get("result"), "timestamp_utc": v18h.get("timestamp_utc")},
                       "checks_passed": v18h.get("checks_passed"),
                       "plan_summary": ((v18h.get("details") or {}).get("plan") or {}).get("summary"),
                       "aws_writes": v18h.get("aws_writes")}
for s in SCORE:
    if s[0] == "Cloud Integration" and v18h.get("result") == "PASS":
        s[2] = ("Basic: NetBox -> Terraform intent contract (18G); 18H-A reserved the AWS child 10.100.0.0/20 in NetBox first "
                "(aws_sync_state=pending), read-only AWS preflight (no overlap) and a real saved Terraform plan validated against policy "
                "(ADD-only IPAM / pools / pool CIDRs, 0 destroy / modify, 0 VPCs); AWS writes 0.")
        s[3] = ("Not 2: no AWS object exists (plan validated, not applied); NetBox <-> AWS synchronisation and reconciliation "
                "not exercised.")
        s[4] = "Stage 18H-B apply after review, then 18I read-only reconciliation."
# Stage 18H-B (evidence-gated): a real AWS object now exists. Level 2 ("structured") is reached only when the deployment
# validation proves all of: AWS VPC IPAM objects created from the NetBox-reserved child, live read-back, bounded NetBox <-> AWS
# MATCH, Terraform post-apply plan with no changes, and NetBox lifecycle state populated (aws_sync_state=synced). These are
# exactly the conditions the 18G / 18H-A "Not 2" text named (no AWS object, no apply, sync state unpopulated).
HB_EVID = PROJECT / "07-testing/processed/stage18h-b-deployment-validation.json"
v18hb = json.loads(HB_EVID.read_text(encoding="utf-8")) if HB_EVID.exists() else {}
hb_ck = v18hb.get("checks") or {}
hb_ok = v18hb.get("result") == "PASS" and all(hb_ck.get(k) for k in (
    "apply_exact_saved_plan_5_added", "aws_readback_fresh_pass", "netbox_aws_bounded_match", "post_apply_plan_no_changes",
    "netbox_lifecycle_provisioned", "live_ipam_advanced_eu_west_1", "live_top_pool_is_child_regional_eu_west_1"))
facts["stage18h_b"] = {"validation": {"result": v18hb.get("result"), "timestamp_utc": v18hb.get("timestamp_utc")},
                       "checks_passed": v18hb.get("checks_passed"), "level_2_conditions_met": hb_ok}
for s in SCORE:
    if s[0] == "Cloud Integration" and hb_ok:
        s[1:] = [2, ("Structured: AWS VPC IPAM (Advanced tier, eu-west-1, private scope, top-level pool = NetBox-reserved child "
                     "10.100.0.0/20, regional pool eu-west-1; 0 VPCs) created by Terraform from the validated NetBox intent "
                     "(18H-B), read back live from AWS, bounded NetBox <-> AWS MATCH, post-apply plan with no changes, NetBox "
                     "lifecycle state populated (aws_sync_state=synced, terraform_managed)."),
                 ("Not 3: no continuous NetBox <-> AWS reconciliation or drift detection (18I), lifecycle state set by a gated "
                  "on-demand script, single region / single pool hierarchy, no VPC allocations consumed from the pool."),
                 "Stage 18I read-only NetBox <-> AWS reconciliation with drift classification."]
if hb_ok:
    row = next(g for g in gaps if g["component"] == "Cloud sync fields")
    row["status"] = "PARTIAL"
    row["current"] = (f"aws_sync_state {I_['prefix_custom_field_fill'].get('aws_sync_state')} (AWS child 10.100.0.0/20 = synced, "
                      f"terraform_managed true after verified 18H-B provisioning); terraform_managed on devices "
                      f"{D['custom_field_fill_rate'].get('terraform_managed')}")
    row["evidence"] = "07-testing/processed/stage18h-b-deployment-validation.json"
    row["action"] = "Stage 18I reconciliation keeps aws_sync_state truthful (drift / error) instead of a one-off update"
# Stage 18I (evidence-gated). Honest rubric check, no rule change: the 18H-B "Not 3" text for Cloud Integration names
# four gaps - (1) no continuous NetBox <-> AWS reconciliation or drift detection, (2) lifecycle state set by a gated
# on-demand script, (3) single region / single pool hierarchy, (4) no VPC allocations consumed from the pool. Stage 18I
# closes only the drift-detection part of (1): reconciliation is on demand, not continuous, and (2)-(4) are unchanged.
# The level therefore STAYS at 2; only the evidence and the why / why-not text are updated.
HI_EVID = PROJECT / "07-testing/processed/stage18i-hybrid-reconciliation-validation.json"
v18i = json.loads(HI_EVID.read_text(encoding="utf-8")) if HI_EVID.exists() else {}
hi_ck = v18i.get("checks") or {}
hi_req = ("live_reconciliation_fresh_match", "live_read_only_proof", "fixture_R01_MATCH", "fixture_R02_MISSING_IN_AWS",
          "fixture_R03_MISSING_IN_NETBOX", "fixture_R04_OVERLAP", "fixture_R05_METADATA_DRIFT",
          "fixture_R06_UNAUTHORIZED_ALLOCATION", "boundary_tests_all_pass", "post_reconciliation_plan_no_changes",
          "state_backup_outside_repo_hash_match_untracked", "no_auto_remediation")
hi_ok = hb_ok and v18i.get("result") == "PASS" and all(hi_ck.get(k) for k in hi_req)
facts["stage18i"] = {"validation": {"result": v18i.get("result"), "timestamp_utc": v18i.get("timestamp_utc")},
                     "checks_passed": v18i.get("checks_passed"), "reconciliation_evidence_pass": hi_ok,
                     "level_3_conditions_met": False,
                     "level_3_open_gaps": ["continuous / scheduled / event-driven reconciliation",
                                           "lifecycle state maintained by gated on-demand scripts",
                                           "single region / single pool hierarchy",
                                           "no live VPC allocation consumed from the pool"],
                     "implemented": "on-demand, deterministic, read-only three-way reconciliation and drift detection",
                     "not_implemented": "continuous / scheduled / event-driven reconciliation; automatic remediation"}
for s_ in SCORE:
    if s_[0] == "Cloud Integration" and hi_ok:
        s_[1:] = [2, ("Structured: AWS VPC IPAM (Advanced tier, eu-west-1, private scope, top-level pool = NetBox-reserved "
                      "child 10.100.0.0/20, regional pool eu-west-1; 0 VPCs) created by Terraform from the validated NetBox "
                      "intent (18H-B), plus an on-demand READ-ONLY three-way reconciliation NetBox intent <-> Terraform "
                      "state <-> AWS observed (18I): live MATCH with 0 AWS / 0 NetBox writes, six-class drift detection "
                      "(MATCH, MISSING_IN_AWS, MISSING_IN_NETBOX, OVERLAP, METADATA_DRIFT, UNAUTHORIZED_ALLOCATION) proven "
                      "on offline fixtures and boundary tests, post-reconciliation plan no changes."),
                  ("Not 3: reconciliation runs on demand, not continuously (no scheduled or event-driven run); lifecycle "
                   "state (aws_sync_state) is set by gated on-demand scripts, not maintained by the reconciliation; single "
                   "region / single pool hierarchy; no live VPC allocation consumed from the pool (allocation governance "
                   "proven on fixtures only); detect-only, remediation manual."),
                  "Scheduled reconciliation that keeps aws_sync_state truthful (drift / error), live allocation governance "
                  "for at least one consumer, CI checks."]
if hi_ok:
    row = next(g for g in gaps if g["component"] == "Cloud sync fields")
    row["evidence"] = "07-testing/processed/stage18i-hybrid-reconciliation-validation.json"
    row["action"] = ("Schedule the 18I reconciliation and let it set aws_sync_state=drift/error; today the lifecycle is "
                     "verified on demand, not maintained automatically")
SCORE.append(["Physical Media", 2 if (media_ok and patch_ok and fchk("F5_live_validation_pass")) else 1,
              ("Structured: media classes mapped to native interface/cable/connector types and audited coherent across BRK-B01 and 18F "
               "(no RJ45 on production links, no speed/media mismatch); generic-class optics recorded per DCI interface; one structured "
               "patching canary traced natively.") if (media_ok and patch_ok) else
              "Basic: native interface and cable types set on cabled links (18C).",
              "Not 3: optics and lengths only on the 12 simulated DCI interfaces; fabric optics, interface speed and structured patching of "
              "production links not recorded; no media lifecycle workflow.",
              "Optic/length records for production links (from real data), structured patching beyond the canary, media checks in CI."])
SCORE.append(["Optical/DCI", 2 if (dci_ok and dwdm_ok and optval_ok and opticwf_ok) else 0,
              ("Structured: two independently traceable SIMULATED DCI paths with native provider/circuit/termination/cross-connect objects, "
               "a conceptual DWDM channel model traced through rear-port positions and the circuit, labelled fixture optical validation with "
               "expected-neighbour derivation, and a gated optic failure workflow returning the path to READY.") if dci_ok else
              "Absent: no circuits or DCI paths.",
              "Not 3: conceptual and fixture-driven (fictitious carrier, synthetic channels, no live DOM/LLDP, no DCI addressing/routing intent, "
              "diversity assumed).",
              "Real circuit records, telemetry ingestion and DCI routing intent, if ever in scope."])
SCORE = [tuple(s) for s in SCORE]

BFC = {
    "status": "PARTIAL",
    "historical_status": "UNDEFINED (Stage 18A audit; historical evidence unchanged)",
    "private_research_interpretation": "BFC is associated with a brick-based data-centre core/fabric architecture.",
    "public_project_abstraction": "brick-based Clos core/fabric architecture inspired by hyperscale data-centre design",
    "implemented_as": ("generic brick-based Clos fabric abstraction: brick BRK-B01 (spine/ToR, /32 loopbacks, /31 links, "
                       "private ASNs, underlay VRF, traced cabling)"),
    "why_partial": ["meaning defined at an abstract level only", "single brick; no inter-brick core tier modelled",
                    "proprietary implementation details intentionally excluded",
                    "not intended to reproduce any provider's internal architecture"],
    "not_claimed": "BFC is not presented as a public AWS product or public AWS standard.",
    "occurrences_working_tree": repo["BFC"], "occurrences_git_history": bfc_git,
    "origin_of_term": "Introduced in the project owner's Stage 18A operations checklist.",
    "decision": ("Public text uses the generic abstraction; the literal acronym is kept only for traceability. "
                 "Maturity scores are not changed by this classification."),
}
STAGE_PLAN = [
    ("18B", "IPAM / ownership governance", "Ownership/contacts, prefix roles, IP/VLAN roles, lifecycle, allocation status, "
     "reservation model, service ownership, change references, journaling, governance (required fields, per-operator identity), "
     "scoped config context, ASN relational binding"),
    ("18C", "Physical model", "Console servers, console server ports, console cables, power panels, power feeds A/B, PDUs, "
     "PSU cabling, cooling zones, remaining physical connectivity; optional operational WLAN (P2)"),
    ("18D", "Operational detection & ticketing", "Operational health state, monitoring signal, asset correlation, "
     "J5-style priority TT, break-fix ticket, asset identity (serial/asset tag), event rules"),
    ("18E", "Remediation & return to service", "DIMM/media/network failure scenarios, replacement authorisation, "
     "Morpheus-style readiness gate, validation, return to service, ticket closure"),
    ("Cloud-1", "Terraform", "Validated Terraform project from the NetBox intent contract (18G / 18H-A plan) - done"),
    ("Cloud-2", "AWS VPC IPAM", "Top-level pool = NetBox-reserved child 10.100.0.0/20 of the 10.100.0.0/16 hybrid reservation "
                                "(18H-B apply) - done"),
    ("Cloud-3", "Hybrid reconciliation", "Three-way NetBox <-> Terraform <-> AWS VPC IPAM read-only reconciliation and drift "
                                         "classification (18I, script 78)"),
    ("Cloud-4", "AWS hybrid connectivity", "VPC / Transit Gateway with Site-to-Site VPN and Direct Connect to the private DC"),
]
OPS_FLOW = ["Event / failure", "Asset correlation", "NetBox Source of Truth",
            "Device / rack / IP / owner / criticality", "J5-style priority TT", "Break-fix workflow",
            "Replacement / remediation", "Validation", "Return to service", "Ticket closed"]

# Current checkpoint = newest stage whose processed final validation is PASS (evidence-driven, never typed by hand).
CHECKPOINT_EVIDENCE = [("18I", "stage18i-hybrid-reconciliation-validation.json"), ("18H-B", "stage18h-b-deployment-validation.json"),
                       ("18H-A", "stage18h-a-preflight-plan-validation.json"),
                       ("18G", "stage18g-terraform-foundation-validation.json"),
                       ("18F", "stage18f-physical-media-dci-validation.json"), ("18E", "stage18e-failure-validation.json"),
                       ("18D", "stage18d-operational-validation.json")]


def current_checkpoint():
    for stage_, fname in CHECKPOINT_EVIDENCE:
        f = PROJECT / "07-testing/processed" / fname
        if f.exists() and json.loads(f.read_text(encoding="utf-8")).get("result") == "PASS":
            return stage_, f"07-testing/processed/{fname}"
    return "18A", None


CURRENT_CHECKPOINT, CURRENT_CHECKPOINT_EVIDENCE = current_checkpoint()
finished = datetime.now(timezone.utc).isoformat()
result = {
    # `stage` kept for backward compatibility; it now names the CURRENT checkpoint, not the audit's origin.
    "stage": CURRENT_CHECKPOINT, "current_checkpoint": CURRENT_CHECKPOINT,
    "current_checkpoint_evidence": CURRENT_CHECKPOINT_EVIDENCE, "audit_origin_stage": "18A",
    "historical_18a_baseline": "07-testing/processed/professional-ipam-audit-18a-baseline.json",
    "title": "Professional Source-of-Truth audit (read-only)", "started_utc": started, "finished_utc": finished,
    "netbox_version": status.get("netbox-version"), "plugins": status.get("plugins"),
    "read_only_proof": {"method_guard": "GET/HEAD/OPTIONS only", "api_get_calls": GETS["calls"],
                        "object_changes_before": changes_before, "object_changes_after": changes_after,
                        "unchanged": changes_before == changes_after,
                        "render_config_reexecuted": False, "orm_access": "nbshell Prefix.get_utilization() (read)"},
    "endpoint_counts": counts, "facts": facts,
    "sot_questions": [{"question": q, "answerable": a, "evidence": e} for q, a, e in Q],
    "gap_analysis": gaps,
    "status_summary": dict(C(g["status"] for g in gaps)),
    "maturity_scorecard": [{"domain": d, "level": l, "why": w, "why_not_higher": n, "next_level_requires": x} for d, l, w, n, x in SCORE],
    "bfc": BFC,
    "wireless_classification": "FUTURE / P2 (optional 18C demonstrator): operational wireless domain, never in the Spine/ToR fabric",
    "stage_plan": STAGE_PLAN, "operational_flow": OPS_FLOW,
}
common.write_json(OUT_JSON, result)

# ======================================================================= MARKDOWN
def esc(s):
    return str(s).replace("|", "\\|").replace("\n", " ")


order = {"P0": 0, "P1": 1, "P1 (blocked)": 1, "P2": 2, "P3": 3}
L = [
    "# Professional IPAM / DCIM Source-of-Truth Gap Analysis", "",
    f"Audit originated at Stage 18A; current checkpoint: **{CURRENT_CHECKPOINT}** "
    f"(latest PASS final validation: `{CURRENT_CHECKPOINT_EVIDENCE}`). The Stage 18A result itself is preserved unchanged "
    "in `07-testing/processed/professional-ipam-audit-18a-baseline.json`.", "",
    "AWS-inspired private data centre operations and network deployment prototype.",
    f"Audit of the **live** NetBox {status.get('netbox-version')} API, read-only "
    f"({GETS['calls']} GET calls; change log {changes_before} → {changes_after}, unchanged = {changes_before == changes_after}).",
    f"Report source: `05-automation/52-professional-sot-audit.py` (run {finished}). Machine-readable twin: "
    "`07-testing/processed/professional-ipam-audit.json`.", "",
    "Status: IMPLEMENTED · PARTIAL · MISSING · NOT REQUIRED · FUTURE · UNDEFINED. "
    "Priority: P0 authoritative IPAM integrity · P1 operational DCO/GND · P2 professional enhancement · P3 cloud/future.", "",
    "IMPLEMENTED for an operational workflow requires executable logic and/or evidence of a state transition; "
    "a custom field alone is never counted as implementation.", "",
    "## 1. Live object counts", "",
    "| Area | Objects (count) |", "|---|---|",
]
groups = collections.defaultdict(list)
for ep, n in counts.items():
    groups[ep.split("/")[0]].append(f"{ep.split('/')[1]} {n}")
for g, items in groups.items():
    L.append(f"| {g} | {esc(', '.join(items))} |")
L += ["", "## 2. Can the Source of Truth answer it?", "", "| # | Question | Answerable | Evidence |", "|---|---|---|---|"]
for n, (q, a, e) in enumerate(Q, 1):
    L.append(f"| {n} | {q} | {a} | {esc(e)} |")
L += ["", "## 3. Gap analysis", "",
      "| Component | Expected professional capability | Current NetBox state | Status | Evidence | Risk | Recommended action | Priority | Stage |",
      "|---|---|---|---|---|---|---|---|---|"]
for g in sorted(gaps, key=lambda x: (order[x["priority"]], x["area"])):
    L.append(f"| **{esc(g['component'])}** ({g['area']}) | {esc(g['expected'])} | {esc(g['current'])} | {g['status']} | "
             f"{esc(g['evidence'])} | {esc(g['risk'])} | {esc(g['action'])} | {g['priority']} | {g['stage']} |")
L += ["", f"Status totals: {dict(C(g['status'] for g in gaps))}", "",
      "## 4. Maturity scorecard (0 absent · 1 basic inventory · 2 structured · 3 controlled · 4 automated · 5 operationally mature)", "",
      "| Domain | Level | Why | Why not higher | Required for next level |", "|---|---|---|---|---|"]
for d, l, w, n, x in SCORE:
    L.append(f"| {d} | **{l}** | {esc(w)} | {esc(n)} | {esc(x)} |")
L += ["", "## 5. BFC", "",
      f"**Status: {BFC['status']}** (historical: {BFC['historical_status']})", "",
      f"- Private research interpretation: {BFC['private_research_interpretation']}",
      f"- Public project abstraction: {BFC['public_project_abstraction']}.",
      f"- Implemented as: {BFC['implemented_as']}.",
      f"- Why PARTIAL: {'; '.join(BFC['why_partial'])}.",
      f"- Not claimed: {BFC['not_claimed']}",
      f"- Origin: {BFC['origin_of_term']} Literal `BFC` occurrences — working tree (incl. `_local/`, UTF-16 logs): "
      f"{len(repo['BFC'])}; git history commits: {len(bfc_git)}.",
      f"- Decision: **{BFC['decision']}**", "",
      "## 6. Wireless", "",
      f"Live: {W_}. Classification: **FUTURE, P2** (optional demonstrator in 18C). Wireless is never part of the "
      "production Spine/ToR fabric. If demonstrated, it is a separate operational domain:", "",
      "```text",
      "Dublin Private Data Centre",
      "  |-- Wired Production Network",
      "  |     `-- Spine / ToR (BRK-B01)",
      "  `-- Operational Wireless",
      "        |-- WLAN Group",
      "        |-- Operations SSID",
      "        |-- VLAN (management domain)",
      "        |-- Prefix",
      "        |-- AP device",
      "        |-- Site / Location",
      "        `-- Owner (DCO)",
      "```", "",
      "Nothing was created in 18A.", "",
      "## 7. Ordered gap backlog", ""]
for pr in ("P0", "P1", "P2", "P3"):
    L.append(f"### {pr}")
    for g in [g for g in gaps if g["priority"].startswith(pr) and g["status"] not in ("IMPLEMENTED", "NOT REQUIRED")]:
        L.append(f"- [{g['status']}] **{g['component']}** ({g['stage']}) — {g['action']}")
    L.append("")
L += ["## 8. Implementation sequence", "",
      "Every stage follows DISCOVER → PLAN → PRECHECK → DRY-RUN → CANARY → APPLY → VALIDATE → IDEMPOTENCY → EVIDENCE → GIT CHECKPOINT. "
      "The frozen T01–T10 controlled range 10.20.30.100–219 and its canonical hash must remain unchanged.", "",
      "| Stage | Theme | Scope |", "|---|---|---|"]
for st, theme, scope in STAGE_PLAN:
    L.append(f"| {st} | {theme} | {esc(scope)} |")
L += ["", "Gaps assigned per stage: " + ", ".join(f"{k} {v}" for k, v in sorted(C(g['stage'] for g in gaps if g['stage'] != 'done').items())), "",
      "### Stage 18B — first implementation (no further analysis)", "",
      "1. Ownership: tenants + contact roles/contacts (Network, DCO, DCEO, Platform) assigned to site, BRK-B01 racks, devices and prefixes.",
      "2. Prefix roles for all 51 prefixes; VLAN roles for the 10 VLANs; IP roles for gateway/infrastructure addresses.",
      "3. Allocation status: container status for `10.60.0.0/16`, `10.70.0.0/16`, `10.60.1.64/27`, `10.70.1.64/27`; pool semantics for `10.60.254.0/23`.",
      "4. Reservation model: RFC 1918 RIR + `10.0.0.0/8` aggregate; global reserved placeholders for the underlay /16s; "
      "reserved IP ranges (.1–.9) on each global /24 (the hybrid reservation 10.100.0.0/16 is kept for AWS VPC IPAM).",
      "5. Lifecycle + service ownership: lifecycle/owner/criticality on the 7 brownfield devices and DUB-B01 racks (no overwrite of existing values); "
      "environment/service fields on prefixes; `brick_id`/`fabric_domain`/`automation_owner` on the 33 underlay prefixes.",
      "6. Change references + journaling: change_ticket on prefix/IP objects; journal entry written by each 18B apply.",
      "7. Governance: scope the BRK-B01 config context; relational ASN binding; required custom fields after backfill.",
      "8. Validation: re-run this audit — 18B rows move to IMPLEMENTED; T01–T10 canonical hash unchanged.", "",
      "### Operational flow targeted by 18D/18E", "",
      "```text", "\n    ↓\n".join(OPS_FLOW), "```", "",
      "### Cloud sequence (after 18E)", "",
      "```text",
      "Private DC / NetBox (private addressing, routing intent, owners/prefixes, 10.100.0.0/16 hybrid reservation,",
      "                     AWS child 10.100.0.0/20 reserved first)",
      "    ↓", "Terraform", "    ↓", "AWS VPC IPAM", "    ↓", "Hybrid reconciliation (NetBox <-> Terraform <-> AWS, read-only)", "    ↓",
      "AWS VPC / Transit Gateway  --  Site-to-Site VPN + Direct Connect  --  Private DC",
      "```"]
OUT_MD.write_text("\n".join(L) + "\n", encoding="utf-8")

print(f"NetBox {status.get('netbox-version')} | GET calls {GETS['calls']} | change log {changes_before} -> {changes_after} "
      f"| unchanged={changes_before == changes_after}")
print("Status summary:", dict(C(g['status'] for g in gaps)))
print("Scores:", {d: l for d, l, *_ in SCORE})
print("Utilisation captured:", util.get("captured"))
print("Wrote", OUT_JSON.relative_to(PROJECT).as_posix())
print("Wrote", OUT_MD.relative_to(PROJECT).as_posix())
if changes_before != changes_after:
    sys.exit("READ-ONLY VIOLATION: change log count changed")
