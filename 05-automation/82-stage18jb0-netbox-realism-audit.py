"""
Stage 18J-B0 - READ-ONLY NetBox realism, cooling-semantics and naming audit.

Every request passes the Stage 18I session guard (GET / HEAD / OPTIONS only; anything else raises BLOCKED_BY_POLICY
before it is sent). The audit creates, renames and deletes nothing: it records, per NetBox domain, the object count,
the purpose in this artifact, the naming quality and a decision (IN_SCOPE / INTENTIONALLY_EMPTY /
INTENTIONALLY_NOT_MODELLED / OPTIONAL_FUTURE_DETAIL / REVIEW_REQUIRED). Naming findings are recommendations only;
canonical experiment objects are never renamed by this stage.

Domain rules (owner decisions for Stage 18J-B0)
  Platforms        Cisco NX-OS is a platform (network OS). One platform is valid when every BRK fabric switch is a
                   simulated Cisco / NX-OS device; no manufacturer or platform is added for vendor diversity.
  Modules          valid at 0 when the switches are fixed form factor (no module bay templates); Stage 18F optics are
                   inventory items and are not duplicated as modules.
  Virtualisation   no VM-based artifact: clusters, cluster types, VMs and VDCs at 0 are intentionally empty.
  Wireless         outside the research question: 0 is INTENTIONALLY_NOT_MODELLED.
  Circuits         Provider / Provider Account / Provider Network belong to the carrier model and never represent an
                   AWS account; existing objects are only checked for consistency.
  Rack reservations, MAC addresses   not populated artificially.
  Cooling          NetBox 4.7 semantics: Cooling Source -> Cooling Feed -> device Cooling Intake -> Cooling Outflow.
                   Intakes / outflows are coolant-distribution components for liquid / hybrid cooling and are not used to
                   imitate air intake / exhaust; air-cooled devices carry cooling_method = air. If a liquid / hybrid
                   component exists with an incomplete topology: COOLING_MODEL_INCONSISTENT = true (the stage stops).
Usage: python 82-stage18jb0-netbox-realism-audit.py [--dry-run]
"""
import importlib.util
import json
import re
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import stage18i_reconcile as R  # noqa: E402

PROJECT = HERE.parent
RAW = PROJECT / "07-testing" / "raw" / "stage18j"
LOGS = PROJECT / "08-evidence" / "logs" / "stage18j"
I18_READONLY_PROOF = PROJECT / "07-testing" / "raw" / "stage18i" / "18i-readonly-proof-20261207T073451Z.json"
LOG = []


def load_module(name, file):
    spec = importlib.util.spec_from_file_location(name, HERE / file)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


RC = load_module("recon78", "78-stage18i-hybrid-reconcile.py")


def out(s=""):
    LOG.append(str(s))
    print(s)


