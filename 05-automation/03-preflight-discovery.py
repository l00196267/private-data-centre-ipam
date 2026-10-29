import os
import sys
import requests
from dotenv import load_dotenv

load_dotenv(override=True)

NETBOX_URL = os.getenv("NETBOX_URL", "").strip().rstrip("/")
NETBOX_TOKEN = os.getenv("NETBOX_TOKEN", "").strip()

if not NETBOX_URL:
    print("ERROR: NETBOX_URL is missing from .env")
    sys.exit(1)

if not NETBOX_TOKEN:
    print("ERROR: NETBOX_TOKEN is missing from .env")
    sys.exit(1)

session = requests.Session()
session.headers.update({
    "Authorization": f"Bearer {NETBOX_TOKEN}",
    "Accept": "application/json",
})

errors = []


def fail(message):
    errors.append(message)
    print(f"FAIL: {message}")


def pass_item(message):
    print(f"PASS: {message}")


def get_json(path, params=None):
    url = f"{NETBOX_URL}{path}"

    response = session.get(
        url,
        params=params,
        timeout=20,
    )

    if response.status_code != 200:
        print(f"ERROR: GET {path} returned HTTP {response.status_code}")
        print(response.text[:1000])
        sys.exit(1)

    return response.json()


def get_all(path):
    url = f"{NETBOX_URL}{path}"
    results = []

    while url:
        response = session.get(
            url,
            timeout=20,
        )

        if response.status_code != 200:
            print(
                f"ERROR: GET {url} returned "
                f"HTTP {response.status_code}"
            )
            print(response.text[:1000])
            sys.exit(1)

        data = response.json()

        results.extend(data.get("results", []))
        url = data.get("next")

    return results


def find_exact(items, field, value):
    return [
        item
        for item in items
        if item.get(field) == value
    ]


def validate_unique(items, field, value, label):
    matches = find_exact(items, field, value)

    if len(matches) == 1:
        obj = matches[0]
        pass_item(
            f"{label}: {value} "
            f"(ID={obj.get('id')})"
        )
        return obj

    if len(matches) == 0:
        fail(f"{label} not found: {value}")
        return None

    fail(
        f"{label} is not unique: "
        f"{value} ({len(matches)} matches)"
    )
    return None


def nested_name(obj, field):
    value = obj.get(field)

    if isinstance(value, dict):
        return (
            value.get("name")
            or value.get("model")
            or value.get("display")
        )

    return value


print("=" * 78)
print("NETBOX BROWNFIELD PREFLIGHT DISCOVERY")
print("=" * 78)

print("\nMODE: READ-ONLY")
print("Allowed HTTP operation: GET")
print("No POST / PATCH / PUT / DELETE operations are performed.")

# ---------------------------------------------------------------------
# API health
# ---------------------------------------------------------------------

print("\n[1] API HEALTH")

status = get_json("/api/status/")

pass_item(
    f"NetBox API reachable - "
    f"version {status.get('netbox-version')}"
)

# ---------------------------------------------------------------------
# Discover current NetBox objects
# ---------------------------------------------------------------------

print("\n[2] ORGANISATION")

regions = get_all("/api/dcim/regions/")
site_groups = get_all("/api/dcim/site-groups/")
sites = get_all("/api/dcim/sites/")
locations = get_all("/api/dcim/locations/")

region = validate_unique(
    regions,
    "name",
    "Ireland",
    "Region",
)

site_group = validate_unique(
    site_groups,
    "name",
    "DUB-SOUTH",
    "Site Group",
)

site = validate_unique(
    sites,
    "name",
    "Dublin Private Data Centre",
    "Site",
)

hall_a = validate_unique(
    locations,
    "name",
    "Data Hall A",
    "Location",
)

hall_b = validate_unique(
    locations,
    "name",
    "Data Hall B",
    "Location",
)

if site:
    actual_region = nested_name(site, "region")
    actual_group = nested_name(site, "group")

    if actual_region == "Ireland":
        pass_item("Site region assignment: Ireland")
    else:
        fail(
            "Site region mismatch: "
            f"expected Ireland, found {actual_region}"
        )

    if actual_group == "DUB-SOUTH":
        pass_item("Site group assignment: DUB-SOUTH")
    else:
        fail(
            "Site group mismatch: "
            f"expected DUB-SOUTH, found {actual_group}"
        )

# ---------------------------------------------------------------------
# Rack model
# ---------------------------------------------------------------------

print("\n[3] RACK MODEL")

rack_groups = get_all("/api/dcim/rack-groups/")
rack_roles = get_all("/api/dcim/rack-roles/")
rack_types = get_all("/api/dcim/rack-types/")
racks = get_all("/api/dcim/racks/")

expected_groups = [
    "Row A01",
    "Row A02",
    "Row B01",
    "Row B02",
]

for name in expected_groups:
    validate_unique(
        rack_groups,
        "name",
        name,
        "Rack Group",
    )

expected_roles = [
    "General Infrastructure",
    "Network",
    "Compute",
    "Storage",
    "Reserved",
]

for name in expected_roles:
    validate_unique(
        rack_roles,
        "name",
        name,
        "Rack Role",
    )

