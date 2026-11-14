import argparse
import json
import os
import sys
from pathlib import Path

import requests
from dotenv import load_dotenv


BASE_DIR = Path(__file__).resolve().parent
PROJECT_DIR = BASE_DIR.parent

PLAN_FILE = (
    PROJECT_DIR
    / "08-evidence"
    / "logs"
    / "brick-architecture-plan.json"
)

load_dotenv(PROJECT_DIR / ".env", override=True)

NETBOX_URL = os.getenv("NETBOX_URL", "").strip().rstrip("/")
NETBOX_TOKEN = os.getenv("NETBOX_TOKEN", "").strip()


parser = argparse.ArgumentParser()

parser.add_argument(
    "--apply",
    action="store_true",
    help="Apply operational metadata to BRK-B01 devices.",
)

parser.add_argument(
    "--test-build-name",
    help=(
        "Test the Device Identity Guard against a canonical "
        "device name. This never creates or replaces a device."
    ),
)

args = parser.parse_args()


def abort(message, code=1):
    print()
    print(f"ERROR: {message}")
    sys.exit(code)


if not NETBOX_URL:
    abort("NETBOX_URL missing.")

if not NETBOX_TOKEN:
    abort("NETBOX_TOKEN missing.")

if not PLAN_FILE.exists():
    abort(f"Brick plan missing: {PLAN_FILE}")


with PLAN_FILE.open("r", encoding="utf-8") as handle:
    plan = json.load(handle)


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

        response = session.get(
            url,
            timeout=30,
        )

        if response.status_code != 200:

            print(response.text[:3000])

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


def get_detail(path):

    response = session.get(
        f"{NETBOX_URL}{path}",
        timeout=30,
    )

    if response.status_code != 200:

        print(response.text[:3000])

        abort(
            f"GET {path} returned "
            f"HTTP {response.status_code}"
        )

    return (
        response.json(),
        response.headers.get("ETag"),
    )


def patch_detail(
    path,
    payload,
    etag,
):

    headers = {}

    if not etag:
        abort(
            f"{path}: ETag missing; "
            f"conditional update refused."
        )

    headers["If-Match"] = etag

    response = session.patch(
        f"{NETBOX_URL}{path}",
        json=payload,
        headers=headers,
        timeout=30,
    )

    if response.status_code == 412:

        abort(
            f"{path}: concurrent modification detected "
            f"(HTTP 412). Nothing else will be changed."
        )

    if response.status_code != 200:

        print()
        print("PAYLOAD:")
        print(
            json.dumps(
                payload,
                indent=2,
            )
        )

        print()
        print("NETBOX RESPONSE:")
        print(response.text[:4000])

        abort(
            f"PATCH {path} returned "
            f"HTTP {response.status_code}"
        )

    return response.json()


def nested_name(
    obj,
    field,
):

    value = obj.get(field)

    if isinstance(value, dict):

        return (
            value.get("name")
            or value.get("model")
            or value.get("display")
        )

    return value


def normalize_custom_field_value(value):
    """
    NetBox 4.7 returns selection Custom Fields as:
    {"value": "fabric_a", "label": "Fabric A"}

    Writes still use the raw value:
    "fabric_a"
    """

    if isinstance(value, dict):

        if "value" in value:
            return value["value"]

        return value

    if isinstance(value, list):

        return [
            normalize_custom_field_value(item)
            for item in value
        ]

    return value


print("=" * 86)
print("BRK-B01 OPERATIONAL METADATA & DEVICE IDENTITY GUARD")
print("=" * 86)

print()

if args.apply:
    print("MODE: APPLY")
    print("Operations: GET / PATCH")
else:
    print("MODE: DRY-RUN")
    print("Operations: GET only")

print("POST: DISABLED")
print("DELETE: DISABLED")
print("DEVICE REPLACEMENT: DISABLED")


# ============================================================
# Current inventory
# ============================================================

print()
print("[1] CURRENT STATE")


devices = get_all(
    "/api/dcim/devices/"
)

custom_fields = get_all(
    "/api/extras/custom-fields/"
)

tags = get_all(
    "/api/extras/tags/"
)

ips = get_all(
    "/api/ipam/ip-addresses/"
)

racks = get_all(
    "/api/dcim/racks/"
)

cables = get_all(
    "/api/dcim/cables/"
)


