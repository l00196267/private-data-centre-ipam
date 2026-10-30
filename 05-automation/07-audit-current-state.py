import json
import os
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import requests
from dotenv import load_dotenv


BASE_DIR = Path(__file__).resolve().parent
PROJECT_DIR = BASE_DIR.parent
OUTPUT_FILE = (
    PROJECT_DIR
    / "08-evidence"
    / "logs"
    / "netbox-current-state-audit.json"
)

load_dotenv(PROJECT_DIR / ".env", override=True)

NETBOX_URL = os.getenv("NETBOX_URL", "").strip().rstrip("/")
NETBOX_TOKEN = os.getenv("NETBOX_TOKEN", "").strip()

if not NETBOX_URL or not NETBOX_TOKEN:
    print("ERROR: NETBOX_URL or NETBOX_TOKEN missing.")
    sys.exit(1)


session = requests.Session()
session.headers.update({
    "Authorization": f"Bearer {NETBOX_TOKEN}",
    "Accept": "application/json",
})


def get_all(path):
    url = f"{NETBOX_URL}{path}"
    results = []

    while url:
        response = session.get(url, timeout=30)

        if response.status_code == 404:
            return {
                "available": False,
                "count": None,
                "results": [],
            }

        response.raise_for_status()

        data = response.json()

        if isinstance(data, dict) and "results" in data:
            results.extend(data["results"])
            url = data.get("next")
        else:
            return {
                "available": True,
                "count": 1,
                "results": [data],
            }

    return {
        "available": True,
        "count": len(results),
        "results": results,
    }


def nested_name(obj, field):
    value = obj.get(field)

    if isinstance(value, dict):
        return (
            value.get("name")
            or value.get("model")
            or value.get("display")
            or value.get("value")
        )

    return value


print("=" * 78)
print("PRIVATE DATA CENTRE - CURRENT STATE AUDIT")
print("=" * 78)
print("MODE: READ-ONLY")
print("HTTP operation permitted: GET only")


status_response = session.get(
    f"{NETBOX_URL}/api/status/",
    timeout=30,
)
status_response.raise_for_status()
status = status_response.json()


endpoints = {
    "regions": "/api/dcim/regions/",
    "site_groups": "/api/dcim/site-groups/",
    "sites": "/api/dcim/sites/",
    "locations": "/api/dcim/locations/",
    "rack_groups": "/api/dcim/rack-groups/",
    "rack_roles": "/api/dcim/rack-roles/",
    "rack_types": "/api/dcim/rack-types/",
    "racks": "/api/dcim/racks/",
    "manufacturers": "/api/dcim/manufacturers/",
    "device_types": "/api/dcim/device-types/",
    "device_roles": "/api/dcim/device-roles/",
    "devices": "/api/dcim/devices/",
    "interfaces": "/api/dcim/interfaces/",
    "cables": "/api/dcim/cables/",
    "console_ports": "/api/dcim/console-ports/",
    "power_ports": "/api/dcim/power-ports/",
    "power_outlets": "/api/dcim/power-outlets/",
    "power_panels": "/api/dcim/power-panels/",
    "power_feeds": "/api/dcim/power-feeds/",
    "ip_addresses": "/api/ipam/ip-addresses/",
    "prefixes": "/api/ipam/prefixes/",
    "vlans": "/api/ipam/vlans/",
    "vlan_groups": "/api/ipam/vlan-groups/",
    "vrfs": "/api/ipam/vrfs/",
    "asns": "/api/ipam/asns/",
    "fhrp_groups": "/api/ipam/fhrp-groups/",
    "circuits": "/api/circuits/circuits/",
    "providers": "/api/circuits/providers/",
    "clusters": "/api/virtualization/clusters/",
    "virtual_machines": "/api/virtualization/virtual-machines/",
    "tags": "/api/extras/tags/",
    "custom_fields": "/api/extras/custom-fields/",
}


inventory = {}

print("\n[1] OBJECT INVENTORY")

for name, endpoint in endpoints.items():
    result = get_all(endpoint)
    inventory[name] = result

    if result["available"]:
        print(f"{name:<20}: {result['count']}")
    else:
        print(f"{name:<20}: endpoint unavailable")


# ---------------------------------------------------------
# Rack role distribution
# ---------------------------------------------------------

rack_roles = Counter()

