import os
import sys
import requests
from dotenv import load_dotenv

load_dotenv(override=True)

NETBOX_URL = os.getenv("NETBOX_URL", "").strip().rstrip("/")
NETBOX_TOKEN = os.getenv("NETBOX_TOKEN", "").strip()

if not NETBOX_URL or not NETBOX_TOKEN:
    print("ERROR: Missing NETBOX_URL or NETBOX_TOKEN")
    sys.exit(1)

session = requests.Session()
session.headers.update({
    "Authorization": f"Bearer {NETBOX_TOKEN}",
    "Accept": "application/json",
    "Content-Type": "application/json",
})


def get_all(path):
    url = f"{NETBOX_URL}{path}"
    results = []

    while url:
        response = session.get(url, timeout=20)
        response.raise_for_status()

        data = response.json()
        results.extend(data.get("results", []))
        url = data.get("next")

    return results


def find_unique(items, field, value, label):
    matches = [
        item for item in items
        if item.get(field) == value
    ]

    if len(matches) != 1:
        print(
            f"ERROR: Expected one {label} '{value}', "
            f"found {len(matches)}"
        )
        sys.exit(1)

    return matches[0]


print("=" * 72)
print("NETBOX CANARY RACK AUTOMATION")
print("=" * 72)

TARGET_RACK = "DUB-A01-R02"

sites = get_all("/api/dcim/sites/")
locations = get_all("/api/dcim/locations/")
groups = get_all("/api/dcim/rack-groups/")
roles = get_all("/api/dcim/rack-roles/")
rack_types = get_all("/api/dcim/rack-types/")
racks = get_all("/api/dcim/racks/")

site = find_unique(
    sites,
    "name",
    "Dublin Private Data Centre",
    "site",
)

location = find_unique(
    locations,
    "name",
    "Data Hall A",
    "location",
)

group = find_unique(
    groups,
    "name",
    "Row A01",
    "rack group",
)

role = find_unique(
    roles,
    "name",
    "Network",
    "rack role",
)

rack_type = find_unique(
    rack_types,
    "model",
    "Standard 42U 19-inch",
    "rack type",
)

existing = [
    rack for rack in racks
    if rack.get("name") == TARGET_RACK
]

print("\n[1] DISCOVERY")
print(f"Site ID      : {site['id']}")
print(f"Location ID  : {location['id']}")
print(f"Group ID     : {group['id']}")
print(f"Role ID      : {role['id']}")
print(f"Rack Type ID : {rack_type['id']}")

if existing:
    rack = existing[0]

    print("\n[2] CREATE")
    print(f"REUSE: {TARGET_RACK} already exists")
    print(f"Rack ID: {rack['id']}")

else:
    print("\n[2] CREATE")

    payload = {
        "site": site["id"],
        "location": location["id"],
        "group": group["id"],
        "name": TARGET_RACK,
        "status": "active",
        "role": role["id"],
        "rack_type": rack_type["id"],
        "airflow": "front-to-rear",
        "description": (
            "Network rack created automatically as the "
            "canary deployment for the scalable DUB-SOUTH lab."
        ),
    }

    response = session.post(
        f"{NETBOX_URL}/api/dcim/racks/",
        json=payload,
        timeout=20,
    )

    print(f"HTTP Status: {response.status_code}")

    if response.status_code != 201:
        print("CREATE: FAIL")
        print(response.text)
        sys.exit(1)

    rack = response.json()

    print(f"Created rack ID: {rack['id']}")
    print("CREATE: PASS")


print("\n[3] VERIFY")

response = session.get(
    f"{NETBOX_URL}/api/dcim/racks/{rack['id']}/",
    timeout=20,
)

print(f"HTTP Status: {response.status_code}")

response.raise_for_status()

verified = response.json()


def nested_name(field):
    value = verified.get(field)

    if isinstance(value, dict):
        return (
            value.get("name")
            or value.get("model")
            or value.get("display")
        )

    return value


checks = {
    "name": (
        verified.get("name"),
        TARGET_RACK,
    ),
    "location": (
        nested_name("location"),
        "Data Hall A",
    ),
    "group": (
        nested_name("group"),
        "Row A01",
    ),
    "role": (
        nested_name("role"),
        "Network",
    ),
    "rack_type": (
        nested_name("rack_type"),
        "Standard 42U 19-inch",
    ),
}

failures = []

for field, (actual, expected) in checks.items():
    if actual == expected:
        print(f"PASS: {field} = {actual}")
    else:
        print(
            f"FAIL: {field}: expected "
            f"{expected}, found {actual}"
        )
        failures.append(field)

if failures:
    print("\nCANARY RESULT: FAIL")
    sys.exit(1)

print("\n" + "=" * 72)
print("CANARY RESULT: PASS")
print(f"Rack: {TARGET_RACK}")
print("NetBox automated rack creation is operational.")
print("=" * 72)