print(f"Devices       : {len(devices)}")
print(f"Racks         : {len(racks)}")
print(f"IP Addresses  : {len(ips)}")
print(f"Cables        : {len(cables)}")
print(f"Custom Fields : {len(custom_fields)}")
print(f"Tags          : {len(tags)}")


if len(devices) != 23:
    abort(
        f"Expected 23 devices after canary, "
        f"found {len(devices)}."
    )

if len(racks) != 200:
    abort(
        f"Protected rack count changed: "
        f"{len(racks)}"
    )

if len(ips) != 7:
    abort(
        f"Protected IP count changed: "
        f"{len(ips)}"
    )

if len(cables) != 0:
    abort(
        "Cables exist before the "
        "fabric cabling checkpoint."
    )

if len(custom_fields) != 25:
    abort(
        f"Expected 25 Custom Fields, "
        f"found {len(custom_fields)}."
    )

if len(tags) != 12:
    abort(
        f"Expected 12 Tags, "
        f"found {len(tags)}."
    )


devices_by_name = {
    device["name"]: device
    for device in devices
}


# ============================================================
# Identity Guard standalone test
# ============================================================

if args.test_build_name:

    name = args.test_build_name

    print()
    print("[IDENTITY GUARD TEST]")

    if name in devices_by_name:

        existing = devices_by_name[name]

        print("DEVICE IDENTITY GUARD: BLOCKED")
        print()
        print(f"Canonical name : {name}")
        print(f"Device ID      : {existing['id']}")
        print(
            f"Rack           : "
            f"{nested_name(existing, 'rack')}"
        )
        print(
            f"Position       : "
            f"U{existing.get('position')}"
        )
        print(
            f"Role           : "
            f"{nested_name(existing, 'role')}"
        )
        print(
            f"Device Type    : "
            f"{nested_name(existing, 'device_type')}"
        )
        print()
        print(
            "Reason: canonical device name "
            "already exists."
        )
        print()
        print("BUILD: DENIED")
        print("REPLACEMENT: DENIED")
        print()
        print(
            "A future DEVICE_REPLACEMENT workflow "
            "will require an approved replacement "
            "ticket and explicit authorization."
        )

        sys.exit(2)

    print("DEVICE IDENTITY GUARD: PASS")
    print(f"Canonical name available: {name}")
    print("No device was created.")

    sys.exit(0)


# ============================================================
# Load BRK-B01 desired state
# ============================================================

print()
print("[2] LOAD BRK-B01")


matches = [
    brick
    for brick in plan["bricks"]
    if brick["name"] == "BRK-B01"
]


if len(matches) != 1:
    abort(
        f"Expected exactly one BRK-B01, "
        f"found {len(matches)}."
    )


brick = matches[0]

desired_devices = (
    brick["spines"]
    + brick["tors"]
)


if len(desired_devices) != 16:
    abort(
        f"BRK-B01 should contain 16 devices; "
        f"found {len(desired_devices)}."
    )


print("Brick          : BRK-B01")
print(f"Spines         : {len(brick['spines'])}")
print(f"ToRs           : {len(brick['tors'])}")
print(f"Managed devices: {len(desired_devices)}")


# ============================================================
# Required metadata
# ============================================================

print()
print("[3] METADATA FOUNDATION VALIDATION")


required_fields = {
    "brick_id",
    "fabric_domain",
    "failure_domain",
    "operational_owner",
    "lifecycle_state",
    "commissioning_state",
    "service_tier",
    "criticality",
    "management_method",
    "console_required",
    "bmc_required",
    "monitoring_profile",
    "telemetry_enabled",
    "alerting_enabled",
    "replacement_authorized",
    "automation_owner",
    "desired_state",
    "terraform_managed",
    "ansible_managed",
}


available_fields = {
    field["name"]
    for field in custom_fields
}


missing_fields = (
    required_fields
    - available_fields
)


if missing_fields:

    abort(
        "Required Custom Fields missing: "
        + ", ".join(
            sorted(missing_fields)
        )
    )


required_tags = {
    "canary",
    "brick",
    "fabric-a",
    "fabric-b",
    "critical",
    "managed-python",
    "replacement-controlled",
}


tags_by_slug = {
    tag["slug"]: tag
    for tag in tags
}


missing_tags = (
    required_tags
    - set(tags_by_slug)
)


if missing_tags:

    abort(
        "Required Tags missing: "
        + ", ".join(
            sorted(missing_tags)
        )
    )


print(
    f"PASS: {len(required_fields)} "
    f"required Custom Fields available"
)

