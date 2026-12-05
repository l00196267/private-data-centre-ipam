"""
Stage 18D/18E shared operational logic (read-only functions; no writes happen here).

  readiness(L, d, allow_ticket=None, baseline=None)  generic Morpheus-style readiness gate (project-defined concept,
                                                      not a model of any proprietary system) -> {"ready": bool, "checks": {...}, "reasons": [...]}
  correlate(L, d, component=None)                     NetBox SoT lookup for an asset (+ optional interface): rack, owner, service,
                                                      management IP, console path, power path, fabric peer, ticket state
  priority(spec, severity, criticality)               J5-style priority from the project-defined matrix

Applicability (explicit, never silently skipped):
  management path   N/A for the OOB switches themselves (OOB upstream FUTURE, as 18C-4)
  console path      only when custom field console_required is true
  power A/B         only when power_redundancy_class == dual_a_b
  network metadata  only for spine/ToR (bgp_asn, Loopback0)
  protected routing/fabric/physical invariants: every device (component hashes equal to the immutable 18D-r2 baseline)
"""

import ipaddress
import json

import stage18c_engine as E

NA = "N/A"
OOB_SWITCH_ROLE = "management-switch"
MGMT_IFACES = ("mgmt0", "bmc0")
PHYS_PROCESSED = E.PROJECT / "07-testing/processed/stage18c-physical-connectivity.json"


def trace_far(kind, obj):
    if not obj or not obj.get("cable"):
        return None
    tr = E.trace(kind, obj["id"])
    if not tr:
        return None
    far = E._end(tr[-1][2])
    return ((far.get("device") or {}).get("name"), far.get("name"))


def mgmt_iface(L, d):
    ifs = E.comp(L, "interfaces", d["name"])
    return next((ifs[n] for n in MGMT_IFACES if n in ifs), None)


def loopback(L, d):
    for ip in L["ips"]:
        ao = ip.get("assigned_object") or {}
        if ao.get("name") == "Loopback0" and (ao.get("device") or {}).get("name") == d["name"]:
            return ip["address"]
    return None


def physical_rows():
    if not PHYS_PROCESSED.exists():
        return {}, None
    j = json.loads(PHYS_PROCESSED.read_text(encoding="utf-8"))
    return {r["DEVICE"]: r for r in j.get("rows", [])}, j


def cooling_feeds(L, d):
    rid = E.oid(d.get("rack"))
    return sorted(f["name"] for f in L["cooling_feeds"] if E.oid(f.get("rack")) == rid)


