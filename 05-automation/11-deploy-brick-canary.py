import argparse
import json
import os
import sys
from pathlib import Path

import requests
import yaml
from dotenv import load_dotenv


BASE_DIR = Path(__file__).resolve().parent
PROJECT_DIR = BASE_DIR.parent

CONFIG_FILE = (
    BASE_DIR
    / "config"
    / "brick-architecture.yaml"
)

PLAN_FILE = (
    PROJECT_DIR
    / "08-evidence"
    / "logs"
    / "brick-architecture-plan.json"
)

load_dotenv(
    PROJECT_DIR / ".env",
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


parser = argparse.ArgumentParser()

parser.add_argument(
    "--apply",
    action="store_true",
    help="Actually create the canary devices.",
)

args = parser.parse_args()


def abort(message):
    print()
    print(f"ERROR: {message}")
    sys.exit(1)


if not NETBOX_URL:
    abort("NETBOX_URL missing.")

if not NETBOX_TOKEN:
    abort("NETBOX_TOKEN missing.")

if not CONFIG_FILE.exists():
    abort(
        f"Missing configuration: "
        f"{CONFIG_FILE}"
    )

if not PLAN_FILE.exists():
    abort(
        f"Missing architecture plan: "
        f"{PLAN_FILE}"
    )


with CONFIG_FILE.open(
    "r",
    encoding="utf-8",
) as handle:
    config = yaml.safe_load(handle)


with PLAN_FILE.open(
    "r",
    encoding="utf-8",
) as handle:
    plan = json.load(handle)


architecture = config[
    "brick_architecture"
]

canary_name = architecture[
    "canary_brick"
]


session = requests.Session()

session.headers.update({
    "Authorization": (
        f"Bearer {NETBOX_TOKEN}"
    ),
    "Accept": "application/json",
    "Content-Type": "application/json",
})


def get_all(path):

    url = f"{NETBOX_URL}{path}"
    results = []

    while url:

        response = session.get(
            url,
            timeout=30,
        )

        if response.status_code != 200:

            print(
                response.text[:2000]
            )

            abort(
                f"GET {path} returned "
                f"HTTP {response.status_code}"
            )

        data = response.json()

        results.extend(
            data.get(
                "results",
                [],
            )
        )

        url = data.get("next")

    return results


def post(path, payload):

    response = session.post(
        f"{NETBOX_URL}{path}",
        json=payload,
        timeout=30,
    )

    if response.status_code != 201:

        print()
        print("FAILED PAYLOAD:")
        print(
            json.dumps(
                payload,
                indent=2,
            )
        )

        print()
        print("NETBOX RESPONSE:")
        print(
            response.text[:3000]
        )

        abort(
            f"POST {path} returned "
            f"HTTP {response.status_code}"
        )

    return response.json()


def nested_id(
    obj,
    field,
):

    value = obj.get(field)

    if isinstance(
        value,
        dict,
    ):
        return value.get("id")

    return value


def nested_name(
    obj,
    field,
):

    value = obj.get(field)

    if isinstance(
        value,
        dict,
    ):

        return (
            value.get("name")
            or value.get("model")
            or value.get("display")
        )

    return value


def choice_value(
    obj,
    field,
):

    value = obj.get(field)

    if isinstance(
        value,
        dict,
    ):
        return value.get("value")

    return value


def exactly_one(
    objects,
    description,
):

    if len(objects) != 1:

        abort(
            f"Expected exactly one "
            f"{description}; found "
            f"{len(objects)}"
        )

    return objects[0]


print("=" * 78)
print("BRK-B01 CANARY DEPLOYMENT")
print("=" * 78)

print()

if args.apply:
    print("MODE: APPLY")
    print("Operations: GET / POST")
else:
    print("MODE: DRY-RUN")
    print("Operations: GET only")

print("PATCH: DISABLED")
print("DELETE: DISABLED")


# ============================================================
# Find canary plan
# ============================================================

print()
print("[1] LOAD CANARY PLAN")


canary_matches = [
    brick
    for brick in plan["bricks"]
    if brick["name"] == canary_name
]


canary = exactly_one(
    canary_matches,
    f"canary Brick {canary_name}",
)


if canary["status"] != "CLEAN":

    abort(
        f"Architecture plan says "
        f"{canary_name} is "
        f"{canary['status']}"
    )


desired = (
    canary["spines"]
    + canary["tors"]
)


if len(
    canary["spines"]
) != 2:

    abort(
        "Canary must contain "
        "exactly 2 Spines."
    )


if len(
    canary["tors"]
) != 14:

    abort(
        "Canary must contain "
        "exactly 14 ToRs."
    )


if len(desired) != 16:

    abort(
        "Canary must contain "
        "exactly 16 devices."
    )


print(
    f"Canary        : "
    f"{canary_name}"
)

print(
    f"Spines        : "
    f"{len(canary['spines'])}"
)

print(
    f"ToRs          : "
    f"{len(canary['tors'])}"
)

print(
    f"Total devices : "
    f"{len(desired)}"
)


# ============================================================
# Current NetBox state
# ============================================================

print()
print("[2] CURRENT NETBOX STATE")


sites = get_all(
    "/api/dcim/sites/"
)

racks = get_all(
    "/api/dcim/racks/"
)

devices = get_all(
    "/api/dcim/devices/"
)

device_types = get_all(
    "/api/dcim/device-types/"
)

device_roles = get_all(
    "/api/dcim/device-roles/"
)

interfaces = get_all(
    "/api/dcim/interfaces/"
)

console_ports = get_all(
    "/api/dcim/console-ports/"
)

power_ports = get_all(
    "/api/dcim/power-ports/"
)

interface_templates = get_all(
    "/api/dcim/interface-templates/"
)

console_templates = get_all(
    "/api/dcim/console-port-templates/"
)

power_templates = get_all(
    "/api/dcim/power-port-templates/"
)

ip_addresses = get_all(
    "/api/ipam/ip-addresses/"
)

cables = get_all(
    "/api/dcim/cables/"
)


print(
    f"Racks          : "
    f"{len(racks)}"
)

print(
    f"Devices        : "
    f"{len(devices)}"
)

print(
    f"Interfaces     : "
    f"{len(interfaces)}"
)

print(
    f"Console Ports  : "
    f"{len(console_ports)}"
)

print(
    f"Power Ports    : "
    f"{len(power_ports)}"
)

print(
    f"IP Addresses   : "
    f"{len(ip_addresses)}"
)

print(
    f"Cables         : "
    f"{len(cables)}"
)


if len(racks) != 200:
    abort(
        f"Protected rack baseline "
        f"changed: {len(racks)}"
    )


if len(ip_addresses) != 7:
    abort(
        f"Protected IP baseline "
        f"changed: {len(ip_addresses)}"
    )


if len(cables) != 0:
    abort(
        "Unexpected cables exist before "
        "the cabling checkpoint."
    )


# ============================================================
# Protected brownfield devices
# ============================================================

print()
print("[3] PROTECTED BROWNFIELD INVENTORY")


protected_names = {
    "dc-core-01",
    "dc-core-02",
    "hypervisor-01",
    "hypervisor-02",
    "hypervisor-03",
    "storage-01",
    "storage-02",
}


desired_names = {
    item["name"]
    for item in desired
}


device_names = {
    item["name"]
    for item in devices
}


missing_protected = (
    protected_names
    - device_names
)


if missing_protected:

    abort(
        "Protected devices missing: "
        + ", ".join(
            sorted(
                missing_protected
            )
        )
    )


unexpected_devices = (
    device_names
    - protected_names
    - desired_names
)


if unexpected_devices:

    abort(
        "Unexpected devices found: "
        + ", ".join(
            sorted(
                unexpected_devices
            )
        )
    )


current_canary_names = (
    device_names
    & desired_names
)


print(
    "PASS: all 7 original "
    "brownfield devices exist"
)

print(
    f"Current canary devices: "
    f"{len(current_canary_names)}/16"
)


# ============================================================
# Reference objects
# ============================================================

print()
print("[4] REFERENCE OBJECT VALIDATION")


site = exactly_one(
    [
        item
        for item in sites
        if item["name"]
        == "Dublin Private Data Centre"
    ],
    "Dublin Private Data Centre site",
)


racks_by_name = {
    item["name"]: item
    for item in racks
}


types_by_model = {
    item["model"]: item
    for item in device_types
}


types_by_id = {
    item["id"]: item
    for item in device_types
}


roles_by_name = {
    item["name"]: item
    for item in device_roles
}


devices_by_name = {
    item["name"]: item
    for item in devices
}


required_types = {
    architecture[
        "spine"
    ][
        "device_type"
    ],
    architecture[
        "tor"
    ][
        "device_type"
    ],
}


required_roles = {
    architecture[
        "spine"
    ][
        "device_role"
    ],
    architecture[
        "tor"
    ][
        "device_role"
    ],
}


for model in sorted(
    required_types
):

    if model not in types_by_model:
        abort(
            f"Device Type missing: "
            f"{model}"
        )

    print(
        f"PASS: Device Type "
        f"{model}"
    )


for role in sorted(
    required_roles
):

    if role not in roles_by_name:
        abort(
            f"Device Role missing: "
            f"{role}"
        )

    print(
        f"PASS: Device Role "
        f"{role}"
    )


# ============================================================
# Rack occupancy validation
# ============================================================

print()
print("[5] RACK POSITION PREFLIGHT")


devices_by_rack = {}

for device in devices:

    rack_id = nested_id(
        device,
        "rack",
    )

    if rack_id is None:
        continue

    devices_by_rack.setdefault(
        rack_id,
        [],
    ).append(device)


def occupied_units(
    device,
):

    position = device.get(
        "position"
    )

    if position is None:
        return set()

    type_id = nested_id(
        device,
        "device_type",
    )

    device_type = (
        types_by_id.get(
            type_id,
            {},
        )
    )

    height = int(
        device_type.get(
            "u_height",
            1,
        )
        or 1
    )

    start = int(
        position
    )

    return set(
        range(
            start,
            start + height,
        )
    )


def slot_conflicts(
    rack,
    position,
    height,
    intended_name,
):

    target_units = set(
        range(
            int(position),
            int(position)
            + int(height),
        )
    )

    conflicts = []

    for existing in devices_by_rack.get(
        rack["id"],
        [],
    ):

        if (
            existing["name"]
            == intended_name
        ):
            continue

        overlap = (
            target_units
            & occupied_units(
                existing
            )
        )

        if overlap:

            conflicts.append({
                "device": (
                    existing["name"]
                ),
                "units": sorted(
                    overlap
                ),
            })

    return conflicts


planned_create = []
planned_reuse = []


for item in desired:

    name = item["name"]
    rack_name = item["rack"]
    model = item["device_type"]
    role = item["role"]
    position = item["position"]

    if rack_name not in racks_by_name:

        abort(
            f"{name}: rack missing "
            f"{rack_name}"
        )

    rack = racks_by_name[
        rack_name
    ]

    device_type = (
        types_by_model[
            model
        ]
    )

    device_role = (
        roles_by_name[
            role
        ]
    )

    height = int(
        device_type.get(
            "u_height",
            1,
        )
        or 1
    )


    if name in devices_by_name:

        existing = (
            devices_by_name[
                name
            ]
        )

        problems = []

        if (
            nested_name(
                existing,
                "rack",
            )
            != rack_name
        ):
            problems.append(
                "rack mismatch"
            )

        if (
            int(
                existing.get(
                    "position"
                )
                or -1
            )
            != int(position)
        ):
            problems.append(
                "position mismatch"
            )

        if (
            nested_name(
                existing,
                "device_type",
            )
            != model
        ):
            problems.append(
                "device type mismatch"
            )

        if (
            nested_name(
                existing,
                "role",
            )
            != role
        ):
            problems.append(
                "role mismatch"
            )

        if (
            nested_name(
                existing,
                "site",
            )
            != site["name"]
        ):
            problems.append(
                "site mismatch"
            )

        if problems:

            abort(
                f"{name}: existing "
                f"device validation failed: "
                + ", ".join(
                    problems
                )
            )

        planned_reuse.append(
            item
        )

        print(
            f"REUSE  {name:<28} "
            f"{rack_name} U{position}"
        )

        continue


    conflicts = slot_conflicts(
        rack,
        position,
        height,
        name,
    )


    if conflicts:

        print()
        print(
            f"PLACEMENT CONFLICT: "
            f"{name}"
        )

        for conflict in conflicts:

            print(
                f"  {conflict['device']} "
                f"occupies "
                f"U{conflict['units']}"
            )

        abort(
            f"{name}: target rack "
            f"position is occupied."
        )


    planned_create.append(
        item
    )

    print(
        f"CREATE {name:<28} "
        f"{rack_name} U{position}"
    )


print()

print(
    f"Create : "
    f"{len(planned_create)}"
)

print(
    f"Reuse  : "
    f"{len(planned_reuse)}"
)


if (
    len(planned_create)
    + len(planned_reuse)
    != 16
):

    abort(
        "Canary planning total "
        "is not 16."
    )


# ============================================================
# Component expectation
# ============================================================

print()
print("[6] EXPECTED COMPONENT INSTANTIATION")


def count_templates(
    collection,
    type_id,
):

    return len([
        item
        for item in collection
        if nested_id(
            item,
            "device_type",
        ) == type_id
    ])


expected_interfaces = 0
expected_consoles = 0
expected_power = 0


for item in desired:

    device_type = (
        types_by_model[
            item["device_type"]
        ]
    )

    type_id = device_type[
        "id"
    ]

    expected_interfaces += (
        count_templates(
            interface_templates,
            type_id,
        )
    )

    expected_consoles += (
        count_templates(
            console_templates,
            type_id,
        )
    )

    expected_power += (
        count_templates(
            power_templates,
            type_id,
        )
    )


print(
    f"Expected interfaces    : "
    f"{expected_interfaces}"
)

print(
    f"Expected console ports : "
    f"{expected_consoles}"
)

print(
    f"Expected power ports   : "
    f"{expected_power}"
)


if expected_interfaces != 904:

    abort(
        f"Expected 904 canary "
        f"interfaces, calculated "
        f"{expected_interfaces}"
    )


if expected_consoles != 16:

    abort(
        f"Expected 16 canary "
        f"console ports, calculated "
        f"{expected_consoles}"
    )


if expected_power != 32:

    abort(
        f"Expected 32 canary "
        f"power ports, calculated "
        f"{expected_power}"
    )


print(
    "PASS: component template "
    "expectations are correct"
)


# ============================================================
# Dry-run stop
# ============================================================

if not args.apply:

    print()
    print("=" * 78)
    print("BRK-B01 CANARY PRECHECK: PASS")
    print("No NetBox objects were created.")
    print("Run with --apply only after review.")
    print("PATCH operations were not performed.")
    print("DELETE operations were not performed.")
    print("=" * 78)

    sys.exit(0)


# ============================================================
# Controlled write
# ============================================================

print()
print("[7] CONTROLLED CANARY WRITE")


created = 0
reused = 0


for item in desired:

    name = item["name"]

    if name in devices_by_name:

        print(
            f"REUSE  {name}"
        )

        reused += 1
        continue


    rack = racks_by_name[
        item["rack"]
    ]

    device_type = (
        types_by_model[
            item["device_type"]
        ]
    )

    role = roles_by_name[
        item["role"]
    ]


    payload = {
        "name": name,
        "device_type": (
            device_type["id"]
        ),
        "role": role["id"],
        "site": site["id"],
        "rack": rack["id"],
        "position": (
            item["position"]
        ),
        "face": "front",
        "status": "active",
        "description": (
            f"{canary_name} controlled "
            f"canary network fabric device."
        ),
        "changelog_message": (
            "Checkpoint 14D - "
            "BRK-B01 controlled "
            "canary deployment"
        ),
    }


    created_device = post(
        "/api/dcim/devices/",
        payload,
    )


    devices_by_name[
        name
    ] = created_device


    print(
        f"CREATE {name} "
        f"(ID="
        f"{created_device['id']})"
    )

    created += 1


print()
print(
    f"Created : {created}"
)

print(
    f"Reused  : {reused}"
)


# ============================================================
# Post-write validation
# ============================================================

print()
print("[8] POST-WRITE VALIDATION")


final_devices = get_all(
    "/api/dcim/devices/"
)

final_interfaces = get_all(
    "/api/dcim/interfaces/"
)

final_consoles = get_all(
    "/api/dcim/console-ports/"
)

final_power = get_all(
    "/api/dcim/power-ports/"
)

final_ips = get_all(
    "/api/ipam/ip-addresses/"
)

final_racks = get_all(
    "/api/dcim/racks/"
)

final_cables = get_all(
    "/api/dcim/cables/"
)


final_devices_by_name = {
    item["name"]: item
    for item in final_devices
}


missing_canary = (
    desired_names
    - set(
        final_devices_by_name
    )
)


if missing_canary:

    abort(
        "Canary devices missing "
        "after deployment: "
        + ", ".join(
            sorted(
                missing_canary
            )
        )
    )


canary_device_ids = {
    final_devices_by_name[
        name
    ]["id"]
    for name in desired_names
}


actual_interfaces = [
    item
    for item in final_interfaces
    if nested_id(
        item,
        "device",
    ) in canary_device_ids
]


actual_consoles = [
    item
    for item in final_consoles
    if nested_id(
        item,
        "device",
    ) in canary_device_ids
]


actual_power = [
    item
    for item in final_power
    if nested_id(
        item,
        "device",
    ) in canary_device_ids
]


checks = [
    (
        len(final_racks) == 200,
        f"Racks == 200 "
        f"(actual "
        f"{len(final_racks)})"
    ),
    (
        len(final_devices) == 23,
        f"Devices == 23 "
        f"(7 brownfield + "
        f"16 canary; actual "
        f"{len(final_devices)})"
    ),
    (
        protected_names.issubset(
            set(
                final_devices_by_name
            )
        ),
        "All 7 protected "
        "devices preserved",
    ),
    (
        len(final_ips) == 7,
        f"IP addresses remain 7 "
        f"(actual "
        f"{len(final_ips)})"
    ),
    (
        len(final_cables) == 0,
        f"Cables remain 0 "
        f"(actual "
        f"{len(final_cables)})"
    ),
    (
        len(actual_interfaces)
        == expected_interfaces,
        f"Canary interfaces "
        f"== {expected_interfaces} "
        f"(actual "
        f"{len(actual_interfaces)})"
    ),
    (
        len(actual_consoles)
        == expected_consoles,
        f"Canary console ports "
        f"== {expected_consoles} "
        f"(actual "
        f"{len(actual_consoles)})"
    ),
    (
        len(actual_power)
        == expected_power,
        f"Canary power ports "
        f"== {expected_power} "
        f"(actual "
        f"{len(actual_power)})"
    ),
]


failures = []


for passed, description in checks:

    if passed:

        print(
            f"PASS: {description}"
        )

    else:

        print(
            f"FAIL: {description}"
        )

        failures.append(
            description
        )


if failures:

    print()
    print("=" * 78)
    print("BRK-B01 CANARY DEPLOYMENT: FAIL")

    for failure in failures:
        print(
            f"- {failure}"
        )

    print()
    print(
        "Recovery rule: do not delete "
        "partial devices. Correct the "
        "problem and rerun this script; "
        "valid existing devices will "
        "be reused."
    )

    print("=" * 78)

    sys.exit(1)


print()
print("=" * 78)
print("BRK-B01 CANARY DEPLOYMENT: PASS")
print(f"Created devices : {created}")
print(f"Reused devices  : {reused}")
print("Original 7 devices preserved.")
print("Original 7 IP addresses preserved.")
print("No cables were created.")
print("No PATCH operations were performed.")
print("No DELETE operations were performed.")
print("=" * 78)
