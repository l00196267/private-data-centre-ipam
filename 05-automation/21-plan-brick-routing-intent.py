import ipaddress
import json
import os
import sys
from collections import Counter, defaultdict
from pathlib import Path

import requests
from dotenv import load_dotenv


BASE = Path(__file__).resolve().parent
PROJECT = BASE.parent

LINK_PLAN = (
    PROJECT
    / "08-evidence"
    / "logs"
    / "brick-b01-routed-links-plan.json"
)

JSON_OUT = (
    PROJECT
    / "08-evidence"
    / "logs"
    / "brick-b01-routing-intent.json"
)

TEXT_OUT = (
    PROJECT
    / "08-evidence"
    / "logs"
    / "brick-b01-routing-intent.txt"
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

if not LINK_PLAN.exists():
    abort(
        f"Routed-link plan missing: "
        f"{LINK_PLAN}"
    )


with LINK_PLAN.open(
    "r",
    encoding="utf-8",
) as handle:
    link_plan = json.load(handle)


session = requests.Session()

session.headers.update({
    "Authorization":
        f"Bearer {NETBOX_TOKEN}",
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


def related_id(value):

    if isinstance(value, dict):
        return value.get("id")

    return value


print("=" * 96)
print("BRK-B01 BGP / ECMP / BFD ROUTING INTENT PLANNER")
print("=" * 96)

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

ip_addresses = get_all(
    "/api/ipam/ip-addresses/"
)

prefixes = get_all(
    "/api/ipam/prefixes/"
)

asns = get_all(
    "/api/ipam/asns/"
)

vrfs = get_all(
    "/api/ipam/vrfs/"
)


print()
print("[1] CURRENT STATE")

print(f"Devices      : {len(devices)}")
print(f"Interfaces   : {len(interfaces)}")
print(f"IP Addresses : {len(ip_addresses)}")
print(f"Prefixes     : {len(prefixes)}")
print(f"ASNs         : {len(asns)}")
print(f"VRFs         : {len(vrfs)}")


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


# ============================================================
# ASN validation
# ============================================================

print()
print("[2] ASN FOUNDATION")


required_asns = {
    65001:
        "Fabric-A Spine",

    65002:
        "Fabric-B Spine",

    65111:
        "BRK-B01 ToR",
}


actual_asns = {
    int(item["asn"]):
        item
    for item in asns
}


for asn, description in (
    required_asns.items()
):

    if asn not in actual_asns:
        abort(
            f"Required AS{asn} missing."
        )

    print(
        f"PASS AS{asn:<5} "
        f"{description}"
    )


# ============================================================
# Existing /31 plan validation
# ============================================================

print()
print("[3] DIRECT EBGP LINK VALIDATION")


links = link_plan.get(
    "links",
    []
)


if len(links) != 28:
    abort(
        f"Expected 28 routed links, "
        f"found {len(links)}."
    )


existing_vrf_ips = {
    item["address"]
    for item in ip_addresses
    if related_id(
        item.get("vrf")
    ) == vrf_id
}


for link in links:

    for endpoint in (
        link["spine"],
        link["tor"],
    ):

        if (
            endpoint["ip"]
            not in existing_vrf_ips
        ):
            abort(
                f"Missing routed IP: "
                f"{endpoint['ip']}"
            )


print(
    "PASS: all 56 /31 interface "
    "addresses exist in underlay VRF"
)


# ============================================================
# Loopback architecture
# ============================================================

print()
print("[4] LOOPBACK ARCHITECTURE")


# Deliberately stays inside the already-approved
# 10.60.0.0/16 Fabric-A aggregate rather than
# introducing a new 10.80/10.90 network.
#
# 10.60.254.0/23 = 512 addresses, enough for the
# planned 320 fabric switches plus growth.
loopback_pool = ipaddress.ip_network(
    "10.60.254.0/23"
)


fabric_root = ipaddress.ip_network(
    "10.60.0.0/16"
)


if not loopback_pool.subnet_of(
    fabric_root
):
    abort(
        "Loopback pool is outside "
        "approved Fabric-A aggregate."
    )


target_vrf_networks = []

for item in prefixes:

    if (
        related_id(
            item.get("vrf")
        )
        != vrf_id
    ):
        continue

    target_vrf_networks.append(
        (
            item,
            ipaddress.ip_network(
                item["prefix"],
                strict=False,
            )
        )
    )


for item, existing in (
    target_vrf_networks
):

    if not existing.overlaps(
        loopback_pool
    ):
        continue

    # Parent aggregate overlap is intentional.
    if existing.supernet_of(
        loopback_pool
    ):
        continue

    if existing == loopback_pool:
        continue

    abort(
        "Unsafe loopback-pool overlap "
        f"with {existing}"
    )


print(
    "Loopback pool : "
    "10.60.254.0/23"
)

print(
    "Capacity      : 512 addresses"
)

print(
    "Purpose       : router-ID / "
    "stable routed endpoint"
)

print(
    "eBGP sessions : direct /31 only"
)


# ============================================================
# Deterministic BRK-B01 loopbacks
# ============================================================

print()
print("[5] BRK-B01 LOOPBACK PLAN")


device_names = [
    "dub-b01-spine-a",
    "dub-b01-spine-b",
]


tor_names = sorted({
    link["tor"]["device"]
    for link in links
})


if len(tor_names) != 14:
    abort(
        f"Expected 14 ToRs, "
        f"found {len(tor_names)}."
    )


device_names.extend(
    tor_names
)


host_addresses = list(
    loopback_pool.hosts()
)


loopbacks = {}


# Keep .1/.2 for BRK-B01 spines,
# and .11-.24 for its 14 ToRs.
loopbacks[
    "dub-b01-spine-a"
] = "10.60.254.1/32"

loopbacks[
    "dub-b01-spine-b"
] = "10.60.254.2/32"


for index, name in enumerate(
    tor_names,
    start=11,
):

    loopbacks[name] = (
        f"10.60.254.{index}/32"
    )


if len(loopbacks) != 16:
    abort(
        "Expected 16 loopback "
        "assignments."
    )


if len(set(
    loopbacks.values()
)) != 16:
    abort(
        "Duplicate loopback "
        "address detected."
    )


existing_addresses = {
    item["address"]
    for item in ip_addresses
}


collisions = (
    set(loopbacks.values())
    & existing_addresses
)


if collisions:

    abort(
        "Loopback IP collision: "
        + ", ".join(
            sorted(collisions)
        )
    )


for name in device_names:

    if name not in loopbacks:
        abort(
            f"Loopback missing for {name}"
        )

    print(
        f"{name:<28} "
        f"{loopbacks[name]}"
    )


# ============================================================
# BGP session intent
# ============================================================

print()
print("[6] EBGP SESSION INTENT")


sessions = []


for link in links:

    fabric = link["fabric"]

    if fabric == "A":
        spine_asn = 65001

    elif fabric == "B":
        spine_asn = 65002

    else:
        abort(
            f"Unexpected fabric: "
            f"{fabric}"
        )


    tor_asn = 65111


    spine_ip = str(
        ipaddress.ip_interface(
            link["spine"]["ip"]
        ).ip
    )

    tor_ip = str(
        ipaddress.ip_interface(
            link["tor"]["ip"]
        ).ip
    )


    session_intent = {
        "fabric": fabric,

        "prefix":
            link["prefix"],

        "spine": {
            "device":
                link["spine"]["device"],

            "interface":
                link["spine"][
                    "interface"
                ],

            "local_ip":
                spine_ip,

            "local_asn":
                spine_asn,

            "neighbor_ip":
                tor_ip,

            "remote_asn":
                tor_asn,
        },

        "tor": {
            "device":
                link["tor"]["device"],

            "interface":
                link["tor"][
                    "interface"
                ],

            "local_ip":
                tor_ip,

            "local_asn":
                tor_asn,

            "neighbor_ip":
                spine_ip,

            "remote_asn":
                spine_asn,
        },

        "address_family":
            "ipv4-unicast",

        "session_type":
            "ebgp-single-hop",

        "bfd":
            True,

        "enabled":
            True,
    }


    sessions.append(
        session_intent
    )


if len(sessions) != 28:
    abort(
        "Expected 28 eBGP sessions."
    )


sessions_by_tor = Counter(
    item["tor"]["device"]
    for item in sessions
)


for tor_name in tor_names:

    if sessions_by_tor[
        tor_name
    ] != 2:

        abort(
            f"{tor_name} does not "
            "have exactly two peers."
        )


print(
    "PASS: 28 direct eBGP "
    "sessions planned"
)

print(
    "PASS: every ToR has "
    "two spine neighbors"
)


# ============================================================
# ECMP policy
# ============================================================

print()
print("[7] ECMP / BFD POLICY")


routing_policy = {
    "protocol":
        "ebgp",

    "transport":
        "direct-connected-/31",

    "ebgp_multihop":
        False,

    "bfd":
        True,

    "maximum_paths":
        2,

    "ecmp":
        True,

    # The two spines intentionally use different ASNs.
    # The vendor template must therefore enable the
    # appropriate equivalent of multipath-relax if
    # required by the network OS.
    "multipath_relax_required":
        True,

    "advertise_point_to_point_links":
        False,

    "loopback_sessions":
        False,

    "loopback_purpose":
        "router-id-and-operational-reachability",
}


print(
    "eBGP single-hop           : ENABLED"
)

print(
    "BFD                       : ENABLED"
)

print(
    "ECMP maximum paths        : 2"
)

print(
    "Loopback BGP sessions     : DISABLED"
)

print(
    "Advertise /31 links       : NO"
)

print(
    "Multipath-relax intent    : YES"
)

print()
print(
    "NOTE: multipath-relax is recorded "
    "because Fabric-A and Fabric-B "
    "use different spine ASNs."
)


# ============================================================
# Evidence output
# ============================================================

payload = {
    "brick":
        "BRK-B01",

    "vrf":
        "DUB-FABRIC-UNDERLAY",

    "loopback_pool":
        str(loopback_pool),

    "loopbacks":
        loopbacks,

    "routing_policy":
        routing_policy,

    "sessions":
        sessions,

    "summary": {
        "devices":
            16,

        "loopbacks":
            16,

        "ebgp_sessions":
            28,

        "sessions_per_tor":
            2,

        "bfd_sessions":
            28,

        "ecmp_paths_per_tor":
            2,
    },
}


JSON_OUT.parent.mkdir(
    parents=True,
    exist_ok=True,
)


with JSON_OUT.open(
    "w",
    encoding="utf-8",
) as handle:

    json.dump(
        payload,
        handle,
        indent=2,
    )


text_lines = [
    "BRK-B01 ROUTING INTENT",
    "=" * 80,
    "",
    "VRF: DUB-FABRIC-UNDERLAY",
    "Loopback pool: 10.60.254.0/23",
    "",
    "Policy:",
    "  Protocol: eBGP",
    "  Transport: direct /31",
    "  BFD: enabled",
    "  ECMP: 2 paths",
    "  Loopback peering: disabled",
    "  Advertise P2P links: no",
    "  Multipath-relax intent: yes",
    "",
    "Loopbacks:",
]


for name in device_names:

    text_lines.append(
        f"  {name}: "
        f"{loopbacks[name]}"
    )


text_lines.append("")
text_lines.append("Sessions:")


for item in sessions:

    text_lines.append(
        "  "
        f"{item['fabric']} "
        f"{item['spine']['device']} "
        f"AS{item['spine']['local_asn']} "
        f"{item['spine']['local_ip']} "
        "<-> "
        f"{item['tor']['device']} "
        f"AS{item['tor']['local_asn']} "
        f"{item['tor']['local_ip']}"
    )


with TEXT_OUT.open(
    "w",
    encoding="utf-8",
) as handle:

    handle.write(
        "\n".join(text_lines)
    )


print()
print("[8] CAPACITY SUMMARY")

print("Devices          : 16")
print("Loopbacks        : 16")
print("eBGP sessions    : 28")
print("BFD sessions     : 28")
print("ECMP paths / ToR : 2")


print()
print("=" * 96)
print("BRK-B01 ROUTING INTENT PLAN: PASS")
print("No NetBox objects were created.")
print("No NetBox objects were modified.")
print("No NetBox objects were deleted.")
print(f"JSON evidence : {JSON_OUT}")
print(f"Text evidence : {TEXT_OUT}")
print("=" * 96)
