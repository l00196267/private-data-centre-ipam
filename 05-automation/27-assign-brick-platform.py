import argparse
import json
import os
import sys
from pathlib import Path

import requests
from dotenv import load_dotenv


PROJECT = Path(__file__).resolve().parent.parent

INTENT_FILE = (
    PROJECT
    / "08-evidence"
    / "logs"
    / "brick-b01-routing-intent-v2.json"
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


parser = argparse.ArgumentParser()

parser.add_argument(
    "--apply",
    action="store_true",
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

if not INTENT_FILE.exists():
    abort(
        f"Routing intent missing: "
        f"{INTENT_FILE}"
    )


with INTENT_FILE.open(
    "r",
    encoding="utf-8",
) as handle:

    intent = json.load(handle)


session = requests.Session()

session.headers.update({
    "Authorization":
        f"Bearer {NETBOX_TOKEN}",

    "Accept":
        "application/json",

    "Content-Type":
        "application/json",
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

            print(response.text[:4000])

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


def get_detail(path, object_id):

    response = session.get(
        (
            f"{NETBOX_URL}"
            f"{path}"
            f"{object_id}/"
        ),
        timeout=30,
    )

    if response.status_code != 200:

        print(response.text[:4000])

        abort(
            f"GET {path}{object_id}/ "
            f"returned HTTP "
            f"{response.status_code}"
        )

    return (
        response.json(),
        response.headers.get(
            "ETag"
        ),
    )


def related_id(value):

    if isinstance(
        value,
        dict,
    ):

        return value.get("id")

    return value


def related_name(value):

    if isinstance(
        value,
        dict,
    ):

        return (
            value.get("name")
            or value.get("display")
        )

    return value


def tag_slugs(obj):

    result = set()

    for tag in (
        obj.get("tags")
        or []
    ):

        if isinstance(
            tag,
            str,
        ):

            result.add(tag)

        elif isinstance(
            tag,
            dict,
        ):

            slug = tag.get("slug")

            if slug:
                result.add(slug)

    return result


def patch_platform(
    device,
    etag,
    platform_id,
):

    if not etag:

        abort(
            f"{device['name']}: "
            "detail GET returned no ETag."
        )


    response = session.patch(
        (
            f"{NETBOX_URL}"
            f"/api/dcim/devices/"
            f"{device['id']}/"
        ),
        json={
            "platform":
                platform_id,
        },
        headers={
            "If-Match":
                etag,
        },
        timeout=30,
    )


    if response.status_code != 200:

        print()
        print(
            f"PATCH FAILED: "
            f"{device['name']}"
        )

        print(
            f"HTTP "
            f"{response.status_code}"
        )

        print(
            response.text[:5000]
        )

        abort(
            "Protected Platform PATCH "
            "failed."
        )


    return response


print("=" * 100)
print(
    "BRK-B01 PROTECTED CISCO NX-OS "
    "PLATFORM ASSIGNMENT"
)
print("=" * 100)

print()

if args.apply:

    print("MODE: APPLY")
    print(
        "Operations: GET / PATCH(platform only)"
    )

else:

    print("MODE: DRY-RUN")
    print("Operations: GET only")


print("POST: DISABLED")
print("DELETE: DISABLED")
print(
    "NETWORK DEVICE SSH/API: DISABLED"
)
print(
    "CONFIGURATION PUSH: DISABLED"
)


# ============================================================
# Target scope
# ============================================================

target_names = set(
    intent.get(
        "loopbacks",
        {}
    )
)


if len(target_names) != 16:

    abort(
        f"Expected 16 BRK-B01 "
        f"devices, found "
        f"{len(target_names)}."
    )


print()
print("[1] TARGET SCOPE")

print(
    f"Target devices : "
    f"{len(target_names)}"
)


# ============================================================
# Retrieve NetBox state
# ============================================================

platforms = get_all(
    "/api/dcim/platforms/"
)

devices = get_all(
    "/api/dcim/devices/"
)

device_types = get_all(
    "/api/dcim/device-types/"
)

manufacturers = get_all(
    "/api/dcim/manufacturers/"
)


platform_matches = [
    item
    for item in platforms
    if item.get("name")
    == "Cisco NX-OS"
]


if len(platform_matches) != 1:

    abort(
        "Expected exactly one "
        "Cisco NX-OS Platform."
    )


platform = platform_matches[0]


if (
    related_id(
        platform.get(
            "config_template"
        )
    )
    is None
):

    abort(
        "Cisco NX-OS Platform has "
        "no Config Template."
    )


cisco_matches = [
    item
    for item in manufacturers
    if (
        item.get("name")
        == "Cisco"
        or item.get("slug")
        == "cisco"
    )
]


if len(cisco_matches) != 1:

    abort(
        "Expected exactly one "
        "Cisco manufacturer."
    )


cisco_id = (
    cisco_matches[0]["id"]
)


if (
    related_id(
        platform.get(
            "manufacturer"
        )
    )
    != cisco_id
):

    abort(
        "Cisco NX-OS Platform "
        "manufacturer mismatch."
    )


print()
print("[2] PLATFORM FOUNDATION")

print(
    f"Platform        : "
    f"{platform['name']}"
)

print(
    f"Platform ID     : "
    f"{platform['id']}"
)

print(
    "PASS: Platform has "
    "Config Template"
)

print(
    "PASS: Platform manufacturer "
    "is Cisco"
)


# ============================================================
# Device uniqueness
# ============================================================

devices_by_name = {}


for device in devices:

    name = device.get("name")

    if name in devices_by_name:

        abort(
            f"Duplicate device name "
            f"detected: {name}"
        )

    devices_by_name[
        name
    ] = device


for name in target_names:

    if name not in devices_by_name:

        abort(
            f"Target device missing: "
            f"{name}"
        )


# ============================================================
# Canary scope safety
# ============================================================

print()
print("[3] CANARY SAFETY")


all_canary = {
    item["name"]
    for item in devices
    if (
        "canary"
        in tag_slugs(item)
    )
}


if all_canary != target_names:

    abort(
        "Canary scope differs from "
        "the 16 BRK-B01 targets. "
        f"Unexpected="
        f"{sorted(all_canary-target_names)} "
        f"Missing="
        f"{sorted(target_names-all_canary)}"
    )


print(
    "PASS: Canary scope is "
    "exactly the 16 BRK-B01 devices"
)


# ============================================================
# Device type / manufacturer validation
# ============================================================

print()
print("[4] HARDWARE SAFETY")


types_by_id = {
    item["id"]:
        item
    for item in device_types
}


for name in sorted(
    target_names
):

    device = devices_by_name[
        name
    ]

    type_id = related_id(
        device.get(
            "device_type"
        )
    )


    if type_id not in types_by_id:

        abort(
            f"{name}: Device Type "
            "not found."
        )


    device_type = (
        types_by_id[type_id]
    )


    manufacturer_id = related_id(
        device_type.get(
            "manufacturer"
        )
    )


    if manufacturer_id != cisco_id:

        abort(
            f"{name}: Device Type "
            "manufacturer is not Cisco."
        )


print(
    "PASS: all 16 targets use "
    "Cisco Device Types"
)


# ============================================================
# Role validation
# ============================================================

print()
print("[5] ROLE SAFETY")


for name in sorted(
    target_names
):

    device = devices_by_name[
        name
    ]

    role_name = related_name(
        device.get(
            "role"
        )
    )


    expected = (
        "Spine Switch"
        if "-spine-" in name
        else "ToR Switch"
    )


    if role_name != expected:

        abort(
            f"{name}: expected role "
            f"'{expected}', found "
            f"'{role_name}'."
        )


print(
    "PASS: 2 Spine Switch + "
    "14 ToR Switch roles verified"
)


# ============================================================
# Protected detail-state inspection
# ============================================================

print()
print("[6] PLATFORM ASSIGNMENT PLAN")


details = {}

create_patch_count = 0
reuse_count = 0


for name in sorted(
    target_names
):

    list_device = (
        devices_by_name[name]
    )


    detail, etag = get_detail(
        "/api/dcim/devices/",
        list_device["id"],
    )


    current_platform_id = (
        related_id(
            detail.get(
                "platform"
            )
        )
    )


    current_platform_name = (
        related_name(
            detail.get(
                "platform"
            )
        )
    )


    if current_platform_id is None:

        action = "PATCH"
        create_patch_count += 1

    elif (
        current_platform_id
        == platform["id"]
    ):

        action = "REUSE"
        reuse_count += 1

    else:

        abort(
            f"{name}: unexpected "
            f"existing Platform "
            f"'{current_platform_name}'. "
            "Replacement/overwrite "
            "is blocked."
        )


    details[name] = {
        "device":
            detail,

        "etag":
            etag,

        "action":
            action,
    }


    print(
        f"{action:<6} "
        f"{name:<28} "
        f"{current_platform_name or 'NONE':<15}"
        f" -> Cisco NX-OS"
    )


print()
print("[7] CHANGE SUMMARY")

print(
    f"PATCH required : "
    f"{create_patch_count}"
)

print(
    f"REUSE          : "
    f"{reuse_count}"
)


if (
    create_patch_count
    + reuse_count
    != 16
):

    abort(
        "Assignment plan does not "
        "total 16 devices."
    )


if not args.apply:

    print()
    print("=" * 100)
    print(
        "BRK-B01 PLATFORM ASSIGNMENT "
        "PRECHECK: PASS"
    )
    print(
        "No NetBox objects were modified."
    )
    print(
        "No network configuration "
        "was deployed."
    )
    print("=" * 100)

    sys.exit(0)


# ============================================================
# APPLY
# ============================================================

print()
print("[8] PROTECTED PLATFORM PATCH")


patched = 0
reused = 0


for name in sorted(
    target_names
):

    state = details[name]

    device = state[
        "device"
    ]


    if (
        state["action"]
        == "REUSE"
    ):

        print(
            f"REUSE {name}"
        )

        reused += 1
        continue


    response = patch_platform(
        device,
        state["etag"],
        platform["id"],
    )


    request_id = (
        response.headers.get(
            "X-Request-ID"
        )
    )


    print(
        f"PATCH {name}"
        + (
            f"  request={request_id}"
            if request_id
            else ""
        )
    )

    patched += 1


# ============================================================
# Post-write validation
# ============================================================

print()
print("[9] POST-WRITE VALIDATION")


failures = []


for name in sorted(
    target_names
):

    original = (
        devices_by_name[name]
    )


    detail, _ = get_detail(
        "/api/dcim/devices/",
        original["id"],
    )


    actual_platform_id = (
        related_id(
            detail.get(
                "platform"
            )
        )
    )


    if (
        actual_platform_id
        != platform["id"]
    ):

        failures.append(
            f"{name}: Platform mismatch"
        )


if failures:

    print()

    for failure in failures:

        print(
            f"FAIL: {failure}"
        )

    abort(
        "Post-write validation failed."
    )


print(
    "PASS: all 16 BRK-B01 devices "
    "have Platform Cisco NX-OS"
)

print(
    f"PATCH operations : {patched}"
)

print(
    f"REUSE operations : {reused}"
)


print()
print("=" * 100)
print(
    "BRK-B01 PLATFORM ASSIGNMENT: PASS"
)
print(
    "Only the NetBox device.platform "
    "field was eligible for modification."
)
print("POST: DISABLED")
print("DELETE: DISABLED")
print(
    "No configuration was pushed "
    "to network devices."
)
print("=" * 100)
