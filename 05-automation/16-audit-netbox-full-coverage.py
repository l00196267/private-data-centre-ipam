import json
import os
import sys
from pathlib import Path

import requests
from dotenv import load_dotenv


BASE = Path(__file__).resolve().parent
PROJECT = BASE.parent

SCHEMA_FILE = (
    PROJECT
    / "08-evidence"
    / "logs"
    / "netbox-data-model-schema.json"
)

JSON_OUT = (
    PROJECT
    / "08-evidence"
    / "logs"
    / "netbox-full-coverage-audit.json"
)

TEXT_OUT = (
    PROJECT
    / "08-evidence"
    / "logs"
    / "netbox-full-coverage-audit.txt"
)


load_dotenv(
    PROJECT / ".env",
    override=True,
)

NETBOX_URL = (
    os.getenv("NETBOX_URL", "")
    .strip()
    .rstrip("/")
)

NETBOX_TOKEN = (
    os.getenv("NETBOX_TOKEN", "")
    .strip()
)


def abort(message):
    print(f"\nERROR: {message}")
    sys.exit(1)


if not NETBOX_URL:
    abort("NETBOX_URL missing.")

if not NETBOX_TOKEN:
    abort("NETBOX_TOKEN missing.")

if not SCHEMA_FILE.exists():
    abort(
        "NetBox schema discovery file missing."
    )


with SCHEMA_FILE.open(
    "r",
    encoding="utf-8",
) as handle:
    schema = json.load(handle)


session = requests.Session()

session.headers.update({
    "Authorization": f"Bearer {NETBOX_TOKEN}",
    "Accept": "application/json",
})


