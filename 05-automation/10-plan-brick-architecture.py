import ipaddress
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

EVIDENCE_DIR = (
    PROJECT_DIR
    / "08-evidence"
    / "logs"
)

JSON_OUTPUT = (
    EVIDENCE_DIR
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


def abort(message):
    print(f"\nERROR: {message}")
    sys.exit(1)


if not NETBOX_URL:
    abort("NETBOX_URL missing.")

if not NETBOX_TOKEN:
    abort("NETBOX_TOKEN missing.")

if not CONFIG_FILE.exists():
    abort(
        f"Configuration missing: "
        f"{CONFIG_FILE}"
    )


with CONFIG_FILE.open(
    "r",
    encoding="utf-8",
) as handle:
    config = yaml.safe_load(handle)


session = requests.Session()

session.headers.update({
    "Authorization": (
        f"Bearer {NETBOX_TOKEN}"
    ),
    "Accept": "application/json",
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
            data.get("results", [])
        )

        url = data.get("next")

    return results


def nested_id(obj, field):

    value = obj.get(field)

    if isinstance(value, dict):
        return value.get("id")

    return value


def nested_name(obj, field):

    value = obj.get(field)

    if isinstance(value, dict):

        return (
            value.get("name")
            or value.get("model")
            or value.get("display")
        )

    return value


architecture = config[
    "brick_architecture"
]

halls = architecture["halls"]

rows_per_hall = architecture[
    "rows_per_hall"
]

canary_brick = architecture[
    "canary_brick"
]


print("=" * 78)
print("BRICK ARCHITECTURE PLANNER")
print("=" * 78)

print()
print("MODE: READ-ONLY / DRY-RUN")
print("HTTP operation permitted: GET only")
print("POST: DISABLED")
print("PATCH: DISABLED")
print("DELETE: DISABLED")


# ============================================================
# Current state
# ============================================================

print()
print("[1] CURRENT NETBOX STATE")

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

ips = get_all(
    "/api/ipam/ip-addresses/"
)


print(
    f"Racks        : {len(racks)}"
)

print(
    f"Devices      : {len(devices)}"
)

print(
    f"Device Types : {len(device_types)}"
)

print(
    f"Device Roles : {len(device_roles)}"
)

print(
    f"IP Addresses : {len(ips)}"
)


if len(racks) != 200:
    abort(
        f"Protected rack baseline changed: "
        f"{len(racks)}"
    )

if len(devices) != 7:
    abort(
        f"Protected device baseline changed: "
        f"{len(devices)}"
    )

if len(ips) != 7:
    abort(
        f"Protected IP baseline changed: "
        f"{len(ips)}"
    )


print()
print("PASS: protected baseline preserved")


# ============================================================
# Validate required objects
# ============================================================

print()
print("[2] REQUIRED OBJECT VALIDATION")


device_types_by_model = {
    item["model"]: item
    for item in device_types
}


device_roles_by_name = {
    item["name"]: item
    for item in device_roles
}


required_types = [
    architecture[
        "spine"
    ]["device_type"],
    architecture[
        "tor"
    ]["device_type"],
]


required_roles = [
    architecture[
        "spine"
    ]["device_role"],
    architecture[
        "tor"
    ]["device_role"],
]


for model in required_types:

    if model not in device_types_by_model:
        abort(
            f"Required Device Type "
            f"missing: {model}"
        )

    print(
        f"PASS: Device Type {model}"
    )


for role in required_roles:

    if role not in device_roles_by_name:
        abort(
            f"Required Device Role "
            f"missing: {role}"
        )

    print(
        f"PASS: Device Role {role}"
    )


# ============================================================
# Current racks and devices
# ============================================================

racks_by_name = {
    rack["name"]: rack
    for rack in racks
}


devices_by_name = {
    device["name"]: device
    for device in devices
}


device_types_by_id = {
    item["id"]: item
    for item in device_types
}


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


def occupied_units(device):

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
        device_types_by_id.get(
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

    start = int(position)

    return set(
        range(
            start,
            start + height,
        )
    )


def planned_units(
    position,
    height,
):

    return set(
        range(
            position,
            position + height,
        )
    )


def conflicts_for(
    rack,
    position,
    height,
):

    conflicts = []

    target_units = planned_units(
        position,
        height,
    )

    for existing in devices_by_rack.get(
        rack["id"],
        [],
    ):

        overlap = (
            target_units
            & occupied_units(existing)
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


# ============================================================
# Fabric prefixes
# ============================================================

print()
print("[3] FABRIC ADDRESS PLAN")


fabric = architecture["fabric"]

fabric_a = ipaddress.ip_network(
    fabric[
        "fabric_a_supernet"
    ]
)

fabric_b = ipaddress.ip_network(
    fabric[
        "fabric_b_supernet"
    ]
)

brick_prefix_length = fabric[
    "per_brick_prefix_length"
]

p2p_prefix_length = fabric[
    "point_to_point_prefix_length"
]


fabric_a_bricks = list(
    fabric_a.subnets(
        new_prefix=brick_prefix_length
    )
)

fabric_b_bricks = list(
    fabric_b.subnets(
        new_prefix=brick_prefix_length
    )
)


required_bricks = (
    len(halls)
    * rows_per_hall
)


if len(fabric_a_bricks) < required_bricks:
    abort(
        "Fabric-A does not contain "
        "enough Brick prefixes."
    )

if len(fabric_b_bricks) < required_bricks:
    abort(
        "Fabric-B does not contain "
        "enough Brick prefixes."
    )


print(
    f"Fabric-A supernet : {fabric_a}"
)

print(
    f"Fabric-B supernet : {fabric_b}"
)

print(
    f"Per Brick         : /"
    f"{brick_prefix_length}"
)

print(
    f"Point-to-point    : /"
    f"{p2p_prefix_length}"
)


# ============================================================
# Desired architecture
# ============================================================

print()
print("[4] BUILD DESIRED BRICK PLAN")


plan = {
    "mode": "DRY-RUN",
    "writes_performed": False,
    "architecture": (
        "Brick-inspired row fabric"
    ),
    "canary_brick": canary_brick,
    "bricks": [],
}


brick_index = 0

planned_spines = 0
planned_tors = 0
planned_links = 0

all_conflicts = []


for hall in halls:

    for row in range(
        1,
        rows_per_hall + 1,
    ):

        brick_name = (
            f"BRK-{hall}{row:02d}"
        )

        fabric_a_prefix = (
            fabric_a_bricks[
                brick_index
            ]
        )

        fabric_b_prefix = (
            fabric_b_bricks[
                brick_index
            ]
        )

        a_links = list(
            fabric_a_prefix.subnets(
                new_prefix=p2p_prefix_length
            )
        )

        b_links = list(
            fabric_b_prefix.subnets(
                new_prefix=p2p_prefix_length
            )
        )

        brick = {
            "name": brick_name,
            "hall": hall,
            "row": row,
            "fabric_a_prefix": str(
                fabric_a_prefix
            ),
            "fabric_b_prefix": str(
                fabric_b_prefix
            ),
            "spines": [],
            "tors": [],
            "links": [],
            "conflicts": [],
        }


        # ----------------------------------------------------
        # Spines
        # ----------------------------------------------------

        spine_height = int(
            device_types_by_model[
                architecture[
                    "spine"
                ]["device_type"]
            ].get(
                "u_height",
                2,
            )
        )


        for fabric_name in [
            "a",
            "b",
        ]:

            rack_number = architecture[
                "network_racks"
            ][
                f"spine_{fabric_name}"
            ][
                "rack_number"
            ]

            position = architecture[
                "network_racks"
            ][
                f"spine_{fabric_name}"
            ][
                "position"
            ]

            rack_name = (
                f"DUB-{hall}"
                f"{row:02d}-"
                f"R{rack_number:02d}"
            )

            if rack_name not in racks_by_name:

                abort(
                    f"Required rack "
                    f"missing: {rack_name}"
                )

            rack = racks_by_name[
                rack_name
            ]

            device_name = (
                f"dub-"
                f"{hall.lower()}"
                f"{row:02d}-"
                f"spine-"
                f"{fabric_name}"
            )

            conflicts = conflicts_for(
                rack,
                position,
                spine_height,
            )

            entry = {
                "name": device_name,
                "rack": rack_name,
                "position": position,
                "role": (
                    architecture[
                        "spine"
                    ][
                        "device_role"
                    ]
                ),
                "device_type": (
                    architecture[
                        "spine"
                    ][
                        "device_type"
                    ]
                ),
                "status": (
                    "REUSE"
                    if device_name
                    in devices_by_name
                    else (
                        "CONFLICT"
                        if conflicts
                        else "CREATE"
                    )
                ),
                "conflicts": conflicts,
            }

            brick[
                "spines"
            ].append(entry)

            planned_spines += 1

            if conflicts:

                conflict_record = {
                    "brick": brick_name,
                    "planned_device": (
                        device_name
                    ),
                    "rack": rack_name,
                    "conflicts": conflicts,
                }

                brick[
                    "conflicts"
                ].append(
                    conflict_record
                )

                all_conflicts.append(
                    conflict_record
                )


        # ----------------------------------------------------
        # ToRs
        # ----------------------------------------------------

        workload_racks = (
            architecture[
                "workload_racks"
            ]["compute"]
            +
            architecture[
                "workload_racks"
            ]["storage"]
        )


        tor_height = int(
            device_types_by_model[
                architecture[
                    "tor"
                ]["device_type"]
            ].get(
                "u_height",
                1,
            )
        )


        tor_number = 0


        for rack_number in workload_racks:

            rack_name = (
                f"DUB-{hall}"
                f"{row:02d}-"
                f"R{rack_number:02d}"
            )

            if rack_name not in racks_by_name:

                abort(
                    f"Required rack "
                    f"missing: {rack_name}"
                )

            rack = racks_by_name[
                rack_name
            ]


            for fabric_name in [
                "a",
                "b",
            ]:

                tor_number += 1

                tor_config = (
                    architecture[
                        "tor"
                    ][
                        f"tor_{fabric_name}"
                    ]
                )

                position = (
                    tor_config[
                        "position"
                    ]
                )

                device_name = (
                    f"dub-"
                    f"{hall.lower()}"
                    f"{row:02d}-"
                    f"r{rack_number:02d}-"
                    f"tor-"
                    f"{fabric_name}"
                )

                conflicts = conflicts_for(
                    rack,
                    position,
                    tor_height,
                )

                entry = {
                    "name": device_name,
                    "rack": rack_name,
                    "position": position,
                    "role": (
                        architecture[
                            "tor"
                        ][
                            "device_role"
                        ]
                    ),
                    "device_type": (
                        architecture[
                            "tor"
                        ][
                            "device_type"
                        ]
                    ),
                    "status": (
                        "REUSE"
                        if device_name
                        in devices_by_name
                        else (
                            "CONFLICT"
                            if conflicts
                            else "CREATE"
                        )
                    ),
                    "conflicts": conflicts,
                }

                brick[
                    "tors"
                ].append(entry)

                planned_tors += 1

                if conflicts:

                    conflict_record = {
                        "brick": (
                            brick_name
                        ),
                        "planned_device": (
                            device_name
                        ),
                        "rack": rack_name,
                        "conflicts": (
                            conflicts
                        ),
                    }

                    brick[
                        "conflicts"
                    ].append(
                        conflict_record
                    )

                    all_conflicts.append(
                        conflict_record
                    )


        # ----------------------------------------------------
        # Routed links
        # ----------------------------------------------------

        tors_sorted = sorted(
            brick["tors"],
            key=lambda item: (
                item["rack"],
                item["name"],
            ),
        )


        if len(tors_sorted) != 14:
            abort(
                f"{brick_name}: expected "
                f"14 ToRs, found "
                f"{len(tors_sorted)}"
            )


        for index, tor in enumerate(
            tors_sorted
        ):

            link_a = a_links[index]
            link_b = b_links[index]

            brick[
                "links"
            ].append({
                "tor": tor["name"],
                "spine": (
                    f"dub-"
                    f"{hall.lower()}"
                    f"{row:02d}-"
                    f"spine-a"
                ),
                "fabric": "A",
                "prefix": str(
                    link_a
                ),
            })

            brick[
                "links"
            ].append({
                "tor": tor["name"],
                "spine": (
                    f"dub-"
                    f"{hall.lower()}"
                    f"{row:02d}-"
                    f"spine-b"
                ),
                "fabric": "B",
                "prefix": str(
                    link_b
                ),
            })

            planned_links += 2


        brick["status"] = (
            "BROWNFIELD_REVIEW"
            if brick["conflicts"]
            else "CLEAN"
        )

        plan["bricks"].append(
            brick
        )

        brick_index += 1


# ============================================================
# Validation
# ============================================================

print()
print("[5] ARCHITECTURE VALIDATION")


checks = [
    (
        len(plan["bricks"]) == 20,
        f"Bricks == 20 "
        f"(actual "
        f"{len(plan['bricks'])})"
    ),
    (
        planned_spines == 40,
        f"Planned Spines == 40 "
        f"(actual {planned_spines})"
    ),
    (
        planned_tors == 280,
        f"Planned ToRs == 280 "
        f"(actual {planned_tors})"
    ),
    (
        planned_links == 560,
        f"Planned routed links "
        f"== 560 "
        f"(actual {planned_links})"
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


# ============================================================
# Canary validation
# ============================================================

print()
print("[6] CANARY BRICK")


canary_matches = [
    brick
    for brick in plan["bricks"]
    if brick["name"]
    == canary_brick
]


if len(canary_matches) != 1:
    abort(
        f"Canary Brick not found: "
        f"{canary_brick}"
    )


canary = canary_matches[0]


print(
    f"Brick            : "
    f"{canary['name']}"
)

print(
    f"Status           : "
    f"{canary['status']}"
)

print(
    f"Fabric-A prefix  : "
    f"{canary['fabric_a_prefix']}"
)

print(
    f"Fabric-B prefix  : "
    f"{canary['fabric_b_prefix']}"
)

print(
    f"Spines           : "
    f"{len(canary['spines'])}"
)

print(
    f"ToRs             : "
    f"{len(canary['tors'])}"
)

print(
    f"Routed links     : "
    f"{len(canary['links'])}"
)


if canary["status"] != "CLEAN":

    failures.append(
        f"Canary {canary_brick} "
        f"is not clean"
    )

    print(
        "FAIL: Canary has rack "
        "placement conflicts"
    )

else:

    print(
        "PASS: Canary is safe for "
        "a future controlled write"
    )


# ============================================================
# Brownfield report
# ============================================================

print()
print("[7] BROWNFIELD CONFLICT REPORT")


if not all_conflicts:

    print(
        "No rack-position conflicts "
        "detected."
    )

else:

    print(
        f"Conflicts detected: "
        f"{len(all_conflicts)}"
    )

    for conflict in all_conflicts:

        print()
        print(
            f"  Brick: "
            f"{conflict['brick']}"
        )

        print(
            f"  Planned: "
            f"{conflict['planned_device']}"
        )

        print(
            f"  Rack: "
            f"{conflict['rack']}"
        )

        for existing in (
            conflict[
                "conflicts"
            ]
        ):

            print(
                f"    conflicts with "
                f"{existing['device']} "
                f"at U"
                f"{existing['units']}"
            )


# ============================================================
# Write local evidence only
# ============================================================

EVIDENCE_DIR.mkdir(
    parents=True,
    exist_ok=True,
)


with JSON_OUTPUT.open(
    "w",
    encoding="utf-8",
) as handle:

    json.dump(
        plan,
        handle,
        indent=2,
    )


print()
print("[8] PLAN SUMMARY")

print(
    f"Bricks                : "
    f"{len(plan['bricks'])}"
)

print(
    f"Brick Spines          : "
    f"{planned_spines}"
)

print(
    f"ToR switches          : "
    f"{planned_tors}"
)

print(
    f"New network devices   : "
    f"{planned_spines + planned_tors}"
)

print(
    f"Routed /31 links      : "
    f"{planned_links}"
)

print(
    f"Brownfield conflicts  : "
    f"{len(all_conflicts)}"
)

print(
    f"Canary                : "
    f"{canary_brick}"
)

print(
    f"Canary status         : "
    f"{canary['status']}"
)

print(
    f"Evidence JSON         : "
    f"{JSON_OUTPUT}"
)


if failures:

    print()
    print("=" * 78)
    print("BRICK ARCHITECTURE PLAN: FAIL")

    for failure in failures:
        print(
            f"- {failure}"
        )

    print("=" * 78)

    sys.exit(1)


print()
print("=" * 78)
print("BRICK ARCHITECTURE PLAN: PASS")
print("No NetBox objects were created.")
print("No NetBox objects were modified.")
print("No IP addresses were allocated.")
print("No DELETE operations were performed.")
print("=" * 78)
