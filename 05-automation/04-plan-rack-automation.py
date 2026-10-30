import os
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
    print(f"ERROR: {message}")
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
})


def get_all(path):
    url = f"{NETBOX_URL}{path}"
    objects = []

    while url:
        response = session.get(url, timeout=30)

        if response.status_code != 200:
            print(response.text[:1000])
            abort(
                f"GET {url} returned HTTP "
                f"{response.status_code}"
            )

        data = response.json()
        objects.extend(data.get("results", []))
        url = data.get("next")

    return objects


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
print("NETBOX RACK AUTOMATION DRY-RUN PLAN")
print("=" * 78)

print("\nMODE: READ-ONLY")
print("No POST / PATCH / PUT / DELETE operations are performed.")


# ----------------------------------------------------------------------
# Read source-of-truth configuration
# ----------------------------------------------------------------------

data_halls = config["data_halls"]
rack_design = config["rack_design"]
naming = config["naming"]

racks_per_row = rack_design["racks_per_row"]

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
# Read current NetBox state
# ----------------------------------------------------------------------

print("\n[1] DISCOVER CURRENT NETBOX STATE")

sites = get_all("/api/dcim/sites/")
locations = get_all("/api/dcim/locations/")
rack_groups = get_all("/api/dcim/rack-groups/")
rack_roles = get_all("/api/dcim/rack-roles/")
rack_types = get_all("/api/dcim/rack-types/")
racks = get_all("/api/dcim/racks/")

print(f"Sites discovered       : {len(sites)}")
print(f"Locations discovered   : {len(locations)}")
print(f"Rack Groups discovered : {len(rack_groups)}")
print(f"Rack Roles discovered  : {len(rack_roles)}")
print(f"Rack Types discovered  : {len(rack_types)}")
print(f"Racks discovered       : {len(racks)}")


# ----------------------------------------------------------------------
# Generate desired row inventory
# ----------------------------------------------------------------------

print("\n[2] CALCULATE DESIRED ROW STATE")

desired_rows = []

for hall in data_halls:
    hall_code = hall["code"]

    for row_number in range(1, hall["rows"] + 1):
        row_name = row_format.format(
            hall=hall_code,
            row=row_number,
        )

        desired_rows.append({
            "name": row_name,
            "hall": hall["name"],
            "hall_code": hall_code,
            "row_number": row_number,
        })


existing_group_names = {
    item["name"]
    for item in rack_groups
}

rows_to_reuse = [
    row
    for row in desired_rows
    if row["name"] in existing_group_names
]

rows_to_create = [
    row
    for row in desired_rows
    if row["name"] not in existing_group_names
]

print(f"Desired rows : {len(desired_rows)}")
print(f"Reuse rows   : {len(rows_to_reuse)}")
print(f"Create rows  : {len(rows_to_create)}")

print("\nRows to create:")

for row in rows_to_create:
    print(
        f"  CREATE {row['name']} "
        f"-> {row['hall']}"
    )


# ----------------------------------------------------------------------
# Generate desired rack inventory
# ----------------------------------------------------------------------

print("\n[3] CALCULATE DESIRED RACK STATE")

desired_racks = []

for hall in data_halls:
    hall_code = hall["code"]

    for row_number in range(1, hall["rows"] + 1):
        row_name = row_format.format(
            hall=hall_code,
            row=row_number,
        )

        for rack_number in range(1, racks_per_row + 1):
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
                "role": role_for_position(rack_number),
            })


role_totals = {}

for rack in desired_racks:
    role = rack["role"]
    role_totals[role] = role_totals.get(role, 0) + 1


print(f"Desired racks : {len(desired_racks)}")

for role in [
    "Network",
    "Compute",
    "Storage",
    "Reserved",
]:
    print(
        f"{role:<10}: "
        f"{role_totals.get(role, 0)}"
    )


# ----------------------------------------------------------------------
# Brownfield migration validation
# ----------------------------------------------------------------------

print("\n[4] BROWNFIELD MIGRATION PLAN")

current_racks_by_name = {
    rack["name"]: rack
    for rack in racks
}

migration_targets = set()
migration_sources = set()

migration_errors = []