# domain, label, app, model, priority, expected/minimum
CHECKS = [

    # --------------------------------------------------------
    # ORGANISATION / PHYSICAL
    # --------------------------------------------------------

    ("Organisation", "Regions",
     "dcim", "regions", "BASELINE", 1),

    ("Organisation", "Site Groups",
     "dcim", "site-groups", "BASELINE", 1),

    ("Organisation", "Sites",
     "dcim", "sites", "BASELINE", 1),

    ("Organisation", "Locations",
     "dcim", "locations", "BASELINE", 2),

    ("Organisation", "Rack Groups",
     "dcim", "rack-groups", "BASELINE", 20),

    ("Organisation", "Rack Roles",
     "dcim", "rack-roles", "BASELINE", 5),

    ("Organisation", "Rack Types",
     "dcim", "rack-types", "BASELINE", 1),

    ("Organisation", "Racks",
     "dcim", "racks", "BASELINE", 200),

    ("Organisation", "Tenants",
     "tenancy", "tenants", "EXTENSION", 1),

    ("Organisation", "Contacts",
     "tenancy", "contacts", "EXTENSION", 1),

    ("Organisation", "Contact Roles",
     "tenancy", "contact-roles", "EXTENSION", 1),

    ("Organisation", "Contact Groups",
     "tenancy", "contact-groups", "EXTENSION", 1),

    ("Organisation", "Contact Assignments",
     "tenancy", "contact-assignments", "EXTENSION", 1),


    # --------------------------------------------------------
    # DEVICES / CONNECTIONS
    # --------------------------------------------------------

    ("Devices", "Manufacturers",
     "dcim", "manufacturers", "BASELINE", 2),

    ("Devices", "Device Types",
     "dcim", "device-types", "BASELINE", 4),

    ("Devices", "Device Roles",
     "dcim", "device-roles", "BASELINE", 10),

    ("Devices", "Platforms",
     "dcim", "platforms", "CORE", 1),

    ("Devices", "Devices",
     "dcim", "devices", "BASELINE", 23),

    ("Devices", "Interfaces",
     "dcim", "interfaces", "BASELINE", 911),

    ("Devices", "MAC Addresses",
     "dcim", "mac-addresses", "CORE", 1),

    ("Devices", "Inventory Item Roles",
     "dcim", "inventory-item-roles", "EXTENSION", 1),

    ("Devices", "Inventory Items",
     "dcim", "inventory-items", "EXTENSION", 1),

    ("Devices", "Module Types",
     "dcim", "module-types", "EXTENSION", 1),

    ("Devices", "Modules",
     "dcim", "modules", "EXTENSION", 1),

    ("Connections", "Cables",
     "dcim", "cables", "CORE", 1),

    ("Connections", "Cable Bundles",
     "dcim", "cable-bundles", "EXTENSION", 1),

    ("Connections", "Console Ports",
     "dcim", "console-ports", "CORE", 1),

    ("Connections", "Console Server Ports",
     "dcim", "console-server-ports", "CORE", 1),

    ("Connections", "Power Ports",
     "dcim", "power-ports", "CORE", 1),

    ("Connections", "Power Outlets",
     "dcim", "power-outlets", "EXTENSION", 1),

    ("Connections", "Front Ports",
     "dcim", "front-ports", "EXTENSION", 1),

    ("Connections", "Rear Ports",
     "dcim", "rear-ports", "EXTENSION", 1),

    ("Devices", "Virtual Chassis",
     "dcim", "virtual-chassis", "OPTIONAL", 1),

    ("Devices", "Virtual Device Contexts",
     "dcim", "virtual-device-contexts", "OPTIONAL", 1),


    # --------------------------------------------------------
    # IPAM
    # --------------------------------------------------------

    ("IPAM", "VRFs",
     "ipam", "vrfs", "CORE", 1),

    ("IPAM", "Route Targets",
     "ipam", "route-targets", "CORE", 1),

    ("IPAM", "RIRs",
     "ipam", "rirs", "OPTIONAL", 1),

    ("IPAM", "Aggregates",
     "ipam", "aggregates", "OPTIONAL", 1),

    ("IPAM", "ASNs",
     "ipam", "asns", "CORE", 1),

    ("IPAM", "ASN Ranges",
     "ipam", "asn-ranges", "CORE", 1),

    ("IPAM", "Prefixes",
     "ipam", "prefixes", "BASELINE", 18),

    ("IPAM", "IP Ranges",
     "ipam", "ip-ranges", "CORE", 1),

    ("IPAM", "IP Addresses",
     "ipam", "ip-addresses", "BASELINE", 7),

    ("IPAM", "FHRP Groups",
     "ipam", "fhrp-groups", "EXTENSION", 1),

    ("IPAM", "FHRP Assignments",
     "ipam", "fhrp-group-assignments", "EXTENSION", 1),

    ("IPAM", "VLAN Groups",
     "ipam", "vlan-groups", "BASELINE", 1),

    ("IPAM", "VLANs",
     "ipam", "vlans", "BASELINE", 10),

    ("IPAM", "VLAN Translation Policies",
     "ipam", "vlan-translation-policies", "OPTIONAL", 1),

    ("IPAM", "Services",
     "ipam", "services", "EXTENSION", 1),

    ("IPAM", "Service Templates",
     "ipam", "service-templates", "EXTENSION", 1),


    # --------------------------------------------------------
    # WIRELESS
    # --------------------------------------------------------

    ("Wireless", "Wireless LAN Groups",
     "wireless", "wireless-lan-groups", "EXTENSION", 1),

    ("Wireless", "Wireless LANs",
     "wireless", "wireless-lans", "EXTENSION", 1),

    ("Wireless", "Wireless Links",
     "wireless", "wireless-links", "OPTIONAL", 1),


    # --------------------------------------------------------
    # VPN
    # --------------------------------------------------------

    ("VPN", "IKE Proposals",
     "vpn", "ike-proposals", "EXTENSION", 1),

    ("VPN", "IKE Policies",
     "vpn", "ike-policies", "EXTENSION", 1),

    ("VPN", "IPsec Proposals",
     "vpn", "ipsec-proposals", "EXTENSION", 1),

    ("VPN", "IPsec Policies",
     "vpn", "ipsec-policies", "EXTENSION", 1),

    ("VPN", "IPsec Profiles",
     "vpn", "ipsec-profiles", "EXTENSION", 1),

    ("VPN", "Tunnel Groups",
     "vpn", "tunnel-groups", "EXTENSION", 1),

    ("VPN", "Tunnels",
     "vpn", "tunnels", "EXTENSION", 1),

    ("VPN", "Tunnel Terminations",
     "vpn", "tunnel-terminations", "EXTENSION", 1),

    ("VPN", "L2VPNs",
     "vpn", "l2vpns", "OPTIONAL", 1),


    # --------------------------------------------------------
    # VIRTUALIZATION
    # --------------------------------------------------------

    ("Virtualization", "Cluster Groups",
     "virtualization", "cluster-groups", "EXTENSION", 1),

    ("Virtualization", "Cluster Types",
     "virtualization", "cluster-types", "EXTENSION", 1),

    ("Virtualization", "Clusters",
     "virtualization", "clusters", "EXTENSION", 1),

    ("Virtualization", "VM Types",
     "virtualization", "virtual-machine-types", "EXTENSION", 1),

    ("Virtualization", "Virtual Machines",
     "virtualization", "virtual-machines", "EXTENSION", 1),

    ("Virtualization", "VM Interfaces",
     "virtualization", "interfaces", "EXTENSION", 1),

    ("Virtualization", "Virtual Disks",
     "virtualization", "virtual-disks", "EXTENSION", 1),


    # --------------------------------------------------------
    # CIRCUITS / DCI
    # --------------------------------------------------------

    ("Circuits", "Providers",
     "circuits", "providers", "EXTENSION", 1),

    ("Circuits", "Provider Accounts",
     "circuits", "provider-accounts", "EXTENSION", 1),

    ("Circuits", "Provider Networks",
     "circuits", "provider-networks", "EXTENSION", 1),

    ("Circuits", "Circuit Types",
     "circuits", "circuit-types", "EXTENSION", 1),

    ("Circuits", "Circuit Groups",
     "circuits", "circuit-groups", "EXTENSION", 1),

    ("Circuits", "Circuits",
     "circuits", "circuits", "EXTENSION", 1),

    ("Circuits", "Circuit Terminations",
     "circuits", "circuit-terminations", "EXTENSION", 1),

    ("Circuits", "Virtual Circuits",
     "circuits", "virtual-circuits", "OPTIONAL", 1),


    # --------------------------------------------------------
    # POWER
    # --------------------------------------------------------

    ("Power", "Power Panels",
     "dcim", "power-panels", "EXTENSION", 1),

    ("Power", "Power Feeds",
     "dcim", "power-feeds", "EXTENSION", 2),


    # --------------------------------------------------------
    # COOLING
    # --------------------------------------------------------

    ("Cooling", "Cooling Sources",
     "dcim", "cooling-sources", "EXTENSION", 1),

    ("Cooling", "Cooling Feeds",
     "dcim", "cooling-feeds", "EXTENSION", 1),

    ("Cooling", "Cooling Intakes",
     "dcim", "cooling-intakes", "EXTENSION", 1),

    ("Cooling", "Cooling Outflows",
     "dcim", "cooling-outflows", "EXTENSION", 1),


    # --------------------------------------------------------
    # PROVISIONING / OPERATIONS
    # --------------------------------------------------------

    ("Provisioning", "Config Context Profiles",
     "extras", "config-context-profiles", "EXTENSION", 1),

    ("Provisioning", "Config Contexts",
     "extras", "config-contexts", "EXTENSION", 1),

    ("Provisioning", "Config Templates",
     "extras", "config-templates", "EXTENSION", 1),

    ("Operations", "Custom Field Choice Sets",
     "extras", "custom-field-choice-sets", "BASELINE", 14),

    ("Operations", "Custom Fields",
     "extras", "custom-fields", "BASELINE", 25),

    ("Operations", "Tags",
     "extras", "tags", "BASELINE", 12),

    ("Operations", "Event Rules",
     "extras", "event-rules", "EXTENSION", 1),

    ("Operations", "Webhooks",
     "extras", "webhooks", "EXTENSION", 1),

    ("Operations", "Journal Entries",
     "extras", "journal-entries", "EXTENSION", 1),

    ("Operations", "Notification Groups",
     "extras", "notification-groups", "EXTENSION", 1),
]


