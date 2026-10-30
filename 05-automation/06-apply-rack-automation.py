import os
import re
import sys
from pathlib import Path

import requests
import yaml
from dotenv import load_dotenv


BASE_DIR = Path(__file__).resolve().parent
CONFIG_FILE = BASE_DIR / "config" / "topology.yaml"

load_dotenv(BASE_DIR.parent / ".env", override=True)

NETBOX_URL = os.getenv("NETBOX_URL", "").strip().rstrip("/")
NETBOX_TOKEN = os.getenv("NETBOX_TOKEN", "").strip()


def abort(message):
    print(f"\nERROR: {message}")
    sys.exit(1)


if not NETBOX_URL:
    abort("NETBOX_URL is missing.")

if not NETBOX_TOKEN:
    abort("NETBOX_TOKEN is missing.")

if not CONFIG_FILE.exists():
    abort(f"Topology configuration not found: {CONFIG_FILE}")


with CONFIG_FILE.open("r", encoding="utf-8") as handle:
    config = yaml.safe_load(handle)


session = requests.Session()
session.headers.update({
    "Authorization": f"Bearer {NETBOX_TOKEN}",
    "Accept": "application/json",
    "Content-Type": "application/json",
})


def api_get_all(path):
    url = f"{NETBOX_URL}{path}"
    objects = []

    while url:
        response = session.get(url, timeout=30)

        if response.status_code != 200:
            print(response.text[:1500])
            abort(
                f"GET {url} returned HTTP "
                f"{response.status_code}"
            )

        data = response.json()
        objects.extend(data.get("results", []))
        url = data.get("next")

    return objects


def api_post(path, payload):
    response = session.post(
        f"{NETBOX_URL}{path}",
        json=payload,
        timeout=30,
    )

    if response.status_code != 201:
        print("\nPOST PAYLOAD:")
        print(payload)
        print("\nRESPONSE:")
        print(response.text[:3000])

        abort(
            f"POST {path} returned HTTP "
            f"{response.status_code}"
        )

    return response.json()


def api_patch(path, payload):
    response = session.patch(
        f"{NETBOX_URL}{path}",
        json=payload,
        timeout=30,
    )

    if response.status_code != 200:
        print("\nPATCH PAYLOAD:")
        print(payload)
        print("\nRESPONSE:")
        print(response.text[:3000])

        abort(
            f"PATCH {path} returned HTTP "
            f"{response.status_code}"
        )

    return response.json()


def find_unique(items, field, value, label):
    matches = [
        item
        for item in items
        if item.get(field) == value
    ]

    if len(matches) != 1:
        abort(
            f"Expected exactly one {label} "
            f"'{value}', found {len(matches)}"
        )

    return matches[0]


def slugify(value):
    value = value.strip().lower()
    value = re.sub(r"[^a-z0-9]+", "-", value)
    return value.strip("-")


def nested_name(obj, field):
    value = obj.get(field)

    if isinstance(value, dict):
        return (
            value.get("name")
            or value.get("model")
            or value.get("display")
        )

    return value


def role_for_position(position):
    if 1 <= position <= 2:
        return "Network"

    if 3 <= position <= 7:
        return "Compute"

    if 8 <= position <= 9:
        return "Storage"

    if position == 10:
        return "Reserved"

    abort(f"Unsupported rack position: {position}")


print("=" * 78)
print("NETBOX SCALABLE RACK AUTOMATION DEPLOYMENT")
print("=" * 78)

print("\nMODE: APPLY")
print("Operations allowed: GET / POST / PATCH")
print("DELETE operations: DISABLED")


# ----------------------------------------------------------------------
# Configuration
# ----------------------------------------------------------------------

data_halls = config["data_halls"]
rack_design = config["rack_design"]
naming = config["naming"]

racks_per_row = rack_design["racks_per_row"]
rack_type_name = rack_design["rack_type"]

row_format = naming["row_format"]
rack_format = naming["rack_format"]

migration_config = config.get(
    "brownfield_migration",
    {}
)