# (group, domain, endpoint, purpose in this artifact, decision when the domain is empty)
DOMAINS = [
    ("IPAM", "Prefixes", "ipam/prefixes/", "private-DC address hierarchy, T01-T10 target prefix and the hybrid reservation", None),
    ("IPAM", "IP ranges", "ipam/ip-ranges/", "reserved / DHCP-style ranges inside governed prefixes", "INTENTIONALLY_EMPTY"),
    ("IPAM", "IP addresses", "ipam/ip-addresses/", "canonical T01-T10 address set, OOB management and fabric addressing", None),
    ("IPAM", "VLANs", "ipam/vlans/", "layer-2 segments of the simulated DC", "INTENTIONALLY_EMPTY"),
    ("IPAM", "VLAN groups", "ipam/vlan-groups/", "VLAN scoping", "INTENTIONALLY_EMPTY"),
    ("IPAM", "VRFs", "ipam/vrfs/", "routing / tenancy separation of address space", "INTENTIONALLY_EMPTY"),
    ("IPAM", "ASNs", "ipam/asns/", "BGP autonomous systems of the brick-based Clos fabric", "INTENTIONALLY_EMPTY"),
    ("IPAM", "Aggregates", "ipam/aggregates/", "top-level private RFC 1918 allocations", "INTENTIONALLY_EMPTY"),
    ("IPAM", "RIRs", "ipam/rirs/", "aggregate authority (RFC 1918)", "INTENTIONALLY_EMPTY"),
    ("IPAM", "Prefix / VLAN roles", "ipam/roles/", "functional role of prefixes (management, fabric, hybrid cloud ...)", "INTENTIONALLY_EMPTY"),
    ("DCIM", "Sites", "dcim/sites/", "the simulated private data centre site(s)", None),
    ("DCIM", "Locations", "dcim/locations/", "data halls inside the site", None),
    ("DCIM", "Rack groups", "dcim/rack-groups/", "rack rows / groupings", "INTENTIONALLY_EMPTY"),
    ("DCIM", "Racks", "dcim/racks/", "cabinets of the data halls (BRK-B01 fabric racks DUB-B01-R01..R09)", None),
    ("DCIM", "Rack types", "dcim/rack-types/", "shared cabinet model", "INTENTIONALLY_EMPTY"),
    ("DCIM", "Rack roles", "dcim/rack-roles/", "functional rack role", "INTENTIONALLY_EMPTY"),
    ("DCIM", "Rack reservations", "dcim/rack-reservations/", "planned future installations", "INTENTIONALLY_EMPTY"),
    ("DCIM", "Devices", "dcim/devices/", "fabric switches, OOB / console plane, PDUs, simulated DCI and optical transport", None),
    ("DCIM", "Device roles", "dcim/device-roles/", "spine / ToR / OOB / console / PDU / DCI roles", None),
    ("DCIM", "Device types", "dcim/device-types/", "hardware models of the modelled devices", None),
    ("DCIM", "Manufacturers", "dcim/manufacturers/", "hardware vendors of the modelled device types", None),
    ("DCIM", "Platforms", "dcim/platforms/", "network operating systems of the modelled devices", "INTENTIONALLY_EMPTY"),
    ("DCIM", "Interfaces", "dcim/interfaces/", "physical / management interfaces used by cabling and addressing", None),
    ("DCIM", "Front ports", "dcim/front-ports/", "patch-panel front ports (Stage 18F physical media)", "INTENTIONALLY_EMPTY"),
    ("DCIM", "Rear ports", "dcim/rear-ports/", "patch-panel rear / MPO trunk ports (Stage 18F)", "INTENTIONALLY_EMPTY"),
    ("DCIM", "Cables", "dcim/cables/", "physical connectivity (fabric, OOB, console, power, DCI)", None),
    ("DCIM", "Inventory items", "dcim/inventory-items/", "pluggable optics (Stage 18F)", "INTENTIONALLY_EMPTY"),
    ("DCIM", "Modules", "dcim/modules/", "field-replaceable modules installed in module bays", "INTENTIONALLY_EMPTY"),
    ("DCIM", "Module bays", "dcim/module-bays/", "chassis slots for modules", "INTENTIONALLY_EMPTY"),
    ("DCIM", "Module types", "dcim/module-types/", "module hardware models", "INTENTIONALLY_EMPTY"),
    ("DCIM", "MAC addresses", "dcim/mac-addresses/", "explicit layer-2 identity of interfaces", "OPTIONAL_FUTURE_DETAIL"),
    ("Power", "Power panels", "dcim/power-panels/", "A/B power distribution (Stage 18C-3)", None),
    ("Power", "Power feeds", "dcim/power-feeds/", "rack power feeds per domain (Stage 18C-3)", None),
    ("Power", "Power ports", "dcim/power-ports/", "device PSU inlets", None),
    ("Power", "Power outlets", "dcim/power-outlets/", "PDU outlets", None),
    ("Cooling", "Cooling sources", "dcim/cooling-sources/", "air-handling units of the data hall (Stage 18C-5)", None),
    ("Cooling", "Cooling feeds", "dcim/cooling-feeds/", "per-rack cooling paths from each source (Stage 18C-5)", None),
    ("Cooling", "Cooling intakes", "dcim/cooling-intakes/", "liquid / hybrid coolant inlets on devices", "INTENTIONALLY_EMPTY"),
    ("Cooling", "Cooling outflows", "dcim/cooling-outflows/", "liquid / hybrid coolant outlets on devices", "INTENTIONALLY_EMPTY"),
    ("Wireless", "Wireless LANs", "wireless/wireless-lans/", "enterprise / technician WLANs", "INTENTIONALLY_NOT_MODELLED"),
    ("Wireless", "Wireless LAN groups", "wireless/wireless-lan-groups/", "WLAN grouping", "INTENTIONALLY_NOT_MODELLED"),
    ("Wireless", "Wireless links", "wireless/wireless-links/", "point-to-point radio links", "INTENTIONALLY_NOT_MODELLED"),
    ("Virtualisation", "Clusters", "virtualization/clusters/", "hypervisor / container clusters", "INTENTIONALLY_EMPTY"),
    ("Virtualisation", "Cluster types", "virtualization/cluster-types/", "cluster technologies", "INTENTIONALLY_EMPTY"),
    ("Virtualisation", "Cluster groups", "virtualization/cluster-groups/", "cluster grouping", "INTENTIONALLY_EMPTY"),
    ("Virtualisation", "Virtual machines", "virtualization/virtual-machines/", "virtual workloads", "INTENTIONALLY_EMPTY"),
    ("Virtualisation", "Virtual device contexts", "dcim/virtual-device-contexts/", "partitioned network devices", "INTENTIONALLY_EMPTY"),
    ("Circuits", "Circuits", "circuits/circuits/", "carrier / transport circuits (Stage 18F simulated DCI)", "INTENTIONALLY_EMPTY"),
    ("Circuits", "Circuit types", "circuits/circuit-types/", "circuit categories", "INTENTIONALLY_EMPTY"),
    ("Circuits", "Circuit terminations", "circuits/circuit-terminations/", "circuit A / Z ends", "INTENTIONALLY_EMPTY"),
    ("Circuits", "Providers", "circuits/providers/", "carrier / transport providers", "INTENTIONALLY_EMPTY"),
    ("Circuits", "Provider accounts", "circuits/provider-accounts/", "carrier billing accounts (never an AWS account)", "INTENTIONALLY_EMPTY"),
    ("Circuits", "Provider networks", "circuits/provider-networks/", "carrier networks circuits terminate into", "INTENTIONALLY_EMPTY"),
]
# catalogue domains where an identical description on two different objects makes the description ambiguous
CATALOGUES = {"Sites", "Locations", "Rack groups", "Rack types", "Rack roles", "Device roles", "Device types",
              "Manufacturers", "Platforms", "Prefix / VLAN roles", "VRFs", "VLAN groups", "Cooling sources",
              "Power panels", "Providers", "Circuit types", "Cluster types", "Module types", "RIRs"}