def readiness(L, d, allow_ticket=None, baseline=None, phys=None):
    """allow_ticket: the TT currently being validated (its own VALIDATING state does not block its return to service)."""
    name, role = d["name"], d["role"]["slug"]
    c, reasons = {}, []
    phys = phys if phys is not None else physical_rows()
    rows, pj = phys
    # 1 asset identity
    src = E.cfv(d, "asset_identity_source")
    c["asset_identity_known"] = bool(d.get("asset_tag")) and bool(src) and (src != "simulated" or not d.get("serial"))
    # 2 ownership
    c["ownership_known"] = bool(d.get("owner")) and bool(E.cfv(d, "operational_owner"))
    # 3 lifecycle
    c["lifecycle_valid"] = E.cfv(d, "lifecycle_state") == "active" and d["status"]["value"] == "active"
    # 4 health
    c["health_healthy"] = E.cfv(d, "health_state") == "healthy"
    # 5 open critical TT
    tts, ttp, tid = E.cfv(d, "tt_state"), E.cfv(d, "tt_priority"), E.cfv(d, "incident_ticket")
    open_tt = tts not in (None, "closed", "resolved")
    own_validation = open_tt and allow_ticket and tid == allow_ticket and tts == "validating"
    c["no_open_critical_tt"] = (not open_tt) or bool(own_validation) or ttp not in ("p1", "p2")
    # 6 management
    mg = mgmt_iface(L, d)
    oob = [ip for ip in L["ips_by_iface"].get((mg or {}).get("id"), []) if E.in_oob(ip)]
    mgmt_ip_ok = bool(oob) and E.oid(d.get("primary_ip4")) == oob[0]["id"]
    if role == OOB_SWITCH_ROLE:
        c["management_modelled"] = mgmt_ip_ok
        c["management_path"] = NA
    else:
        far = trace_far("interfaces", mg)
        c["management_modelled"] = mgmt_ip_ok
        c["management_path"] = bool(far) and any(x["name"] == far[0] and x["role"]["slug"] == OOB_SWITCH_ROLE for x in L["devices"])
    # 7 console
    if E.cfv(d, "console_required"):
        cps = list(E.comp(L, "console_ports", name).values())
        far = trace_far("console-ports", cps[0]) if len(cps) == 1 else None
        c["console_path"] = bool(far) and any(x["name"] == far[0] and x["role"]["slug"] == "console-server" for x in L["devices"])
    else:
        c["console_path"] = NA
    # 8 power A/B
    if E.cfv(d, "power_redundancy_class") == "dual_a_b":
        p1 = E.power_path(L, E.comp(L, "power_ports", name).get("PSU1") or {})
        p2 = E.power_path(L, E.comp(L, "power_ports", name).get("PSU2") or {})
        c["power_a_b"] = bool(p1 and p2) and p1.get("feed_failure_domain") == "a" and p2.get("feed_failure_domain") == "b"
    else:
        c["power_a_b"] = NA
    # 9 physical validation
    feeds = cooling_feeds(L, d)
    if name in rows:
        c["physical_validation"] = rows[name].get("RESULT") == "PASS" and (pj or {}).get("result") == "PASS"
    else:   # assets outside the 18C-4 scope (simulated test assets): live rack/U + cooling association
        c["physical_validation"] = bool(d.get("rack") and d.get("position")) and len(feeds) == 2
    # 10 intended network metadata (per device)
    if role in E.NETWORK_ROLES:
        c["network_metadata_intact"] = bool(d["custom_fields"].get("bgp_asn")) and bool(loopback(L, d))
    else:
        c["network_metadata_intact"] = NA
    # 11 protected routing/fabric invariants (global, vs the immutable 18D-r2 baseline; applies to every device)
    c["protected_routing_fabric_intact"] = protected_ok(L, baseline) if baseline else False
    for k, v in c.items():
        if v is False:
            reasons.append(k)
    return {"device": name, "ready": not reasons, "checks": c, "reasons": reasons,
            "applicability": {k: ("applicable" if v != NA else "not applicable") for k, v in c.items()}}


PROTECTED_KEYS = ("fabric_cables", "asns", "underlay_and_loopback_ips", "config_contexts", "prefixes_semantic",
                  "brk_non_mgmt_interfaces", "oob_console_cables", "power_topology", "cooling_topology", "cisco_dell_device_types",
                  "cisco_dell_templates")
_PROT_CACHE = {}


def protected_ok(L, baseline):
    key = id(L)
    if key not in _PROT_CACHE:
        cur = E.snapshots(L)["protected_component_sha256"]
        _PROT_CACHE.clear()
        _PROT_CACHE[key] = all(cur[k] == baseline[k] for k in PROTECTED_KEYS)
    return _PROT_CACHE[key]


def priority(spec, severity, criticality):
    return spec["priority_matrix"][severity][criticality or "medium"]


def ip_of_iface(L, iface_id):
    return [ip["address"] for ip in L["ips_by_iface"].get(iface_id, [])]