migration_racks = migration_config.get(
    "racks",
    []
)


# ----------------------------------------------------------------------
# Initial discovery
# ----------------------------------------------------------------------

print("\n[1] DISCOVER CURRENT NETBOX STATE")

sites = api_get_all("/api/dcim/sites/")
locations = api_get_all("/api/dcim/locations/")
rack_groups = api_get_all("/api/dcim/rack-groups/")
rack_roles = api_get_all("/api/dcim/rack-roles/")
rack_types = api_get_all("/api/dcim/rack-types/")
racks = api_get_all("/api/dcim/racks/")
devices_before = api_get_all("/api/dcim/devices/")
ips_before = api_get_all("/api/ipam/ip-addresses/")

site = find_unique(
    sites,
    "name",
    config["site"]["name"],
    "site",
)

hall_by_name = {
    location["name"]: location
    for location in locations
}

role_by_name = {
    role["name"]: role
    for role in rack_roles
}

rack_type = find_unique(
    rack_types,
    "model",
    rack_type_name,
    "rack type",
)

print(f"Current Rack Groups : {len(rack_groups)}")
print(f"Current Racks       : {len(racks)}")
print(f"Current Devices     : {len(devices_before)}")
print(f"Current IPs         : {len(ips_before)}")


# ----------------------------------------------------------------------
# Safety validation
# ----------------------------------------------------------------------

print("\n[2] SAFETY PREFLIGHT")

required_halls = {
    "Data Hall A",
    "Data Hall B",
}

required_roles = {
    "Network",
    "Compute",
    "Storage",
    "Reserved",
    "General Infrastructure",
}

if not required_halls.issubset(hall_by_name):
    abort("Required data halls are missing.")

if not required_roles.issubset(role_by_name):
    abort("Required rack roles are missing.")

if len(devices_before) != 7:
    abort(
        f"Expected 7 existing devices before deployment, "
        f"found {len(devices_before)}"
    )

if len(ips_before) != 7:
    abort(
        f"Expected 7 existing IP addresses before deployment, "
        f"found {len(ips_before)}"
    )

print("PASS: Data halls")
print("PASS: Rack roles")
print("PASS: Rack type")
print("PASS: Existing 7 devices")
print("PASS: Existing 7 IP addresses")


# ----------------------------------------------------------------------
# Build desired topology
# ----------------------------------------------------------------------

desired_rows = []

for hall in data_halls:
    for row_number in range(1, hall["rows"] + 1):

        row_name = row_format.format(
            hall=hall["code"],
            row=row_number,
        )

        desired_rows.append({
            "name": row_name,
            "hall": hall["name"],
        })


desired_racks = []

for hall in data_halls:
    hall_code = hall["code"]

    for row_number in range(1, hall["rows"] + 1):

        row_name = row_format.format(
            hall=hall_code,
            row=row_number,
        )

        for rack_number in range(
            1,
            racks_per_row + 1
        ):

            rack_name = rack_format.format(
                hall=hall_code,
                row=row_number,
                rack=rack_number,
            )

            desired_racks.append({
                "name": rack_name,
                "hall": hall["name"],
                "row": row_name,
                "position": rack_number,
                "role": role_for_position(
                    rack_number
                ),
            })


if len(desired_rows) != 20:
    abort(
        f"Expected 20 rows, "
        f"calculated {len(desired_rows)}"
    )

if len(desired_racks) != 200:
    abort(
        f"Expected 200 racks, "
        f"calculated {len(desired_racks)}"
    )

print("\nDesired topology:")
print(f"Rows  : {len(desired_rows)}")
print(f"Racks : {len(desired_racks)}")


# ----------------------------------------------------------------------
# Create missing Rack Groups
# ----------------------------------------------------------------------

print("\n[3] CREATE / REUSE RACK GROUPS")

rack_groups = api_get_all(
    "/api/dcim/rack-groups/"
)

group_by_name = {
    group["name"]: group
    for group in rack_groups
}