rack_type = validate_unique(
    rack_types,
    "model",
    "Standard 42U 19-inch",
    "Rack Type",
)

rack_a01 = validate_unique(
    racks,
    "name",
    "DUB-A01",
    "Existing Rack",
)

rack_a02 = validate_unique(
    racks,
    "name",
    "DUB-A02",
    "Existing Rack",
)

# ---------------------------------------------------------------------
# Validate existing racks
# ---------------------------------------------------------------------

print("\n[4] EXISTING RACK VALIDATION")

expected_rack_state = {
    "DUB-A01": {
        "location": "Data Hall A",
        "group": "Row A01",
        "role": "General Infrastructure",
        "rack_type": "Standard 42U 19-inch",
    },
    "DUB-A02": {
        "location": "Data Hall A",
        "group": "Row A01",
        "role": "General Infrastructure",
        "rack_type": "Standard 42U 19-inch",
    },
}

for rack in [rack_a01, rack_a02]:
    if not rack:
        continue

    expected = expected_rack_state[rack["name"]]

    actual_location = nested_name(rack, "location")
    actual_group = nested_name(rack, "group")
    actual_role = nested_name(rack, "role")
    actual_type = nested_name(rack, "rack_type")

    checks = {
        "location": actual_location,
        "group": actual_group,
        "role": actual_role,
        "rack_type": actual_type,
    }

    for field, actual in checks.items():
        wanted = expected[field]

        if actual == wanted:
            pass_item(
                f"{rack['name']} {field}: {actual}"
            )
        else:
            fail(
                f"{rack['name']} {field}: "
                f"expected {wanted}, found {actual}"
            )

# ---------------------------------------------------------------------
# Devices
# ---------------------------------------------------------------------

print("\n[5] EXISTING DEVICES")

devices = get_all("/api/dcim/devices/")

expected_devices = [
    "dc-core-01",
    "dc-core-02",
    "hypervisor-01",
    "hypervisor-02",
    "hypervisor-03",
    "storage-01",
    "storage-02",
]

for name in expected_devices:
    validate_unique(
        devices,
        "name",
        name,
        "Device",
    )

if len(devices) == 7:
    pass_item("Existing device count: 7")
else:
    fail(
        f"Expected 7 devices, found {len(devices)}"
    )

# ---------------------------------------------------------------------
# IPAM
# ---------------------------------------------------------------------

print("\n[6] IPAM BASELINE")

ip_addresses = get_all("/api/ipam/ip-addresses/")
prefixes = get_all("/api/ipam/prefixes/")
vlans = get_all("/api/ipam/vlans/")

expected_ips = {
    "10.10.30.10/24",
    "10.10.30.11/24",
    "10.10.20.10/24",
    "10.10.20.11/24",
    "10.10.20.12/24",
    "10.10.10.20/24",
    "10.10.10.21/24",
}

actual_ips = {
    item.get("address")
    for item in ip_addresses
}

for address in sorted(expected_ips):
    if address in actual_ips:
        pass_item(f"IP address: {address}")
    else:
        fail(f"Expected IP address missing: {address}")

if len(ip_addresses) == 7:
    pass_item("IP address count: 7")
else:
    fail(
        f"Expected 7 IP addresses, "
        f"found {len(ip_addresses)}"
    )

if len(prefixes) == 18:
    pass_item("Prefix count: 18")
else:
    fail(
        f"Expected 18 prefixes, found {len(prefixes)}"
    )

if len(vlans) == 10:
    pass_item("VLAN count: 10")
else:
    fail(
        f"Expected 10 VLANs, found {len(vlans)}"
    )

# ---------------------------------------------------------------------
# Brownfield counts
# ---------------------------------------------------------------------

print("\n[7] BROWNFIELD BASELINE COUNTS")

print(f"Locations      : {len(locations)}")
print(f"Rack Groups    : {len(rack_groups)}")
print(f"Rack Roles     : {len(rack_roles)}")
print(f"Rack Types     : {len(rack_types)}")
print(f"Racks          : {len(racks)}")
print(f"Devices        : {len(devices)}")
print(f"IP Addresses   : {len(ip_addresses)}")
print(f"Prefixes       : {len(prefixes)}")
print(f"VLANs          : {len(vlans)}")

# ---------------------------------------------------------------------
# Future migration preview - NO WRITES
# ---------------------------------------------------------------------

print("\n[8] FUTURE BROWNFIELD MIGRATION PREVIEW")

print("Existing rack mapping:")
print("  DUB-A01 -> DUB-A01-R01")
print("  DUB-A02 -> DUB-A01-R02")
print()
print("This is a preview only.")
print("No rack names have been changed.")

# ---------------------------------------------------------------------
# Final result
# ---------------------------------------------------------------------

print("\n" + "=" * 78)

if errors:
    print("PREFLIGHT RESULT: FAIL")
    print(f"Validation errors: {len(errors)}")

    for error in errors:
        print(f"- {error}")

    print("NO CHANGES MADE")
    print("=" * 78)
    sys.exit(1)

print("PREFLIGHT RESULT: PASS")
print("Brownfield environment is ready for automation planning.")
print("NO CHANGES MADE")
print("=" * 78)