for rack in inventory["racks"]["results"]:
    role = nested_name(rack, "role") or "None"
    rack_roles[role] += 1


# ---------------------------------------------------------
# Device role distribution
# ---------------------------------------------------------

device_roles = Counter()

for device in inventory["devices"]["results"]:
    role = nested_name(device, "role") or "None"
    device_roles[role] += 1


# ---------------------------------------------------------
# Location distribution
# ---------------------------------------------------------

location_racks = Counter()

for rack in inventory["racks"]["results"]:
    location = nested_name(rack, "location") or "None"
    location_racks[location] += 1


# ---------------------------------------------------------
# Existing baseline validation
# ---------------------------------------------------------

print("\n[2] BASELINE VALIDATION")

checks = {
    "Locations == 2":
        inventory["locations"]["count"] == 2,

    "Rack Groups == 20":
        inventory["rack_groups"]["count"] == 20,

    "Racks == 200":
        inventory["racks"]["count"] == 200,

    "Network racks == 40":
        rack_roles.get("Network", 0) == 40,

    "Compute racks == 100":
        rack_roles.get("Compute", 0) == 100,

    "Storage racks == 40":
        rack_roles.get("Storage", 0) == 40,

    "Reserved racks == 20":
        rack_roles.get("Reserved", 0) == 20,

    "Devices == 7":
        inventory["devices"]["count"] == 7,

    "IP Addresses == 7":
        inventory["ip_addresses"]["count"] == 7,

    "Prefixes == 18":
        inventory["prefixes"]["count"] == 18,

    "VLANs == 10":
        inventory["vlans"]["count"] == 10,

    "VLAN Groups == 1":
        inventory["vlan_groups"]["count"] == 1,
}


failed = []

for description, passed in checks.items():
    if passed:
        print(f"PASS: {description}")
    else:
        print(f"FAIL: {description}")
        failed.append(description)


# ---------------------------------------------------------
# Gap indicators
# ---------------------------------------------------------

print("\n[3] ARCHITECTURE GAP INDICATORS")

gap_objects = [
    "cables",
    "console_ports",
    "power_ports",
    "power_outlets",
    "power_panels",
    "power_feeds",
    "vrfs",
    "asns",
    "fhrp_groups",
    "circuits",
    "clusters",
    "virtual_machines",
    "custom_fields",
]

for name in gap_objects:
    result = inventory[name]

    if result["available"]:
        print(
            f"{name:<20}: "
            f"{result['count']}"
        )


# ---------------------------------------------------------
# Audit document
# ---------------------------------------------------------

audit = {
    "generated_at_utc":
        datetime.now(timezone.utc).isoformat(),

    "netbox": {
        "url": NETBOX_URL,
        "version": status.get("netbox-version"),
        "full_version":
            status.get("netbox-full-version"),
    },

    "mode": "READ-ONLY",

    "baseline_checks": checks,

    "rack_role_distribution":
        dict(rack_roles),

    "device_role_distribution":
        dict(device_roles),

    "rack_location_distribution":
        dict(location_racks),

    "counts": {
        name: result["count"]
        for name, result in inventory.items()
    },

    "endpoint_availability": {
        name: result["available"]
        for name, result in inventory.items()
    },

    "validation": (
        "PASS"
        if not failed
        else "FAIL"
    ),

    "failed_checks": failed,
}


OUTPUT_FILE.parent.mkdir(
    parents=True,
    exist_ok=True,
)

with OUTPUT_FILE.open(
    "w",
    encoding="utf-8",
) as handle:
    json.dump(
        audit,
        handle,
        indent=2,
    )


print("\n[4] RACK DISTRIBUTION")

for role, count in sorted(
    rack_roles.items()
):
    print(f"{role:<24}: {count}")


print("\n[5] LOCATION DISTRIBUTION")

for location, count in sorted(
    location_racks.items()
):
    print(f"{location:<24}: {count}")


print("\n" + "=" * 78)

if failed:
    print("CURRENT STATE AUDIT: FAIL")

    for check in failed:
        print(f"- {check}")

    print("=" * 78)
    sys.exit(1)

print("CURRENT STATE AUDIT: PASS")
print(f"Evidence: {OUTPUT_FILE}")
print("NO CHANGES MADE TO NETBOX")
print("=" * 78)