groups_created = 0
groups_reused = 0

for row in desired_rows:

    row_name = row["name"]
    hall_name = row["hall"]

    if row_name in group_by_name:
        print(f"REUSE  {row_name}")
        groups_reused += 1
        continue

    location = hall_by_name[hall_name]

    payload = {
        "name": row_name,
        "slug": slugify(row_name),
        "site": site["id"],
        "location": location["id"],
        "description": (
            f"Automated rack row in {hall_name} "
            f"for the simulated DUB-SOUTH "
            f"private data centre."
        ),
    }

    created = api_post(
        "/api/dcim/rack-groups/",
        payload,
    )

    group_by_name[row_name] = created

    groups_created += 1

    print(
        f"CREATE {row_name} "
        f"(ID={created['id']})"
    )


print()
print(f"Rack Groups created : {groups_created}")
print(f"Rack Groups reused  : {groups_reused}")


# ----------------------------------------------------------------------
# Brownfield migrations
# ----------------------------------------------------------------------

print("\n[4] MIGRATE BROWNFIELD RACKS")

racks = api_get_all("/api/dcim/racks/")

rack_by_name = {
    rack["name"]: rack
    for rack in racks
}

migrations_applied = 0
migrations_reused = 0

for migration in migration_racks:

    source_name = migration["current_name"]
    target_name = migration["target_name"]
    target_role = migration["target_role"]
    target_row = migration["target_row"]

    # Already migrated
    if target_name in rack_by_name:

        print(
            f"REUSE  migration target "
            f"{target_name}"
        )

        migrations_reused += 1
        continue

    if source_name not in rack_by_name:
        abort(
            f"Migration source missing: "
            f"{source_name}"
        )

    source = rack_by_name[source_name]

    target_group = group_by_name[target_row]
    target_role_obj = role_by_name[target_role]

    payload = {
        "name": target_name,
        "group": target_group["id"],
        "role": target_role_obj["id"],
        "rack_type": rack_type["id"],
        "airflow": "front-to-rear",
    }

    updated = api_patch(
        f"/api/dcim/racks/{source['id']}/",
        payload,
    )

    del rack_by_name[source_name]

    rack_by_name[target_name] = updated

    migrations_applied += 1

    print(
        f"MIGRATE {source_name} "
        f"-> {target_name}"
    )


print()
print(
    f"Migrations applied : "
    f"{migrations_applied}"
)
print(
    f"Migrations reused  : "
    f"{migrations_reused}"
)


# ----------------------------------------------------------------------
# Create / reuse all racks
# ----------------------------------------------------------------------

print("\n[5] CREATE / REUSE RACKS")

# Refresh after migrations
racks = api_get_all("/api/dcim/racks/")

rack_by_name = {
    rack["name"]: rack
    for rack in racks
}

racks_created = 0
racks_reused = 0

for index, desired in enumerate(
    desired_racks,
    start=1,
):

    name = desired["name"]

    if name in rack_by_name:

        rack = rack_by_name[name]

        expected_group = desired["row"]
        expected_role = desired["role"]

        actual_group = nested_name(
            rack,
            "group",
        )

        actual_role = nested_name(
            rack,
            "role",
        )

        # Normalize existing target racks if needed
        if (
            actual_group != expected_group
            or actual_role != expected_role
        ):

            target_group = group_by_name[
                expected_group
            ]

            target_role = role_by_name[
                expected_role
            ]

            payload = {
                "group": target_group["id"],
                "role": target_role["id"],
                "rack_type": rack_type["id"],
                "airflow": "front-to-rear",
            }

            updated = api_patch(
                f"/api/dcim/racks/"
                f"{rack['id']}/",
                payload,
            )

            rack_by_name[name] = updated

            print(
                f"NORMALIZE {name}"
                f" -> {expected_role}"
            )

        else:
            print(f"REUSE     {name}")

        racks_reused += 1
        continue

    location = hall_by_name[
        desired["hall"]
    ]

    group = group_by_name[
        desired["row"]
    ]

    role = role_by_name[
        desired["role"]
    ]

    payload = {
        "site": site["id"],
        "location": location["id"],
        "group": group["id"],
        "name": name,
        "status": "active",
        "role": role["id"],
        "rack_type": rack_type["id"],
        "airflow": "front-to-rear",
        "description": (
            f"{desired['role']} rack "
            f"created automatically for "
            f"the simulated DUB-SOUTH "
            f"AWS-inspired private cloud."
        ),
    }

    created = api_post(
        "/api/dcim/racks/",
        payload,
    )

    rack_by_name[name] = created

    racks_created += 1

    print(
        f"CREATE    {name}"
        f" [{index}/200]"
        f" | {desired['role']}"
    )