def correlate(L, d, component=None):
    """Answer the operational questions for one asset from live NetBox objects."""
    name = d["name"]
    rack = L["rack"].get((d.get("rack") or {}).get("name"))
    mg = mgmt_iface(L, d)
    cps = list(E.comp(L, "console_ports", name).values())
    con = trace_far("console-ports", cps[0]) if len(cps) == 1 and cps[0].get("cable") else None
    pw = {}
    for psu in ("PSU1", "PSU2"):
        p = E.power_path(L, E.comp(L, "power_ports", name).get(psu) or {})
        pw[psu] = p and {"outlet": p.get("outlet"), "pdu": p.get("pdu"), "feed": p.get("feed"), "panel": p.get("panel"),
                         "failure_domain": p.get("feed_failure_domain")}
    asn = d["custom_fields"].get("bgp_asn")
    r = {
        "device": name, "role": d["role"]["name"], "device_type": d["device_type"].get("model"),
        "asset_tag": d.get("asset_tag"), "serial": d.get("serial") or None, "asset_identity_source": E.cfv(d, "asset_identity_source"),
        "site": (d.get("site") or {}).get("name"), "rack": rack and rack["name"], "position_u": d.get("position"),
        "owner": (d.get("owner") or {}).get("name"), "operational_owner": E.cfv(d, "operational_owner"),
        "criticality": E.cfv(d, "criticality"), "service_tier": E.cfv(d, "service_tier"), "brick": E.cfv(d, "brick_id"),
        "fabric_domain": E.cfv(d, "fabric_domain"), "failure_domain": E.cfv(d, "failure_domain"),
        "bgp_asn": asn and asn.get("asn"), "loopback": loopback(L, d),
        "management_interface": mg and mg["name"],
        "management_ip": (d.get("primary_ip4") or {}).get("address"),
        "management_switch": trace_far("interfaces", mg) if mg else None,
        "console": {"port": cps[0]["name"], "console_server": con} if con else ("N/A (console_required is not true)" if not E.cfv(d, "console_required") else None),
        "power": pw, "power_redundancy_class": E.cfv(d, "power_redundancy_class"),
        "cooling_feeds": cooling_feeds(L, d), "cooling_method": E.val(d.get("cooling_method")),
        "lifecycle_state": E.cfv(d, "lifecycle_state"), "commissioning_state": E.cfv(d, "commissioning_state"),
        "health_state": E.cfv(d, "health_state"), "readiness_state": E.cfv(d, "readiness_state"),
        "ticket": {"id": E.cfv(d, "incident_ticket"), "state": E.cfv(d, "tt_state"), "priority": E.cfv(d, "tt_priority")},
        "replacement": {"state": E.cfv(d, "replacement_state"), "authorized": E.cfv(d, "replacement_authorized"),
                        "ticket": E.cfv(d, "replacement_ticket")},
        "last_health_event": E.cfv(d, "last_health_event"),
    }
    if component and component.get("kind") == "interface":
        i = E.comp(L, "interfaces", name).get(component["name"]) or {}
        peers = E.link_peers(i) if i else []
        peer_dev = peers[0][0] if peers else None
        pd = L["dev"].get(peer_dev) if peer_dev else None
        r["component"] = {
            "kind": "interface", "name": component["name"], "exists": bool(i), "cable": (i.get("cable") or {}).get("label"),
            "peer": peers[0] if peers else None, "local_ips": ip_of_iface(L, i.get("id")),
            "peer_ips": ip_of_iface(L, (E.comp(L, "interfaces", peer_dev).get(peers[0][1]) or {}).get("id")) if peers else [],
            "peer_asn": pd and (pd["custom_fields"].get("bgp_asn") or {}).get("asn"),
            "peer_fabric_domain": pd and E.cfv(pd, "fabric_domain"),
        }
        try:
            net = ipaddress.ip_interface(r["component"]["local_ips"][0]).network
            r["component"]["link_prefix"] = str(net)
        except (IndexError, ValueError):
            r["component"]["link_prefix"] = None
    elif component and component.get("kind") == "power_port":
        other = "PSU2" if component["name"] == "PSU1" else "PSU1"
        r["component"] = {"kind": "power_port", "name": component["name"],
                          "exists": bool(E.comp(L, "power_ports", name).get(component["name"])),
                          "failed_path": pw.get(component["name"]), "surviving_path": pw.get(other)}
    elif component and component.get("kind") == "inventory_item":
        it = next((x for x in L["inventory_items"] if x["device"]["name"] == name and x["name"] == component["name"]), None)
        r["component"] = {"kind": "inventory_item", "name": component["name"], "exists": bool(it),
                          "status": it and E.val(it.get("status")), "role": it and (it.get("role") or {}).get("name"),
                          "asset_tag": it and it.get("asset_tag")}
    return r