for item in migration_racks:
    source = item["current_name"]
    target = item["target_name"]
    target_role = item["target_role"]
    target_row = item["target_row"]

    migration_sources.add(source)
    migration_targets.add(target)

    if source not in current_racks_by_name:
        migration_errors.append(
            f"Migration source does not exist: {source}"
        )

    target_conflict = (
        target in current_racks_by_name
        and target != source
    )

    if target_conflict:
        migration_errors.append(
            f"Migration target already exists: {target}"
        )

    print(
        f"  MIGRATE {source}"
        f" -> {target}"
        f" | row={target_row}"
        f" | target_role={target_role}"
    )


desired_rack_names = {
    rack["name"]
    for rack in desired_racks
}

for target in migration_targets:
    if target not in desired_rack_names:
        migration_errors.append(
            f"Migration target is not part "
            f"of desired topology: {target}"
        )


if migration_errors:
    print("\nMigration validation: FAIL")

    for error in migration_errors:
        print(f"  - {error}")

    sys.exit(1)

print("Migration validation: PASS")


# ----------------------------------------------------------------------
# Calculate creates / reuses
# ----------------------------------------------------------------------

print("\n[5] RACK CREATION PLAN")

existing_target_names = (
    set(current_racks_by_name.keys())
    - migration_sources
)

rack_create_plan = []

rack_reuse_plan = []

for rack in desired_racks:
    name = rack["name"]

    if name in migration_targets:
        rack_reuse_plan.append(rack)
        continue

    if name in existing_target_names:
        rack_reuse_plan.append(rack)
        continue

    rack_create_plan.append(rack)


print(
    f"Brownfield racks to migrate : "
    f"{len(migration_racks)}"
)

print(
    f"Existing target racks reuse : "
    f"{len(rack_reuse_plan)}"
)

print(
    f"New racks to create         : "
    f"{len(rack_create_plan)}"
)

print(
    f"Final expected rack count   : "
    f"{len(desired_racks)}"
)


# ----------------------------------------------------------------------
# Preview sample creates
# ----------------------------------------------------------------------

print("\n[6] SAMPLE CREATE PLAN")

preview_count = 15

for rack in rack_create_plan[:preview_count]:
    print(
        f"  CREATE {rack['name']}"
        f" | {rack['hall']}"
        f" | {rack['row']}"
        f" | {rack['role']}"
    )

remaining = (
    len(rack_create_plan)
    - min(preview_count, len(rack_create_plan))
)

if remaining > 0:
    print(
        f"  ... plus {remaining} "
        f"additional rack creates"
    )


# ----------------------------------------------------------------------
# Safety checks
# ----------------------------------------------------------------------

print("\n[7] SAFETY CHECKS")

expected_rows = 20
expected_racks = 200
expected_migrations = 2
expected_creates = expected_racks - len(rack_reuse_plan)

checks = [
    (
        len(desired_rows) == expected_rows,
        f"Desired rows == {expected_rows}",
    ),
    (
        len(desired_racks) == expected_racks,
        f"Desired racks == {expected_racks}",
    ),
    (
        len(migration_racks) == expected_migrations,
        f"Brownfield migrations == {expected_migrations}",
    ),
    (
        len(rack_create_plan) == expected_creates,
        f"New rack creates == {expected_creates}",
    ),
]


safety_failures = []

for passed, description in checks:
    if passed:
        print(f"PASS: {description}")
    else:
        print(f"FAIL: {description}")
        safety_failures.append(description)


if safety_failures:
    print("\nDRY-RUN RESULT: FAIL")
    print("No changes were made.")
    sys.exit(1)


# ----------------------------------------------------------------------
# Final result
# ----------------------------------------------------------------------

print("\n" + "=" * 78)
print("DRY-RUN RESULT: PASS")
print()
print("Planned actions:")
print(f"  Rack Groups CREATE : {len(rows_to_create)}")
print(f"  Rack Groups REUSE  : {len(rows_to_reuse)}")
print(f"  Rack migrations    : {len(migration_racks)}")
print(f"  Rack CREATE        : {len(rack_create_plan)}")
print()
print("Expected final state:")
print(f"  Locations          : {len(data_halls)}")
print(f"  Rack Groups        : {len(desired_rows)}")
print(f"  Racks              : {len(desired_racks)}")
print()
print("NO CHANGES MADE")
print("=" * 78)