# ----------------------------------------------------------------------
# Final validation
# ----------------------------------------------------------------------

print("\n[6] FINAL VALIDATION")

final_groups = api_get_all(
    "/api/dcim/rack-groups/"
)

final_racks = api_get_all(
    "/api/dcim/racks/"
)

final_devices = api_get_all(
    "/api/dcim/devices/"
)

final_ips = api_get_all(
    "/api/ipam/ip-addresses/"
)


target_names = {
    rack["name"]
    for rack in desired_racks
}

actual_target_racks = [
    rack
    for rack in final_racks
    if rack["name"] in target_names
]


role_counts = {
    "Network": 0,
    "Compute": 0,
    "Storage": 0,
    "Reserved": 0,
}

for rack in actual_target_racks:
    role = nested_name(
        rack,
        "role",
    )

    if role in role_counts:
        role_counts[role] += 1


checks = [
    (
        len(final_groups) == 20,
        f"Rack Groups == 20 "
        f"(actual {len(final_groups)})"
    ),
    (
        len(actual_target_racks) == 200,
        f"Target Racks == 200 "
        f"(actual {len(actual_target_racks)})"
    ),
    (
        role_counts["Network"] == 40,
        f"Network racks == 40 "
        f"(actual {role_counts['Network']})"
    ),
    (
        role_counts["Compute"] == 100,
        f"Compute racks == 100 "
        f"(actual {role_counts['Compute']})"
    ),
    (
        role_counts["Storage"] == 40,
        f"Storage racks == 40 "
        f"(actual {role_counts['Storage']})"
    ),
    (
        role_counts["Reserved"] == 20,
        f"Reserved racks == 20 "
        f"(actual {role_counts['Reserved']})"
    ),
    (
        len(final_devices) == 7,
        f"Existing devices preserved == 7 "
        f"(actual {len(final_devices)})"
    ),
    (
        len(final_ips) == 7,
        f"Existing IPs preserved == 7 "
        f"(actual {len(final_ips)})"
    ),
]


failures = []

for passed, description in checks:

    if passed:
        print(f"PASS: {description}")
    else:
        print(f"FAIL: {description}")
        failures.append(description)


print("\nDeployment summary:")
print(
    f"Rack Groups created : "
    f"{groups_created}"
)
print(
    f"Rack Groups reused  : "
    f"{groups_reused}"
)
print(
    f"Migrations applied  : "
    f"{migrations_applied}"
)
print(
    f"Racks created       : "
    f"{racks_created}"
)
print(
    f"Racks reused        : "
    f"{racks_reused}"
)


if failures:

    print("\n" + "=" * 78)
    print("DEPLOYMENT RESULT: FAIL")

    for failure in failures:
        print(f"- {failure}")

    print("=" * 78)

    sys.exit(1)


print("\n" + "=" * 78)
print("DEPLOYMENT RESULT: PASS")
print()
print("Final topology:")
print("  Locations     : 2")
print("  Rack Groups   : 20")
print("  Racks         : 200")
print("  Network       : 40")
print("  Compute       : 100")
print("  Storage       : 40")
print("  Reserved      : 20")
print("  Devices kept  : 7")
print("  IPs kept      : 7")
print()
print("No DELETE operations were performed.")
print("=" * 78)