NAMED_FIELD = {"Circuits": "cid", "Cables": "label", "IP addresses": "address", "Prefixes": "prefix",
               "Aggregates": "prefix", "IP ranges": "start_address", "ASNs": "asn", "VLANs": "name",
               "MAC addresses": "mac_address", "Circuit terminations": "term_side", "Device types": "model",
               "Rack types": "model", "Module types": "model"}
NAME_OPTIONAL = {"Cables", "Circuit terminations", "IP addresses", "Prefixes", "Aggregates", "IP ranges", "ASNs",
                 "MAC addresses", "Wireless links", "Power ports", "Power outlets"}
TEMP_RX = re.compile(r"(?i)\b(tmp|temp|temporary|debug|todo|fixme|xxx|foo|asdf|dummy|scratch|untitled|copy of|"
                     r"delete ?me|do not use|wip|draft|placeholder)\b")
DEV_RX = re.compile(r"(?i)\b(dev|development|sandbox|playground|poc)\b")
EMPLOYER_STYLE_RX = re.compile(r"(?i)\b(aws|amazon)[- ](inspired|style|like|internal)\b")
CLOUD_RX = re.compile(r"(?i)\b(aws|amazon)\b")
ENVIRONMENT_SEGMENT_DOMAINS = {"Prefixes", "VLANs", "VLAN groups", "VRFs", "Prefix / VLAN roles"}
LIQUID_SOURCE_TYPES = {"cdu", "manifold", "rdhx", "rear-door", "chiller", "dry-cooler", "cooling-tower", "liquid",
                       "immersion", "direct-to-chip"}


def sig(name):
    """Shape of a name: upper letters -> A, lower -> a, digits -> 9 (runs collapsed)."""
    s = re.sub(r"\d+", "9", re.sub(r"[a-z]+", "a", re.sub(r"[A-Z]+", "A", name)))
    return s


