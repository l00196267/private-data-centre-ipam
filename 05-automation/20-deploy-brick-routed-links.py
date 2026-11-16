import argparse
import json
import os
import sys
from pathlib import Path

import requests
from dotenv import load_dotenv


BASE = Path(__file__).resolve().parent
PROJECT = BASE.parent

PLAN_FILE = (
    PROJECT
    / "08-evidence"
    / "logs"
    / "brick-b01-routed-links-plan.json"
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

if not PLAN_FILE.exists():
    abort(
        f"Plan missing: {PLAN_FILE}"
    )


with PLAN_FILE.open(
    "r",
    encoding="utf-8",
) as handle:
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


def vrf_id_of(obj):

    return related_id(
        obj.get("vrf")
    )


def assigned_id(obj):

    value = obj.get(
        "assigned_object_id"
    )

    if value is not None:
        return value

    assigned = obj.get(
        "assigned_object"
    )

    if isinstance(assigned, dict):
        return assigned.get("id")

    return None


print("=" * 92)
print("BRK-B01 ROUTED LINKS DEPLOYMENT")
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


# ============================================================
# Current state
# ============================================================

interfaces = get_all(
    "/api/dcim/interfaces/"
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

prefixes = get_all(
    "/api/ipam/prefixes/"
)


print()
print("[1] CURRENT STATE")

print(
    f"Interfaces   : {len(interfaces)}"
)

print(
    f"IP Addresses : {len(ip_addresses)}"
)

print(
    f"Cables       : {len(cables)}"
)

print(
    f"Prefixes     : {len(prefixes)}"
)


vrf_matches = [
    item
    for item in vrfs
    if item["name"]
    == "DUB-FABRIC-UNDERLAY"
]


if len(vrf_matches) != 1:
    abort(
        "DUB-FABRIC-UNDERLAY "
        "VRF missing or duplicated."
    )


vrf = vrf_matches[0]
vrf_id = vrf["id"]


# ============================================================
# Interface lookup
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

    name = device.get("name")

    if not name:
        continue

    interfaces_by_key[
        (
            name,
            interface["name"],
        )
    ] = interface


# ============================================================
# Validate plan
# ============================================================

links = plan.get(
    "links",
    []
)


if len(links) != 28:
    abort(
        f"Expected 28 links, "
        f"found {len(links)}."
    )


print()
print("[2] PLAN VALIDATION")

print(
    "PASS: 28 routed links loaded"
)


desired_ip_count = 0


for link in links:

    for side in (
        "spine",
        "tor",
    ):

        endpoint = link[side]

        key = (
            endpoint["device"],
            endpoint["interface"],
        )

        if key not in interfaces_by_key:

            abort(
                "Missing interface: "
                f"{key[0]} {key[1]}"
            )

        desired_ip_count += 1


if desired_ip_count != 56:
    abort(
        f"Expected 56 IP assignments, "
        f"found {desired_ip_count}."
    )


print(
    "PASS: all 56 endpoint "
    "interfaces exist"
)


# ============================================================
# Cable safety
# ============================================================

print()
print("[3] CABLE SAFETY PRECHECK")


cable_create = 0
cable_reuse = 0


for link in links:

    a = interfaces_by_key[
        (
            link["spine"]["device"],
            link["spine"]["interface"],
        )
    ]

    b = interfaces_by_key[
        (
            link["tor"]["device"],
            link["tor"]["interface"],
        )
    ]


    a_cable = related_id(
        a.get("cable")
    )

    b_cable = related_id(
        b.get("cable")
    )


    if (
        a_cable is None
        and b_cable is None
    ):

        print(
            "CREATE CABLE "
            f"{link['spine']['device']}:"
            f"{link['spine']['interface']} "
            "<-> "
            f"{link['tor']['device']}:"
            f"{link['tor']['interface']}"
        )

        cable_create += 1
        continue


    if (
        a_cable is None
        or b_cable is None
    ):

        abort(
            "Unsafe partial cabling detected: "
            f"{link['prefix']}"
        )


    if a_cable != b_cable:

        abort(
            "Endpoints are already connected "
            "to different cables: "
            f"{link['prefix']}"
        )


    a_peers = {
        item.get("id")
        for item in (
            a.get("link_peers")
            or []
        )
        if isinstance(
            item,
            dict,
        )
    }


    b_peers = {
        item.get("id")
        for item in (
            b.get("link_peers")
            or []
        )
        if isinstance(
            item,
            dict,
        )
    }


    if (
        b["id"] not in a_peers
        or a["id"] not in b_peers
    ):

        abort(
            "Existing cable does not "
            "connect expected peers: "
            f"{link['prefix']}"
        )


    print(
        f"REUSE CABLE {link['prefix']}"
    )

    cable_reuse += 1


# ============================================================
# IP safety
# ============================================================

print()
print("[4] IP ADDRESS SAFETY PRECHECK")


def find_ip(
    address,
):

    matches = [
        item
        for item in ip_addresses
        if item["address"] == address
        and vrf_id_of(item) == vrf_id
    ]

    if len(matches) > 1:
        abort(
            f"Duplicate address in VRF: "
            f"{address}"
        )

    return (
        matches[0]
        if matches
        else None
    )


ip_create = 0
ip_reuse = 0


for link in links:

    for side in (
        "spine",
        "tor",
    ):

        endpoint = link[side]

        interface = (
            interfaces_by_key[
                (
                    endpoint["device"],
                    endpoint[
                        "interface"
                    ],
                )
            ]
        )


        existing = find_ip(
            endpoint["ip"]
        )


        if existing is None:

            print(
                "CREATE IP "
                f"{endpoint['ip']} -> "
                f"{endpoint['device']}:"
                f"{endpoint['interface']}"
            )

            ip_create += 1
            continue


        if (
            existing.get(
                "assigned_object_type"
            )
            != "dcim.interface"
        ):

            abort(
                f"{endpoint['ip']} exists "
                "but is assigned to a "
                "different object type."
            )


        if (
            assigned_id(existing)
            != interface["id"]
        ):

            abort(
                f"{endpoint['ip']} exists "
                "but is assigned to the "
                "wrong interface."
            )


        print(
            f"REUSE IP {endpoint['ip']}"
        )

        ip_reuse += 1


print()
print("[5] CHANGE SUMMARY")

print(
    f"Cables create : {cable_create}"
)

print(
    f"Cables reuse  : {cable_reuse}"
)

print(
    f"IPs create    : {ip_create}"
)

print(
    f"IPs reuse     : {ip_reuse}"
)


if not args.apply:

    print()
    print("=" * 92)
    print(
        "BRK-B01 ROUTED LINKS "
        "PRECHECK: PASS"
    )
    print(
        "No cables were created."
    )
    print(
        "No IP addresses were created."
    )
    print(
        "No interfaces were modified."
    )
    print(
        "No objects were deleted."
    )
    print("=" * 92)

    sys.exit(0)


# ============================================================
# APPLY CABLES
# ============================================================

print()
print("[6] CABLE APPLY")


for index, link in enumerate(
    links,
    start=1,
):

    a = interfaces_by_key[
        (
            link["spine"]["device"],
            link["spine"]["interface"],
        )
    ]

    b = interfaces_by_key[
        (
            link["tor"]["device"],
            link["tor"]["interface"],
        )
    ]


    a_cable = related_id(
        a.get("cable")
    )

    b_cable = related_id(
        b.get("cable")
    )


    if (
        a_cable is not None
        and a_cable == b_cable
    ):

        print(
            f"REUSE CABLE {link['prefix']}"
        )

        continue


    label = (
        f"BRK-B01-{link['fabric']}-"
        f"{index:02d}"
    )


    post(
        "/api/dcim/cables/",
        {
            "a_terminations": [
                {
                    "object_type":
                        "dcim.interface",
                    "object_id":
                        a["id"],
                }
            ],
            "b_terminations": [
                {
                    "object_type":
                        "dcim.interface",
                    "object_id":
                        b["id"],
                }
            ],
            "status": "connected",
            "type": "smf-os2",
            "label": label,
            "description": (
                "BRK-B01 routed fabric "
                f"{link['fabric']} link "
                f"{link['prefix']}"
            ),
        },
    )


    print(
        f"CREATE CABLE {label}"
    )


# Refresh interfaces after cabling.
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
# APPLY IPs
# ============================================================

print()
print("[7] IP ADDRESS APPLY")


ip_addresses = get_all(
    "/api/ipam/ip-addresses/"
)


for link in links:

    for side in (
        "spine",
        "tor",
    ):

        endpoint = link[side]

        interface = (
            interfaces_by_key[
                (
                    endpoint["device"],
                    endpoint[
                        "interface"
                    ],
                )
            ]
        )


        existing = find_ip(
            endpoint["ip"]
        )


        if existing:

            print(
                f"REUSE IP "
                f"{endpoint['ip']}"
            )

            continue


        post(
            "/api/ipam/ip-addresses/",
            {
                "address":
                    endpoint["ip"],

                "vrf":
                    vrf_id,

                "status":
                    "active",

                "assigned_object_type":
                    "dcim.interface",

                "assigned_object_id":
                    interface["id"],

                "description": (
                    f"BRK-B01 Fabric-"
                    f"{link['fabric']} "
                    f"routed link "
                    f"{link['prefix']}"
                ),
            },
        )


        print(
            "CREATE IP "
            f"{endpoint['ip']} -> "
            f"{endpoint['device']}:"
            f"{endpoint['interface']}"
        )


        # Keep local lookup current.
        ip_addresses.append({
            "address":
                endpoint["ip"],
            "vrf": {
                "id": vrf_id,
            },
            "assigned_object_type":
                "dcim.interface",
            "assigned_object_id":
                interface["id"],
        })


# ============================================================
# POST-WRITE VALIDATION
# ============================================================

print()
print("[8] POST-WRITE VALIDATION")


final_interfaces = get_all(
    "/api/dcim/interfaces/"
)

final_ips = get_all(
    "/api/ipam/ip-addresses/"
)

final_cables = get_all(
    "/api/dcim/cables/"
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


failures = []


for link in links:

    a = final_interfaces_by_key[
        (
            link["spine"]["device"],
            link["spine"]["interface"],
        )
    ]

    b = final_interfaces_by_key[
        (
            link["tor"]["device"],
            link["tor"]["interface"],
        )
    ]


    a_cable = related_id(
        a.get("cable")
    )

    b_cable = related_id(
        b.get("cable")
    )


    if (
        a_cable is None
        or b_cable is None
        or a_cable != b_cable
    ):

        failures.append(
            f"{link['prefix']}: "
            "cable mismatch"
        )


    for side in (
        "spine",
        "tor",
    ):

        endpoint = link[side]

        interface = (
            final_interfaces_by_key[
                (
                    endpoint["device"],
                    endpoint[
                        "interface"
                    ],
                )
            ]
        )


        matches = [
            item
            for item in final_ips
            if (
                item["address"]
                == endpoint["ip"]
                and vrf_id_of(item)
                == vrf_id
            )
        ]


        if len(matches) != 1:

            failures.append(
                f"{endpoint['ip']}: "
                "missing or duplicate"
            )

            continue


        if (
            assigned_id(matches[0])
            != interface["id"]
        ):

            failures.append(
                f"{endpoint['ip']}: "
                "wrong interface"
            )


if failures:

    print()
    print(
        "BRK-B01 ROUTED LINKS "
        "DEPLOYMENT: FAIL"
    )

    for failure in failures:
        print(
            f"- {failure}"
        )

    sys.exit(1)


print(
    "PASS: all 28 routed cables exist"
)

print(
    "PASS: all 56 routed IPs exist"
)

print(
    "PASS: every routed IP is assigned "
    "to the expected interface"
)


print()
print(
    f"Final cables       : "
    f"{len(final_cables)}"
)

print(
    f"Final IP addresses : "
    f"{len(final_ips)}"
)


print()
print("=" * 92)
print(
    "BRK-B01 ROUTED LINKS "
    "DEPLOYMENT: PASS"
)
print(
    "No PATCH operations were performed."
)
print(
    "No DELETE operations were performed."
)
print("=" * 92)