print(
    f"PASS: {len(required_tags)} "
    f"required Tags available"
)


# ============================================================
# Identity protection + desired metadata
# ============================================================

print()
print("[4] DEVICE IDENTITY GUARD")


desired_by_name = {}


for item in desired_devices:

    name = item["name"]

    if name not in devices_by_name:

        abort(
            f"IDENTITY GUARD: expected device "
            f"is missing: {name}. "
            f"This metadata workflow will not "
            f"create it."
        )


    existing = devices_by_name[name]

    problems = []


    if (
        nested_name(
            existing,
            "rack",
        )
        != item["rack"]
    ):
        problems.append(
            "rack mismatch"
        )


    if int(
        existing.get("position")
        or -1
    ) != int(item["position"]):

        problems.append(
            "position mismatch"
        )


    if (
        nested_name(
            existing,
            "role",
        )
        != item["role"]
    ):
        problems.append(
            "role mismatch"
        )


    if (
        nested_name(
            existing,
            "device_type",
        )
        != item["device_type"]
    ):
        problems.append(
            "device type mismatch"
        )


    if problems:

        abort(
            f"IDENTITY GUARD BLOCKED {name}: "
            + ", ".join(problems)
        )


    print(
        f"PROTECTED {name:<28} "
        f"{item['rack']} "
        f"U{item['position']}"
    )


    fabric = (
        "fabric_a"
        if name.endswith("-a")
        else "fabric_b"
    )

    failure_domain = (
        "a"
        if name.endswith("-a")
        else "b"
    )


    is_spine = (
        item["role"]
        == "Spine Switch"
    )


    metadata = {
        "brick_id": "BRK-B01",
        "fabric_domain": fabric,
        "failure_domain": failure_domain,
        "operational_owner": "network",
        "lifecycle_state": "active",
        "commissioning_state": "complete",
        "service_tier": (
            "tier_0"
            if is_spine
            else "tier_1"
        ),
        "criticality": (
            "critical"
            if is_spine
            else "high"
        ),
        "management_method": "network_console",
        "console_required": True,
        "bmc_required": False,
        "monitoring_profile": "network",
        "telemetry_enabled": True,
        "alerting_enabled": True,
        "replacement_authorized": False,
        "automation_owner": "python",
        "desired_state": "present",
        "terraform_managed": False,
        "ansible_managed": False,
    }


    desired_tag_slugs = {
        "canary",
        "brick",
        "managed-python",
        "replacement-controlled",
    }


    if fabric == "fabric_a":
        desired_tag_slugs.add(
            "fabric-a"
        )
    else:
        desired_tag_slugs.add(
            "fabric-b"
        )


    if is_spine:
        desired_tag_slugs.add(
            "critical"
        )


    desired_by_name[name] = {
        "metadata": metadata,
        "tag_slugs": (
            desired_tag_slugs
        ),
    }


print()
print(
    "PASS: all 16 canonical device "
    "identities match the Brick plan"
)


# ============================================================
# Change plan
# ============================================================

print()
print("[5] OPERATIONAL METADATA PLAN")


change_count = 0
noop_count = 0


for name in sorted(
    desired_by_name
):

    existing = devices_by_name[
        name
    ]

    target = desired_by_name[
        name
    ]

    current_cf = (
        existing.get(
            "custom_fields",
            {}
        )
        or {}
    )


    metadata_changes = {}


    for key, desired_value in (
        target["metadata"].items()
    ):

        if (
            normalize_custom_field_value(
                current_cf.get(key)
            )
            != desired_value
        ):
            metadata_changes[key] = {
                "from": (
                    current_cf.get(key)
                ),
                "to": desired_value,
            }


    existing_tag_slugs = {
        tag["slug"]
        for tag in (
            existing.get(
                "tags",
                []
            )
            or []
        )
    }


    missing_tag_slugs = (
        target["tag_slugs"]
        - existing_tag_slugs
    )


    target[
        "metadata_changes"
    ] = metadata_changes

    target[
        "missing_tag_slugs"
    ] = missing_tag_slugs


    if (
        metadata_changes
        or missing_tag_slugs
    ):

        change_count += 1

        print()
        print(f"UPDATE {name}")

        print(
            f"  Metadata changes : "
            f"{len(metadata_changes)}"
        )

        print(
            f"  Tags to add      : "
            f"{len(missing_tag_slugs)}"
        )

    else:

        noop_count += 1

        print(
            f"VALID  {name} "
            f"(no change)"
        )