def case_class(name):
    letters = [c for c in name if c.isalpha()]
    if not letters:
        return "no-letters"
    if all(c.isupper() for c in letters):
        return "UPPER"
    if all(c.islower() for c in letters):
        return "lower"
    return "Mixed"


def text_of(o, *keys):
    vals = []
    for k in keys:
        v = o.get(k)
        if isinstance(v, dict):
            v = v.get("label") or v.get("value")
        if v not in (None, ""):
            vals.append(str(v))
    return " | ".join(vals)


def naming(domain, objs):
    """Naming quality of one domain: blank names, temp / dev wording, case mix, name shapes, ambiguous descriptions."""
    key = NAMED_FIELD.get(domain, "name")
    names = [str(o.get(key)) for o in objs if o.get(key) not in (None, "")]
    blank = sum(1 for o in objs if o.get(key) in (None, ""))

    def grouped(rx, *fields):
        """Findings grouped by matched wording: count, distinct texts and up to three example objects."""
        g = {}
        for o in objs:
            txt = text_of(o, *fields)
            m = rx.search(txt)
            if m:
                e = g.setdefault(m.group(0), {"match": m.group(0), "count": 0, "examples": [], "texts": set()})
                e["count"] += 1
                e["texts"].add(o.get("description") or txt)
                if len(e["examples"]) < 3:
                    e["examples"].append(str(o.get(key) or o.get("display")))
        return [{**{k: v for k, v in e.items() if k != "texts"}, "distinct_texts": len(e["texts"]),
                 "sample_text": sorted(e["texts"])[0]} for e in sorted(g.values(), key=lambda x: x["match"].lower())]
    temp = grouped(TEMP_RX, key, "label", "description", "comments")
    dev = grouped(DEV_RX, key, "label", "description", "comments")
    employer = grouped(EMPLOYER_STYLE_RX, "description", "comments")
    cloud = sum(1 for o in objs if CLOUD_RX.search(text_of(o, key, "description", "comments")))
    cases = Counter(case_class(n) for n in names) if key == "name" else Counter()
    shapes = Counter(sig(n) for n in names) if key == "name" else Counter()
    ambiguous = []
    if domain in CATALOGUES:
        by_desc = {}
        for o in objs:
            if o.get("description"):
                by_desc.setdefault(o["description"], []).append(str(o.get(key) or o.get("display")))
        ambiguous = [{"description": d, "objects": sorted(v)} for d, v in sorted(by_desc.items()) if len(v) > 1]
    return {"field": key, "named": len(names), "blank": blank,
            "blank_is_operational_gap": blank > 0 and domain not in NAME_OPTIONAL,
            "temporary_or_debug_wording": temp, "development_only_wording": dev,
            "employer_style_wording": employer, "cloud_mentions": cloud,
            "case_classes": dict(cases), "name_shapes_top": shapes.most_common(6), "name_shape_count": len(shapes),
            "ambiguous_shared_descriptions": ambiguous}


