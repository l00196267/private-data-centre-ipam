import argparse
import ipaddress
import json
import os
import sys
from pathlib import Path

import requests
from dotenv import load_dotenv


BASE = Path(__file__).resolve().parent
PROJECT = BASE.parent

INTENT_FILE = (
    PROJECT
    / "08-evidence"
    / "logs"
    / "brick-b01-routing-intent.json"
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
        print(response.text[:4000])

        abort(
            f"POST {path} returned "
            f"HTTP {response.status_code}"
        )

    return response.json()


def related_id(value):

    if isinstance(value, dict):
        return value.get("id")

    return value


def choice_value(value):

    if isinstance(value, dict):
        return value.get("value")

    return value


def assigned_id(obj):

    value = obj.get(
        "assigned_object_id"
    )

    if value is not None:
        return value

    assigned = obj.get(
        "assigned_object"
    )

    if isinstance(
        assigned,
        dict,
    ):
        return assigned.get("id")

    return None


print("=" * 92)
print("BRK-B01 LOOPBACK0 DEPLOYMENT")
print("=" * 92)

print()

if args.apply:

    print("MODE: APPLY")
    print("Operations: GET / POST")

else:

    print("MODE: DRY-RUN")
    print("Operations: GET only")


print("PATCH: DISABLED")
print("DELETE: DISABLED")


devices = get_all(
    "/api/dcim/devices/"
)

interfaces = get_all(
    "/api/dcim/interfaces/"
)

ip_addresses = get_all(
    "/api/ipam/ip-addresses/"
)

prefixes = get_all(
    "/api/ipam/prefixes/"
)

vrfs = get_all(
    "/api/ipam/vrfs/"
)


print()
print("[1] CURRENT STATE")

print(
    f"Devices      : {len(devices)}"
)

print(
    f"Interfaces   : {len(interfaces)}"
)

print(
    f"IP Addresses : {len(ip_addresses)}"
)

print(
    f"Prefixes     : {len(prefixes)}"
)

print(
    f"VRFs         : {len(vrfs)}"
)


vrf_matches = [
    item
    for item in vrfs
    if item["name"]
    == "DUB-FABRIC-UNDERLAY"
]


if len(vrf_matches) != 1:

    abort(
        "Expected exactly one "
        "DUB-FABRIC-UNDERLAY VRF."
    )


vrf = vrf_matches[0]
vrf_id = vrf["id"]


loopbacks = intent.get(
    "loopbacks",
    {},
)


if len(loopbacks) != 16:

    abort(
        f"Expected 16 loopbacks, "
        f"found {len(loopbacks)}."
    )


devices_by_name = {
    item["name"]: item
    for item in devices
}


for device_name in loopbacks:

    if (
        device_name
        not in devices_by_name
    ):

        abort(
            f"Device missing: "
            f"{device_name}"
        )


print()
print("[2] DEVICE VALIDATION")

print(
    "PASS: all 16 BRK-B01 "
    "devices exist"
)


# ============================================================
# Prefix safety
# ============================================================

loopback_pool = ipaddress.ip_network(
    intent["loopback_pool"]
)


if str(loopback_pool) != (
    "10.60.254.0/23"
):

    abort(
        "Unexpected loopback pool."
    )


target_prefixes = [
    item
    for item in prefixes
    if related_id(
        item.get("vrf")
    ) == vrf_id
]


root_matches = [
    item
    for item in target_prefixes
    if item["prefix"]
    == "10.60.0.0/16"
]


if len(root_matches) != 1:

    abort(
        "Expected Fabric-A root "
        "10.60.0.0/16 in target VRF."
    )


pool_matches = [
    item
    for item in target_prefixes
    if item["prefix"]
    == str(loopback_pool)
]


if len(pool_matches) > 1:

    abort(
        "Duplicate loopback pool "
        "prefix detected."
    )


print()
print("[3] LOOPBACK PREFIX SAFETY")


if pool_matches:

    print(
        "REUSE PREFIX "
        "10.60.254.0/23"
    )

    prefix_create = 0
    prefix_reuse = 1

else:

    for item in target_prefixes:

        existing = ipaddress.ip_network(
            item["prefix"],
            strict=False,
        )

        if not existing.overlaps(
            loopback_pool
        ):
            continue

        if existing.supernet_of(
            loopback_pool
        ):
            continue

        abort(
            "Unsafe overlap with "
            f"{existing}"
        )


    print(
        "CREATE PREFIX "
        "10.60.254.0/23"
    )

    prefix_create = 1
    prefix_reuse = 0


# ============================================================
# Existing interface lookup
# ============================================================

interfaces_by_key = {}


for interface in interfaces:

    device = interface.get(
        "device"
    )

    if not isinstance(
        device,
        dict,
    ):
        continue

    device_name = device.get(
        "name"
    )

    if not device_name:
        continue

    interfaces_by_key[
        (
            device_name,
            interface["name"],
        )
    ] = interface


print()
print("[4] LOOPBACK0 INTERFACE SAFETY")


interface_create = 0
interface_reuse = 0


for device_name in sorted(
    loopbacks
):

    key = (
        device_name,
        "Loopback0",
    )

    existing = (
        interfaces_by_key.get(
            key
        )
    )


    if existing is None:

        print(
            f"CREATE INTERFACE "
            f"{device_name}:Loopback0"
        )

        interface_create += 1
        continue


    if (
        choice_value(
            existing.get("type")
        )
        != "virtual"
    ):

        abort(
            f"{device_name}:Loopback0 "
            "exists but is not virtual."
        )


    if (
        related_id(
            existing.get("vrf")
        )
        != vrf_id
    ):

        abort(
            f"{device_name}:Loopback0 "
            "exists in wrong VRF."
        )


    if not existing.get(
        "enabled",
        True,
    ):

        abort(
            f"{device_name}:Loopback0 "
            "exists but is disabled."
        )


    if existing.get(
        "cable"
    ):

        abort(
            f"{device_name}:Loopback0 "
            "unexpectedly has a cable."
        )


    print(
        f"REUSE INTERFACE "
        f"{device_name}:Loopback0"
    )

    interface_reuse += 1


# ============================================================
# IP safety
# ============================================================

print()
print("[5] LOOPBACK IP SAFETY")


ip_create = 0
ip_reuse = 0


for device_name in sorted(
    loopbacks
):

    desired_ip = (
        loopbacks[
            device_name
        ]
    )

    key = (
        device_name,
        "Loopback0",
    )

    interface = (
        interfaces_by_key.get(
            key
        )
    )


    matches = [
        item
        for item in ip_addresses
        if (
            item["address"]
            == desired_ip
            and related_id(
                item.get("vrf")
            ) == vrf_id
        )
    ]


    if len(matches) > 1:

        abort(
            f"Duplicate IP in VRF: "
            f"{desired_ip}"
        )


    if not matches:

        print(
            f"CREATE IP "
            f"{desired_ip} -> "
            f"{device_name}:Loopback0"
        )

        ip_create += 1
        continue


    if interface is None:

        abort(
            f"{desired_ip} already "
            "exists but Loopback0 "
            "does not yet exist."
        )


    existing_ip = matches[0]


    if (
        existing_ip.get(
            "assigned_object_type"
        )
        != "dcim.interface"
    ):

        abort(
            f"{desired_ip} exists "
            "with wrong object type."
        )


    if (
        assigned_id(
            existing_ip
        )
        != interface["id"]
    ):

        abort(
            f"{desired_ip} exists "
            "on wrong interface."
        )


    if (
        choice_value(
            existing_ip.get("role")
        )
        != "loopback"
    ):

        abort(
            f"{desired_ip} exists "
            "without loopback role."
        )


    print(
        f"REUSE IP {desired_ip}"
    )

    ip_reuse += 1


# Block unexpected IPs already attached
# to existing Loopback0 interfaces.

for device_name in sorted(
    loopbacks
):

    interface = (
        interfaces_by_key.get(
            (
                device_name,
                "Loopback0",
            )
        )
    )


    if interface is None:
        continue


    desired_ip = (
        loopbacks[
            device_name
        ]
    )


    unexpected = [
        item["address"]
        for item in ip_addresses
        if (
            assigned_id(item)
            == interface["id"]
            and item[
                "assigned_object_type"
            ]
            == "dcim.interface"
            and item["address"]
            != desired_ip
        )
    ]


    if unexpected:

        abort(
            f"{device_name}:Loopback0 "
            "has unexpected IPs: "
            + ", ".join(
                unexpected
            )
        )


print()
print("[6] CHANGE SUMMARY")

print(
    f"Prefix create     : "
    f"{prefix_create}"
)

print(
    f"Prefix reuse      : "
    f"{prefix_reuse}"
)

print(
    f"Interfaces create : "
    f"{interface_create}"
)

print(
    f"Interfaces reuse  : "
    f"{interface_reuse}"
)

print(
    f"IPs create        : "
    f"{ip_create}"
)

print(
    f"IPs reuse         : "
    f"{ip_reuse}"
)


if not args.apply:

    print()
    print("=" * 92)
    print(
        "BRK-B01 LOOPBACK0 "
        "PRECHECK: PASS"
    )
    print(
        "No prefixes were created."
    )
    print(
        "No interfaces were created."
    )
    print(
        "No IP addresses were created."
    )
    print(
        "No objects were modified."
    )
    print(
        "No objects were deleted."
    )
    print("=" * 92)

    sys.exit(0)


# ============================================================
# APPLY PREFIX
# ============================================================

print()
print("[7] PREFIX APPLY")


if not pool_matches:

    post(
        "/api/ipam/prefixes/",
        {
            "prefix":
                str(loopback_pool),

            "vrf":
                vrf_id,

            "status":
                "active",

            "description":
                (
                    "BRK fabric "
                    "loopback address pool"
                ),
        },
    )

    print(
        "CREATE PREFIX "
        "10.60.254.0/23"
    )

else:

    print(
        "REUSE PREFIX "
        "10.60.254.0/23"
    )


# ============================================================
# APPLY INTERFACES
# ============================================================

print()
print("[8] LOOPBACK0 INTERFACE APPLY")


for device_name in sorted(
    loopbacks
):

    key = (
        device_name,
        "Loopback0",
    )

    existing = (
        interfaces_by_key.get(
            key
        )
    )


    if existing:

        print(
            f"REUSE INTERFACE "
            f"{device_name}:Loopback0"
        )

        continue


    device = (
        devices_by_name[
            device_name
        ]
    )


    created = post(
        "/api/dcim/interfaces/",
        {
            "device":
                device["id"],

            "name":
                "Loopback0",

            "type":
                "virtual",

            "vrf":
                vrf_id,

            "enabled":
                True,

            "description":
                (
                    "BRK-B01 routing "
                    "loopback / router ID"
                ),
        },
    )


    interfaces_by_key[
        key
    ] = created


    print(
        f"CREATE INTERFACE "
        f"{device_name}:Loopback0"
    )


# Refresh
interfaces = get_all(
    "/api/dcim/interfaces/"
)

interfaces_by_key = {}


for interface in interfaces:

    device = interface.get(
        "device"
    )

    if not isinstance(
        device,
        dict,
    ):
        continue

    if not device.get("name"):
        continue

    interfaces_by_key[
        (
            device["name"],
            interface["name"],
        )
    ] = interface


# ============================================================
# APPLY IPS
# ============================================================

print()
print("[9] LOOPBACK IP APPLY")


ip_addresses = get_all(
    "/api/ipam/ip-addresses/"
)


for device_name in sorted(
    loopbacks
):

    desired_ip = (
        loopbacks[
            device_name
        ]
    )

    interface = (
        interfaces_by_key[
            (
                device_name,
                "Loopback0",
            )
        ]
    )


    matches = [
        item
        for item in ip_addresses
        if (
            item["address"]
            == desired_ip
            and related_id(
                item.get("vrf")
            ) == vrf_id
        )
    ]


    if matches:

        print(
            f"REUSE IP {desired_ip}"
        )

        continue


    created = post(
        "/api/ipam/ip-addresses/",
        {
            "address":
                desired_ip,

            "vrf":
                vrf_id,

            "status":
                "active",

            "role":
                "loopback",

            "assigned_object_type":
                "dcim.interface",

            "assigned_object_id":
                interface["id"],

            "description":
                (
                    f"{device_name} "
                    "routing loopback"
                ),
        },
    )


    ip_addresses.append(
        created
    )


    print(
        f"CREATE IP "
        f"{desired_ip} -> "
        f"{device_name}:Loopback0"
    )


# ============================================================
# POST-WRITE VALIDATION
# ============================================================

print()
print("[10] POST-WRITE VALIDATION")


final_prefixes = get_all(
    "/api/ipam/prefixes/"
)

final_interfaces = get_all(
    "/api/dcim/interfaces/"
)

final_ips = get_all(
    "/api/ipam/ip-addresses/"
)


final_interfaces_by_key = {}


for interface in final_interfaces:

    device = interface.get(
        "device"
    )

    if not isinstance(
        device,
        dict,
    ):
        continue

    if not device.get("name"):
        continue

    final_interfaces_by_key[
        (
            device["name"],
            interface["name"],
        )
    ] = interface


final_pool_matches = [
    item
    for item in final_prefixes
    if (
        item["prefix"]
        == "10.60.254.0/23"
        and related_id(
            item.get("vrf")
        ) == vrf_id
    )
]


failures = []


if len(
    final_pool_matches
) != 1:

    failures.append(
        "Loopback pool missing "
        "or duplicated."
    )


for device_name in sorted(
    loopbacks
):

    key = (
        device_name,
        "Loopback0",
    )


    interface = (
        final_interfaces_by_key.get(
            key
        )
    )


    if interface is None:

        failures.append(
            f"{device_name}: "
            "Loopback0 missing"
        )

        continue


    if (
        choice_value(
            interface.get("type")
        )
        != "virtual"
    ):

        failures.append(
            f"{device_name}: "
            "Loopback0 wrong type"
        )


    if (
        related_id(
            interface.get("vrf")
        )
        != vrf_id
    ):

        failures.append(
            f"{device_name}: "
            "Loopback0 wrong VRF"
        )


    desired_ip = (
        loopbacks[
            device_name
        ]
    )


    matches = [
        item
        for item in final_ips
        if (
            item["address"]
            == desired_ip
            and related_id(
                item.get("vrf")
            ) == vrf_id
        )
    ]


    if len(matches) != 1:

        failures.append(
            f"{desired_ip}: "
            "missing or duplicate"
        )

        continue


    if (
        assigned_id(
            matches[0]
        )
        != interface["id"]
    ):

        failures.append(
            f"{desired_ip}: "
            "wrong interface"
        )


    if (
        choice_value(
            matches[0].get("role")
        )
        != "loopback"
    ):

        failures.append(
            f"{desired_ip}: "
            "wrong IP role"
        )


if failures:

    print()
    print(
        "BRK-B01 LOOPBACK0 "
        "DEPLOYMENT: FAIL"
    )

    for failure in failures:

        print(
            f"- {failure}"
        )

    sys.exit(1)


print(
    "PASS: loopback prefix exists"
)

print(
    "PASS: all 16 Loopback0 "
    "interfaces exist"
)

print(
    "PASS: all 16 loopback /32 "
    "addresses exist"
)

print(
    "PASS: all loopback IPs are "
    "assigned to expected devices"
)

print()
print(
    f"Final interfaces   : "
    f"{len(final_interfaces)}"
)

print(
    f"Final IP addresses : "
    f"{len(final_ips)}"
)

print(
    f"Final prefixes     : "
    f"{len(final_prefixes)}"
)


print()
print("=" * 92)
print(
    "BRK-B01 LOOPBACK0 "
    "DEPLOYMENT: PASS"
)
print(
    "No PATCH operations were performed."
)
print(
    "No DELETE operations were performed."
)
print("=" * 92)