print()
print(
    f"Devices requiring update : "
    f"{change_count}"
)

print(
    f"Devices already desired  : "
    f"{noop_count}"
)


# ============================================================
# Dry-run exit
# ============================================================

if not args.apply:

    print()
    print("=" * 86)
    print("BRK-B01 OPERATIONAL METADATA PRECHECK: PASS")
    print("All device identities are protected.")
    print("No devices were created.")
    print("No devices were modified.")
    print("No devices were replaced.")
    print("No devices were deleted.")
    print("=" * 86)

    sys.exit(0)


# ============================================================
# Conditional PATCH
# ============================================================

print()
print("[6] CONDITIONAL METADATA APPLY")


updated = 0
unchanged = 0


for name in sorted(
    desired_by_name
):

    target = desired_by_name[
        name
    ]

    if (
        not target[
            "metadata_changes"
        ]
        and not target[
            "missing_tag_slugs"
        ]
    ):

        print(
            f"NOOP   {name}"
        )

        unchanged += 1
        continue


    existing = devices_by_name[
        name
    ]

    path = (
        f"/api/dcim/devices/"
        f"{existing['id']}/"
    )


    latest, etag = get_detail(
        path
    )


    # Revalidate identity immediately before PATCH.
    planned = next(
        item
        for item in desired_devices
        if item["name"] == name
    )


    if (
        nested_name(
            latest,
            "rack",
        )
        != planned["rack"]
        or int(
            latest.get("position")
            or -1
        )
        != int(
            planned["position"]
        )
        or nested_name(
            latest,
            "role",
        )
        != planned["role"]
        or nested_name(
            latest,
            "device_type",
        )
        != planned[
            "device_type"
        ]
    ):

        abort(
            f"IDENTITY GUARD BLOCKED "
            f"{name}: object changed "
            f"before PATCH."
        )


    merged_custom_fields = dict(
        latest.get(
            "custom_fields",
            {}
        )
        or {}
    )

    merged_custom_fields.update(
        target["metadata"]
    )


    payload = {
        "custom_fields": (
            merged_custom_fields
        ),
    }


    if target[
        "missing_tag_slugs"
    ]:

        payload["add_tags"] = [
            {
                "name": (
                    tags_by_slug[
                        slug
                    ]["name"]
                )
            }
            for slug in sorted(
                target[
                    "missing_tag_slugs"
                ]
            )
        ]


    patch_detail(
        path,
        payload,
        etag,
    )


    print(
        f"PATCH  {name}"
    )

    updated += 1


print()
print(
    f"Updated   : {updated}"
)

print(
    f"Unchanged : {unchanged}"
)


# ============================================================
# Post-write validation
# ============================================================

print()
print("[7] POST-WRITE VALIDATION")


final_devices = get_all(
    "/api/dcim/devices/"
)


final_by_name = {
    device["name"]: device
    for device in final_devices
}


failures = []


for name, target in sorted(
    desired_by_name.items()
):

    if name not in final_by_name:

        failures.append(
            f"{name}: missing"
        )

        continue


    device = final_by_name[
        name
    ]


    actual_cf = (
        device.get(
            "custom_fields",
            {}
        )
        or {}
    )


    for key, value in (
        target["metadata"].items()
    ):

        if (
            normalize_custom_field_value(
                actual_cf.get(key)
            )
            != value
        ):

            failures.append(
                f"{name}: "
                f"{key} mismatch"
            )


    actual_tag_slugs = {
        tag["slug"]
        for tag in (
            device.get(
                "tags",
                []
            )
            or []
        )
    }


    if not target[
        "tag_slugs"
    ].issubset(
        actual_tag_slugs
    ):

        failures.append(
            f"{name}: tag mismatch"
        )


if failures:

    print()
    print("=" * 86)
    print("BRK-B01 OPERATIONAL METADATA: FAIL")

    for failure in failures:
        print(f"- {failure}")

    print("=" * 86)

    sys.exit(1)


print(
    "PASS: all 16 BRK-B01 devices "
    "have expected operational metadata"
)

print(
    "PASS: all managed Tags are present"
)

print(
    "PASS: replacement_authorized "
    "is FALSE on every device"
)


print()
print("=" * 86)
print("BRK-B01 OPERATIONAL METADATA: PASS")
print("No devices were created.")
print("No devices were replaced.")
print("No devices were deleted.")
print("Conditional ETag updates were used.")
print("=" * 86)