def main():
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    c = RC.Clients(None)
    st = RC.guard_self_test(c)
    E = c.netbox()
    oc0 = E.object_change_count()
    data, rows = {}, []
    for group, domain, ep, purpose, empty_decision in DOMAINS:
        data[domain] = E.get_all(ep)
    by = {d: data[d] for _, d, *_ in DOMAINS}

    # ---- platforms / manufacturers / BRK fabric
    devs = by["Devices"]
    fabric = [d for d in devs if (d.get("custom_fields") or {}).get("brick_id") == "BRK-B01"
              and ((d.get("role") or {}).get("slug") in ("spine-switch", "tor-switch"))]
    dtypes = {t["id"]: t for t in by["Device types"]}
    plat_use = Counter(((d.get("platform") or {}).get("name") or "(none)") for d in devs)
    fabric_detail = Counter((dtypes[d["device_type"]["id"]]["manufacturer"]["name"], d["device_type"]["model"],
                             (d.get("platform") or {}).get("name")) for d in fabric)
    platforms = {"platforms": [{"name": p["name"], "slug": p["slug"],
                                "manufacturer": (p.get("manufacturer") or {}).get("name"),
                                "devices": plat_use.get(p["name"], 0)} for p in by["Platforms"]],
                 "devices_by_platform": dict(plat_use),
                 "brk_b01_fabric_devices": len(fabric),
                 "brk_b01_fabric_manufacturer_model_platform": [list(k) + [v] for k, v in sorted(fabric_detail.items())],
                 "manufacturers": sorted(m["name"] for m in by["Manufacturers"])}
    platforms["cisco_nx_os_only_valid"] = len(fabric) == 16 and all(
        k[0] == "Cisco" and k[2] == "Cisco NX-OS" for k in fabric_detail)
    platforms["devices_without_platform_by_role"] = dict(Counter((d.get("role") or {}).get("name") for d in devs
                                                                 if not d.get("platform")))
    platforms["devices_without_platform_by_manufacturer"] = dict(Counter(
        dtypes[d["device_type"]["id"]]["manufacturer"]["name"] for d in devs if not d.get("platform")))

    # ---- modules
    fabric_types = {d["device_type"]["id"] for d in fabric}
    modules = {"modules": len(by["Modules"]), "module_bays": len(by["Module bays"]), "module_types": len(by["Module types"]),
               "fabric_device_types": sorted(dtypes[t]["model"] for t in fabric_types),
               "fabric_types_module_bay_templates": sum(dtypes[t].get("module_bay_template_count") or 0 for t in fabric_types),
               "fabric_types_subdevice_role": sorted({str((dtypes[t].get("subdevice_role") or {}).get("value"))
                                                      for t in fabric_types}),
               "inventory_items": len(by["Inventory items"]),
               "inventory_item_roles": dict(Counter(((i.get("role") or {}).get("name") or "(none)")
                                                    for i in by["Inventory items"]))}
    modules["modules_zero_valid"] = modules["modules"] == 0 and modules["fabric_types_module_bay_templates"] == 0

    # ---- virtualisation / wireless
    virt = {d: len(by[d]) for d in ("Clusters", "Cluster types", "Cluster groups", "Virtual machines",
                                    "Virtual device contexts")}
    wl_ifaces = sum(1 for i in by["Interfaces"] if str((i.get("type") or {}).get("value", "")).startswith("ieee802.11"))
    wireless = {**{d: len(by[d]) for d in ("Wireless LANs", "Wireless LAN groups", "Wireless links")},
                "wireless_interfaces": wl_ifaces}

    # ---- circuits / providers
    terms = by["Circuit terminations"]
    circuits = []
    for ci in by["Circuits"]:
        sides = sorted(t.get("term_side") for t in terms if (t.get("circuit") or {}).get("id") == ci["id"])
        circuits.append({"cid": ci["cid"], "provider": (ci.get("provider") or {}).get("name"),
                         "provider_account": (ci.get("provider_account") or {}).get("name"),
                         "type": (ci.get("type") or {}).get("name"), "status": (ci.get("status") or {}).get("value"),
                         "terminations": sides,
                         "termination_types": sorted({str(t.get("termination_type")) for t in terms
                                                      if (t.get("circuit") or {}).get("id") == ci["id"]})})
    aws_as_provider = [x.get("name") for x in by["Providers"] + by["Provider accounts"] + by["Provider networks"]
                       if CLOUD_RX.search(text_of(x, "name", "account", "description", "comments"))]
    providers = {"providers": [{"name": p["name"], "description": p.get("description")} for p in by["Providers"]],
                 "provider_accounts": len(by["Provider accounts"]), "provider_networks": len(by["Provider networks"]),
                 "circuits": circuits, "aws_represented_as_provider_object": aws_as_provider,
                 "circuits_consistent": all(x["provider"] and x["terminations"] == ["A", "Z"] for x in circuits)}

    # ---- racks, reservations, utilisation of the BRK-B01 racks
    racks = {r["id"]: r for r in by["Racks"]}
    brk_racks = sorted((r for r in by["Racks"] if re.fullmatch(r"DUB-B01-R0[1-9]", r["name"])), key=lambda r: r["name"])
    util = []
    for r in brk_racks:
        used = sum(float(dtypes[d["device_type"]["id"]].get("u_height") or 0) for d in devs
                   if (d.get("rack") or {}).get("id") == r["id"] and d.get("position") is not None)
        util.append({"rack": r["name"], "u_height": r.get("u_height"), "u_used": used,
                     "utilisation_pct": round(100 * used / r["u_height"], 1) if r.get("u_height") else None})
    reservations = {"rack_reservations": len(by["Rack reservations"]), "brk_b01_rack_utilisation": util,
                    "racks_total": len(by["Racks"])}

    # ---- MAC addresses
    refs = []
    for f in sorted(HERE.glob("*.py")):
        if f.name.startswith(("81-", "82-")):
            continue
        if re.search(r"mac_address|mac-addresses|primary_mac", f.read_text(encoding="utf-8", errors="ignore")):
            refs.append(f.name)
    mac = {"mac_addresses": len(by["MAC addresses"]),
           "interfaces_with_primary_mac": sum(1 for i in by["Interfaces"] if i.get("primary_mac_address")),
           "code_references": refs,
           "code_references_are_audit_coverage_only": all(re.match(r"(16|52)-", x) for x in refs)}

    # ---- cooling (NetBox 4.7 semantics)
    src, feeds = by["Cooling sources"], by["Cooling feeds"]
    rtypes = by["Rack types"]
    cool_dev = Counter(str((d.get("cooling_method") or {}).get("value")) for d in devs)
    cool_dt = Counter(str((t.get("cooling_method") or {}).get("value")) for t in by["Device types"])
    liquid_devices = [d["name"] for d in devs if (d.get("cooling_method") or {}).get("value") not in (None, "air")]
    liquid_types = [t["model"] for t in by["Device types"] if (t.get("cooling_method") or {}).get("value") not in (None, "air")]
    liquid_sources = [s["name"] for s in src if str((s.get("type") or {}).get("value")).lower() in LIQUID_SOURCE_TYPES
                      or s.get("fluid_type")]
    liquid_racks = [r["name"] for r in by["Racks"] if (r.get("cooling_capability") or {}).get("value") not in (None, "air-only", "air")]
    missing = []
    for d in devs:
        if d["name"] in liquid_devices:
            if not d.get("cooling_intake_count"):
                missing.append(f"{d['name']}: cooling intake")
            if not d.get("cooling_outflow_count"):
                missing.append(f"{d['name']}: cooling outflow")
    if (liquid_devices or liquid_types) and not liquid_sources:
        missing.append("liquid-capable cooling source (CDU / manifold) feeding the liquid devices")
    feed_racks = Counter((f.get("rack") or {}).get("name") for f in feeds)
    feed_src = Counter((f.get("cooling_source") or {}).get("name") for f in feeds)
    cooling = {"sources": [{"name": s["name"], "type": (s.get("type") or {}).get("value"),
                            "status": (s.get("status") or {}).get("value"), "fluid_type": s.get("fluid_type"),
                            "cooling_capacity": s.get("cooling_capacity")} for s in src],
               "source_count": len(src), "feed_count": len(feeds), "intake_count": len(by["Cooling intakes"]),
               "outflow_count": len(by["Cooling outflows"]), "feeds_per_source": dict(feed_src),
               "racks_with_feeds": len([k for k in feed_racks if k]),
               "feeds_per_rack": sorted(set(feed_racks.values())),
               "rack_cooling_capability": dict(Counter(str((r.get("cooling_capability") or {}).get("value"))
                                                       for r in by["Racks"])),
               "rack_cooling_capacity_set": sum(1 for r in by["Racks"] if r.get("cooling_capacity") is not None),
               "rack_type_cooling_capability": {t["model"]: (t.get("cooling_capability") or {}).get("value") for t in rtypes},
               "device_cooling_method": dict(cool_dev), "device_type_cooling_method": dict(cool_dt),
               "liquid_or_hybrid": {"devices": liquid_devices, "device_types": liquid_types, "sources": liquid_sources,
                                    "racks": liquid_racks},
               "missing_liquid_topology": missing}
    cooling["devices_by_cooling_method_and_role"] = sorted(
        [str(cm), role, n] for (cm, role), n in Counter(
            ((d.get("cooling_method") or {}).get("value"), (d.get("role") or {}).get("name")) for d in devs).items())
    cooling["air_cooled_devices"] = cool_dev.get("air", 0)
    cooling["liquid_cooled_devices"] = cool_dev.get("liquid", 0)
    cooling["hybrid_cooled_devices"] = cool_dev.get("hybrid", 0)
    cooling["intakes_outflows_absent_for_air_devices"] = cooling["intake_count"] == cooling["outflow_count"] == 0
    cooling["COOLING_MODEL_INCONSISTENT"] = bool(missing)

    # ---- per-domain rows
    special_review = {"Platforms": not platforms["cisco_nx_os_only_valid"],
                      "Modules": not modules["modules_zero_valid"] and modules["modules"] == 0,
                      "Providers": bool(aws_as_provider), "Provider accounts": bool(aws_as_provider),
                      "Circuits": not providers["circuits_consistent"],
                      "Cooling intakes": cooling["COOLING_MODEL_INCONSISTENT"],
                      "Cooling outflows": cooling["COOLING_MODEL_INCONSISTENT"]}
    unexpected_if_present = {"Wireless LANs", "Wireless LAN groups", "Wireless links", "Clusters", "Cluster types",
                             "Cluster groups", "Virtual machines", "Virtual device contexts", "MAC addresses",
                             "Rack reservations", "Modules", "Module bays", "Module types", "Provider accounts",
                             "Provider networks", "Cooling intakes", "Cooling outflows"}
    recommendations, labels = [], []
    for group, domain, ep, purpose, empty_decision in DOMAINS:
        objs = data[domain]
        nm = naming(domain, objs)
        n = len(objs)
        if n == 0:
            decision = empty_decision or "REVIEW_REQUIRED"
        elif special_review.get(domain) or (domain in unexpected_if_present):
            decision = "REVIEW_REQUIRED"
        else:
            decision = "IN_SCOPE"
        # DEV / Development inside IPAM segmentation (prod / dev / test networks of the simulated DC) is a deliberate
        # environment label, like SIMULATED / LAB / TEST: recorded as information, not as a naming issue.
        deliberate = nm["development_only_wording"] if domain in ENVIRONMENT_SEGMENT_DOMAINS else []
        dev_issues = [] if deliberate else nm["development_only_wording"]
        nm["deliberate_environment_labels"] = deliberate
        issues = nm["temporary_or_debug_wording"] + dev_issues + nm["employer_style_wording"] + \
            [a["description"] for a in nm["ambiguous_shared_descriptions"]]
        quality = "GOOD" if not issues and not nm["blank_is_operational_gap"] else "RECOMMENDATIONS"
        if n == 0:
            quality = "N/A (empty)"
        for g in deliberate:
            labels.append({"domain": domain, "match": g["match"], "count": g["count"], "examples": g["examples"],
                           "sample_text": g["sample_text"]})
        for kind, field in (("temporary/debug wording", "temporary_or_debug_wording"),
                            ("development-only wording", None if deliberate else "development_only_wording"),
                            ("employer-style cloud wording in a private-DC description", "employer_style_wording")):
            if field is None:
                continue
            for g in nm[field]:
                recommendations.append({"domain": domain, "kind": kind, "match": g["match"], "count": g["count"],
                                        "examples": g["examples"], "sample_text": g["sample_text"]})
        for a in nm["ambiguous_shared_descriptions"]:
            recommendations.append({"domain": domain, "kind": "identical description on different catalogue objects",
                                    "match": a["description"], "count": len(a["objects"]), "examples": a["objects"][:3],
                                    "sample_text": a["description"]})
        if nm["blank_is_operational_gap"]:
            recommendations.append({"domain": domain, "kind": "blank name where a name is operationally expected",
                                    "match": "(blank)", "count": nm["blank"], "examples": [], "sample_text": ""})
        rows.append({"group": group, "domain": domain, "endpoint": ep, "count": n, "purpose": purpose,
                     "naming_quality": quality, "naming": nm, "decision": decision})
    oc1 = E.object_change_count()
    writes = sum(v for k, v in c.nb_methods.items() if k not in R.NETBOX_ALLOWED_METHODS)
    i18 = json.loads(I18_READONLY_PROOF.read_text(encoding="utf-8"))
    checks = {"guard_self_test_all_blocked": all(x["outcome"] == R.BLOCKED_BY_POLICY for x in st),
              "netbox_read_only_0_writes": writes == 0 and not c.blocked,
              "netbox_changelog_unchanged": oc0 == oc1 == i18["netbox_changelog_after"],
              "cooling_model_consistent": not cooling["COOLING_MODEL_INCONSISTENT"],
              "no_aws_account_as_provider_object": not aws_as_provider,
              "no_unexpected_objects_in_intentionally_empty_domains": not [
                  r["domain"] for r in rows if r["domain"] in unexpected_if_present and r["count"]
                  and r["domain"] not in ("Cooling intakes", "Cooling outflows")],
              "platform_decision_valid": platforms["cisco_nx_os_only_valid"],
              "modules_decision_valid": modules["modules_zero_valid"]}
    res = "PASS" if all(checks.values()) else "REVIEW_REQUIRED"
    out(f"Stage 18J-B0 NetBox realism audit | {stamp} | {res}")
    for r in rows:
        out(f"  {r['group']:14s} {r['domain']:24s} {r['count']:6d}  {r['decision']:26s} naming={r['naming_quality']}")
    out(f"  platforms: {platforms['devices_by_platform']} fabric={platforms['brk_b01_fabric_manufacturer_model_platform']}")
    out(f"  modules: {json.dumps({k: modules[k] for k in ('modules', 'module_bays', 'module_types', 'fabric_types_module_bay_templates', 'inventory_items', 'inventory_item_roles')})}")
    out(f"  circuits: {circuits} providers={providers['providers']}")
    out(f"  reservations: {reservations['rack_reservations']} utilisation={[(u['rack'], u['utilisation_pct']) for u in util]}")
    out(f"  mac: {json.dumps(mac)}")
    out(f"  cooling: sources={cooling['source_count']} feeds={cooling['feed_count']} intakes={cooling['intake_count']} "
        f"outflows={cooling['outflow_count']} device_methods={cooling['device_cooling_method']} "
        f"rack_capability={cooling['rack_cooling_capability']} COOLING_MODEL_INCONSISTENT={cooling['COOLING_MODEL_INCONSISTENT']}")
    out(f"  devices without platform by role: {platforms['devices_without_platform_by_role']}")
    out(f"  devices by cooling method and role: {cooling['devices_by_cooling_method_and_role']}")
    out(f"  rack type cooling capability: {cooling['rack_type_cooling_capability']}; feeds/source "
        f"{cooling['feeds_per_source']}; racks with feeds {cooling['racks_with_feeds']}")
    for x in labels:
        out(f"    = [{x['domain']}] deliberate environment label (no change): '{x['match']}' x{x['count']} | {x['sample_text']}")
    out(f"  recommendations: {len(recommendations)}")
    for x in recommendations:
        out(f"    - [{x['domain']}] {x['kind']}: '{x['match']}' x{x['count']} e.g. {x['examples']} | {x['sample_text']}")
    for k, v in checks.items():
        out(f"  [{'PASS' if v else 'FAIL'}] {k}")
    ev = {"stage": "18J-B0", "mode": "netbox-realism-audit", "generated_utc": stamp, "result": res, "checks": checks,
          "domains": rows, "platforms": platforms, "modules": modules, "virtualisation": virt, "wireless": wireless,
          "providers": providers, "rack_reservations": reservations, "mac_addresses": mac, "cooling": cooling,
          "naming_recommendations": recommendations, "deliberate_environment_labels": labels,
          "read_only_proof": {"netbox_methods": dict(c.nb_methods), "netbox_write_requests": writes,
                              "netbox_changelog_before": oc0, "netbox_changelog_after": oc1,
                              "guard_self_test": f"{sum(1 for x in st if x['outcome'] == R.BLOCKED_BY_POLICY)}/{len(st)} blocked"},
          "policy": "read-only; no NetBox object created, renamed or deleted; recommendations only"}
    if "--dry-run" in sys.argv:
        print("dry run: no evidence written")
        return 0 if res == "PASS" else 1
    RAW.mkdir(parents=True, exist_ok=True)
    LOGS.mkdir(parents=True, exist_ok=True)
    name = f"18jb0-netbox-realism-audit-{stamp}"
    (RAW / f"{name}.json").write_text(json.dumps(ev, indent=2, sort_keys=True, default=str) + "\n", encoding="utf-8")
    (LOGS / f"{name}.txt").write_text("\n".join(LOG) + "\n", encoding="utf-8")
    print(f"Evidence: 07-testing/raw/stage18j/{name}.json")
    return 0 if res == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
