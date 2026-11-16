import ipaddress
import json
import os
import sys
from pathlib import Path

import requests
from dotenv import load_dotenv


BASE = Path(__file__).resolve().parent
PROJECT = BASE.parent

JSON_OUT = (
    PROJECT
    / "08-evidence"
    / "logs"
    / "brick-b01-routed-links-plan.json"
)

TEXT_OUT = (
    PROJECT
    / "08-evidence"
    / "logs"
    / "brick-b01-routed-links-plan.txt"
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


def abort(message):
    print()
    print(f"ERROR: {message}")
    sys.exit(1)


if not NETBOX_URL:
    abort("NETBOX_URL missing.")

if not NETBOX_TOKEN:
    abort("NETBOX_TOKEN missing.")


session = requests.Session()

session.headers.update({
    "Authorization": f"Bearer {NETBOX_TOKEN}",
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


def related_name(value):

    if not isinstance(value, dict):
        return value

    return (
        value.get("name")
        or value.get("display")
        or value.get("model")
    )


print("=" * 92)
print("BRK-B01 ROUTED LINK & INTERFACE ADDRESSING PLANNER")
print("=" * 92)

print()
print("MODE: READ-ONLY")
print("GET: ENABLED")
print("POST: DISABLED")
print("PATCH: DISABLED")
print("DELETE: DISABLED")


devices = get_all(
    "/api/dcim/devices/"
)

interfaces = get_all(
    "/api/dcim/interfaces/"
)

prefixes = get_all(
    "/api/ipam/prefixes/"
)

ip_addresses = get_all(
    "/api/ipam/ip-addresses/"
)

cables = get_all(
    "/api/dcim/cables/"
)

vrfs = get_all(
    "/api/ipam/vrfs/"
)


print()
print("[1] CURRENT STATE")

print(f"Devices      : {len(devices)}")
print(f"Interfaces   : {len(interfaces)}")
print(f"Prefixes     : {len(prefixes)}")
print(f"IP Addresses : {len(ip_addresses)}")
print(f"Cables       : {len(cables)}")
print(f"VRFs         : {len(vrfs)}")


vrf_matches = [
    item
    for item in vrfs
    if item["name"] == "DUB-FABRIC-UNDERLAY"
]

if len(vrf_matches) != 1:
    abort(
        "Expected exactly one "
        "DUB-FABRIC-UNDERLAY VRF."
    )

vrf = vrf_matches[0]
vrf_id = vrf["id"]


devices_by_name = {
    item["name"]: item
    for item in devices
}


spine_a_name = "dub-b01-spine-a"
spine_b_name = "dub-b01-spine-b"

if spine_a_name not in devices_by_name:
    abort("Spine-A missing.")

if spine_b_name not in devices_by_name:
    abort("Spine-B missing.")


tor_names = sorted([
    name
    for name in devices_by_name
    if name.startswith("dub-b01-r")
    and "-tor-" in name
])


if len(tor_names) != 14:
    abort(
        f"Expected 14 ToRs, "
        f"found {len(tor_names)}."
    )


print()
print("[2] TOPOLOGY DECISION")

print("BRK-B01 topology : dual-homed leaf/spine")
print("Spines           : 2")
print("ToRs             : 14")
print("Links per ToR    : 2")
print("Total links      : 28")

print()
print(
    "Fabric-A = links terminating "
    "on dub-b01-spine-a"
)

print(
    "Fabric-B = links terminating "
    "on dub-b01-spine-b"
)


interfaces_by_device_name = {}

for interface in interfaces:

    device = interface.get("device")

    if not isinstance(device, dict):
        continue

    device_name = device.get("name")

    if not device_name:
        continue

    interfaces_by_device_name[
        (
            device_name,
            interface["name"],
        )
    ] = interface


fabric_a_prefixes = sorted(
    [
        ipaddress.ip_network(
            item["prefix"]
        )
        for item in prefixes
        if item["prefix"].startswith(
            "10.60.1."
        )
        and item["prefix"].endswith(
            "/31"
        )
        and (
            item.get("vrf") or {}
        ).get("id") == vrf_id
    ],
    key=lambda net: int(
        net.network_address
    ),
)


fabric_b_prefixes = sorted(
    [
        ipaddress.ip_network(
            item["prefix"]
        )
        for item in prefixes
        if item["prefix"].startswith(
            "10.70.1."
        )
        and item["prefix"].endswith(
            "/31"
        )
        and (
            item.get("vrf") or {}
        ).get("id") == vrf_id
    ],
    key=lambda net: int(
        net.network_address
    ),
)


if len(fabric_a_prefixes) != 14:
    abort(
        f"Expected 14 Fabric-A /31s, "
        f"found {len(fabric_a_prefixes)}."
    )

if len(fabric_b_prefixes) != 14:
    abort(
        f"Expected 14 Fabric-B /31s, "
        f"found {len(fabric_b_prefixes)}."
    )


print()
print("[3] INTERFACE VALIDATION")


plans = []


for index, tor_name in enumerate(
    tor_names,
    start=1,
):

    spine_port = (
        f"Ethernet1/{index}"
    )

    tor_port_a = "Ethernet1/49"
    tor_port_b = "Ethernet1/50"


    required = [
        (
            spine_a_name,
            spine_port,
        ),
        (
            spine_b_name,
            spine_port,
        ),
        (
            tor_name,
            tor_port_a,
        ),
        (
            tor_name,
            tor_port_b,
        ),
    ]


    for key in required:

        if key not in (
            interfaces_by_device_name
        ):
            abort(
                f"Missing interface: "
                f"{key[0]} {key[1]}"
            )


    net_a = fabric_a_prefixes[
        index - 1
    ]

    net_b = fabric_b_prefixes[
        index - 1
    ]


    hosts_a = list(net_a.hosts())

    # Python considers both addresses usable
    # for RFC 3021 /31 networks.
    if len(hosts_a) != 2:
        hosts_a = [
            net_a.network_address,
            net_a.broadcast_address,
        ]


    hosts_b = list(net_b.hosts())

    if len(hosts_b) != 2:
        hosts_b = [
            net_b.network_address,
            net_b.broadcast_address,
        ]


    plan_a = {
        "fabric": "A",
        "prefix": str(net_a),

        "spine": {
            "device": spine_a_name,
            "interface": spine_port,
            "ip": (
                f"{hosts_a[0]}/31"
            ),
        },

        "tor": {
            "device": tor_name,
            "interface": tor_port_a,
            "ip": (
                f"{hosts_a[1]}/31"
            ),
        },
    }


    plan_b = {
        "fabric": "B",
        "prefix": str(net_b),

        "spine": {
            "device": spine_b_name,
            "interface": spine_port,
            "ip": (
                f"{hosts_b[0]}/31"
            ),
        },

        "tor": {
            "device": tor_name,
            "interface": tor_port_b,
            "ip": (
                f"{hosts_b[1]}/31"
            ),
        },
    }


    plans.append(plan_a)
    plans.append(plan_b)


print(
    "PASS: all required routed "
    "interfaces exist"
)


print()
print("[4] ROUTED LINK PLAN")


for plan in plans:

    print(
        f"{plan['fabric']} "
        f"{plan['prefix']:<18} "
        f"{plan['spine']['device']}:"
        f"{plan['spine']['interface']} "
        f"{plan['spine']['ip']} "
        f"<-> "
        f"{plan['tor']['device']}:"
        f"{plan['tor']['interface']} "
        f"{plan['tor']['ip']}"
    )


print()
print("[5] CAPACITY")

print(
    f"Routed links : {len(plans)}"
)

print(
    f"Interface IPs: "
    f"{len(plans) * 2}"
)

print(
    "Fabric-A    : 14 links / 28 IPs"
)

print(
    "Fabric-B    : 14 links / 28 IPs"
)


if len(plans) != 28:
    abort(
        f"Expected 28 routed links, "
        f"found {len(plans)}."
    )


desired_ips = set()

for plan in plans:

    desired_ips.add(
        plan["spine"]["ip"]
    )

    desired_ips.add(
        plan["tor"]["ip"]
    )


if len(desired_ips) != 56:
    abort(
        "Duplicate planned IP "
        "address detected."
    )


existing_addresses = {
    item["address"]
    for item in ip_addresses
}


collision = (
    desired_ips
    & existing_addresses
)


if collision:

    abort(
        "Planned routed IP already "
        "exists: "
        + ", ".join(
            sorted(collision)
        )
    )


print()
print(
    "PASS: 56 routed interface IPs "
    "are unique and currently unused"
)


JSON_OUT.parent.mkdir(
    parents=True,
    exist_ok=True,
)


payload = {
    "brick": "BRK-B01",
    "vrf": "DUB-FABRIC-UNDERLAY",
    "topology": "dual-homed-leaf-spine",
    "links": plans,
    "summary": {
        "links": 28,
        "fabric_a_links": 14,
        "fabric_b_links": 14,
        "interface_ips": 56,
    },
}


with JSON_OUT.open(
    "w",
    encoding="utf-8",
) as handle:

    json.dump(
        payload,
        handle,
        indent=2,
    )


with TEXT_OUT.open(
    "w",
    encoding="utf-8",
) as handle:

    for plan in plans:

        handle.write(
            f"{plan['fabric']} "
            f"{plan['prefix']} "
            f"{plan['spine']['device']} "
            f"{plan['spine']['interface']} "
            f"{plan['spine']['ip']} "
            f"<-> "
            f"{plan['tor']['device']} "
            f"{plan['tor']['interface']} "
            f"{plan['tor']['ip']}\n"
        )


print()
print("=" * 92)
print("BRK-B01 ROUTED LINK PLAN: PASS")
print("28 routed links validated.")
print("56 interface IP addresses validated.")
print("No cables were created.")
print("No IP addresses were created.")
print("No interfaces were modified.")
print("No NetBox objects were deleted.")
print(f"JSON evidence : {JSON_OUT}")
print(f"Text evidence : {TEXT_OUT}")
print("=" * 92)