def find_endpoint(app, model):

    return (
        schema
        .get("applications", {})
        .get(app, {})
        .get(model, {})
        .get("endpoint")
    )


def count_endpoint(path):

    if not path:
        return None, "endpoint missing"

    response = session.get(
        f"{NETBOX_URL}{path}",
        params={"limit": 1},
        timeout=30,
    )

    if response.status_code != 200:

        return (
            None,
            f"HTTP {response.status_code}"
        )

    try:
        data = response.json()

    except Exception:
        return None, "non-JSON response"


    if (
        isinstance(data, dict)
        and "count" in data
    ):
        return int(data["count"]), None


    if isinstance(data, list):
        return len(data), None


    return None, "not a list endpoint"


def classify(
    priority,
    count,
    minimum,
):

    if count is None:
        return "UNKNOWN"

    if priority == "BASELINE":

        if count >= minimum:
            return "COMPLETE"

        return "BASELINE_FAIL"


    if priority == "CORE":

        if count >= minimum:
            return "STARTED"

        return "CORE_GAP"


    if priority == "EXTENSION":

        if count >= minimum:
            return "STARTED"

        return "PLANNED"


    if priority == "OPTIONAL":

        if count > 0:
            return "USED"

        return "OPTIONAL"


    return "UNKNOWN"


print("=" * 100)
print("NETBOX FULL DATA CENTRE COVERAGE AUDIT")
print("=" * 100)

print()
print("MODE: READ-ONLY")
print("HTTP: GET only")
print("POST: DISABLED")
print("PATCH: DISABLED")
print("DELETE: DISABLED")


results = []

baseline_failures = []

core_gaps = []

extension_gaps = []


for (
    domain,
    label,
    app,
    model,
    priority,
    minimum,
) in CHECKS:

    endpoint = find_endpoint(
        app,
        model,
    )

    count, error = count_endpoint(
        endpoint
    )

    status = classify(
        priority,
        count,
        minimum,
    )

    record = {
        "domain": domain,
        "label": label,
        "application": app,
        "model": model,
        "endpoint": endpoint,
        "priority": priority,
        "minimum_target": minimum,
        "current_count": count,
        "status": status,
        "error": error,
    }

    results.append(record)


    if status == "BASELINE_FAIL":
        baseline_failures.append(record)

    if status == "CORE_GAP":
        core_gaps.append(record)

    if (
        priority == "EXTENSION"
        and status == "PLANNED"
    ):
        extension_gaps.append(record)


domains = []


for record in results:
    if record["domain"] not in domains:
        domains.append(
            record["domain"]
        )


for domain in domains:

    print()
    print("-" * 100)
    print(domain.upper())
    print("-" * 100)

    for record in results:

        if record["domain"] != domain:
            continue

        count_text = (
            "?"
            if record["current_count"] is None
            else str(
                record["current_count"]
            )
        )

        print(
            f"{record['status']:<14} "
            f"{record['priority']:<10} "
            f"{count_text:>6}   "
            f"{record['label']}"
        )


summary = {
    "mode": "READ-ONLY",
    "checks": len(results),
    "baseline_failures": len(
        baseline_failures
    ),
    "core_gaps": len(core_gaps),
    "extension_gaps": len(
        extension_gaps
    ),
    "results": results,
}


JSON_OUT.parent.mkdir(
    parents=True,
    exist_ok=True,
)


with JSON_OUT.open(
    "w",
    encoding="utf-8",
) as handle:

    json.dump(
        summary,
        handle,
        indent=2,
    )


lines = []

lines.append(
    "NETBOX FULL DATA CENTRE COVERAGE AUDIT"
)

lines.append("=" * 100)

lines.append("")

lines.append(
    f"Checks             : "
    f"{len(results)}"
)

lines.append(
    f"Baseline failures  : "
    f"{len(baseline_failures)}"
)

lines.append(
    f"Core gaps          : "
    f"{len(core_gaps)}"
)

lines.append(
    f"Extension gaps     : "
    f"{len(extension_gaps)}"
)

lines.append("")


for record in results:

    lines.append(
        f"{record['domain']:<16} "
        f"{record['status']:<14} "
        f"{str(record['current_count']):>5} "
        f"{record['label']}"
    )


with TEXT_OUT.open(
    "w",
    encoding="utf-8",
) as handle:

    handle.write(
        "\n".join(lines)
    )


print()
print("=" * 100)
print("COVERAGE SUMMARY")
print("=" * 100)

print(
    f"Checks            : "
    f"{len(results)}"
)

print(
    f"Baseline failures : "
    f"{len(baseline_failures)}"
)

print(
    f"Core gaps         : "
    f"{len(core_gaps)}"
)

print(
    f"Extension gaps    : "
    f"{len(extension_gaps)}"
)

print()
print(
    f"JSON evidence : {JSON_OUT}"
)

print(
    f"Text evidence : {TEXT_OUT}"
)


if baseline_failures:

    print()
    print("=" * 100)
    print(
        "NETBOX FULL COVERAGE AUDIT: FAIL"
    )

    print(
        "Protected baseline regression "
        "detected."
    )

    print("=" * 100)

    sys.exit(1)


print()
print("=" * 100)
print("NETBOX FULL COVERAGE AUDIT: PASS")
print(
    "Existing protected baseline is healthy."
)
print(
    "Missing CORE and EXTENSION capabilities "
    "have been identified."
)
print("No NetBox objects were created.")
print("No NetBox objects were modified.")
print("No NetBox objects were deleted.")
print("=" * 100)
