import ipaddress
import json
import os
import sys
from pathlib import Path

import requests
import yaml
from dotenv import load_dotenv


BASE = Path(__file__).resolve().parent
PROJECT = BASE.parent

CONFIG = (
    BASE
    / "config"
    / "ipam-routing-foundation.yaml"
)

JSON_OUT = (
    PROJECT
    / "08-evidence"
    / "logs"
    / "ipam-routing-foundation-plan.json"
)

TEXT_OUT = (
    PROJECT
    / "08-evidence"
    / "logs"
    / "ipam-routing-foundation-plan.txt"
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

if not CONFIG.exists():
    abort(f"Missing configuration: {CONFIG}")


with CONFIG.open(
    "r",
    encoding="utf-8",
) as handle:
    config = yaml.safe_load(handle)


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


print("=" * 94)
print("IPAM ROUTING FOUNDATION PLANNER")
print("=" * 94)

print()
print("MODE: READ-ONLY / DRY-RUN")
print("GET: ENABLED")
print("POST: DISABLED")
print("PATCH: DISABLED")
print("DELETE: DISABLED")


# ----------------------------------------------------------
# Current state
# ----------------------------------------------------------

print()
print("[1] CURRENT NETBOX STATE")


vrfs = get_all(
    "/api/ipam/vrfs/"
)

rirs = get_all(
    "/api/ipam/rirs/"
)

asn_ranges = get_all(
    "/api/ipam/asn-ranges/"
)

asns = get_all(
    "/api/ipam/asns/"
)

prefixes = get_all(
    "/api/ipam/prefixes/"
)


print(f"VRFs       : {len(vrfs)}")
print(f"RIRs       : {len(rirs)}")
print(f"ASN Ranges : {len(asn_ranges)}")
print(f"ASNs       : {len(asns)}")
print(f"Prefixes   : {len(prefixes)}")


# ----------------------------------------------------------
# Foundation objects
# ----------------------------------------------------------

print()
print("[2] FOUNDATION OBJECT PLAN")


existing_vrf_names = {
    item["name"]
    for item in vrfs
}

existing_rir_slugs = {
    item["slug"]
    for item in rirs
}

existing_range_slugs = {
    item["slug"]
    for item in asn_ranges
}

existing_asns = {
    int(item["asn"])
    for item in asns
}


vrf_name = config["vrf"]["name"]

rir = config["rir"]

asn_cfg = config["asn"]


print(
    f"{'REUSE' if vrf_name in existing_vrf_names else 'CREATE'} "
    f"VRF {vrf_name}"
)

print(
    f"{'REUSE' if rir['slug'] in existing_rir_slugs else 'CREATE'} "
    f"RIR {rir['name']}"
)

print(
    f"{'REUSE' if asn_cfg['range_slug'] in existing_range_slugs else 'CREATE'} "
    f"ASN Range "
    f"{asn_cfg['start']}-{asn_cfg['end']}"
)


# ----------------------------------------------------------
# ASN strategy
# ----------------------------------------------------------

print()
print("[3] PRIVATE ASN STRATEGY")


brick_order = config[
    "brick_order"
]


if len(brick_order) != 20:
    abort(
        f"Expected 20 Bricks; "
        f"found {len(brick_order)}."
    )


planned_asns = []


planned_asns.append({
    "asn": int(
        asn_cfg["spine_a"]
    ),
    "purpose": "Fabric-A Spine",
})

planned_asns.append({
    "asn": int(
        asn_cfg["spine_b"]
    ),
    "purpose": "Fabric-B Spine",
})


brick_asn_start = int(
    asn_cfg["brick_tor_start"]
)


for index, brick in enumerate(
    brick_order
):

    planned_asns.append({
        "asn": (
            brick_asn_start
            + index
        ),
        "purpose": (
            f"{brick} ToR"
        ),
        "brick": brick,
    })


for item in planned_asns:

    number = item["asn"]

    if not (
        int(asn_cfg["start"])
        <= number
        <= int(asn_cfg["end"])
    ):
        abort(
            f"ASN {number} falls outside "
            f"planned range."
        )

    state = (
        "REUSE"
        if number in existing_asns
        else "CREATE"
    )

    print(
        f"{state:<6} "
        f"AS{number:<6} "
        f"{item['purpose']}"
    )


print()
print(
    f"Planned ASNs: "
    f"{len(planned_asns)}"
)


# ----------------------------------------------------------
# Fabric hierarchy
# ----------------------------------------------------------

print()
print("[4] FABRIC PREFIX HIERARCHY")


brick_prefix_length = int(
    config["brick_prefix_length"]
)

link_prefix_length = int(
    config["link_prefix_length"]
)

links_per_brick = int(
    config[
        "links_per_brick_per_fabric"
    ]
)

spare_links = int(
    config[
        "spare_links_per_brick_per_fabric"
    ]
)


planned_prefixes = []

fabric_summary = {}


for fabric_name, definition in (
    config["fabrics"].items()
):

    root = ipaddress.ip_network(
        definition["prefix"]
    )


    brick_subnets = list(
        root.subnets(
            new_prefix=brick_prefix_length
        )
    )


    if len(brick_subnets) < 20:
        abort(
            f"{fabric_name}: insufficient "
            f"/{brick_prefix_length} capacity."
        )


    fabric_summary[fabric_name] = {
        "root": str(root),
        "bricks": {},
    }


    planned_prefixes.append({
        "prefix": str(root),
        "type": "fabric_container",
        "fabric": fabric_name,
        "status": "container",
    })


    for index, brick in enumerate(
        brick_order
    ):

        brick_prefix = (
            brick_subnets[index]
        )


        links = list(
            brick_prefix.subnets(
                new_prefix=link_prefix_length
            )
        )


        required = (
            links_per_brick
            + spare_links
        )


        if len(links) != required:

            abort(
                f"{brick} {fabric_name}: "
                f"expected {required} "
                f"/{link_prefix_length}s, "
                f"found {len(links)}."
            )


        used_links = (
            links[:links_per_brick]
        )

        spare = (
            links[links_per_brick:]
        )


        fabric_summary[
            fabric_name
        ]["bricks"][brick] = {
            "prefix": str(
                brick_prefix
            ),
            "used_links": [
                str(item)
                for item in used_links
            ],
            "spare_links": [
                str(item)
                for item in spare
            ],
        }


        planned_prefixes.append({
            "prefix": str(
                brick_prefix
            ),
            "type": "brick_container",
            "fabric": fabric_name,
            "brick": brick,
            "status": "container",
        })


        for link_index, link in enumerate(
            used_links,
            start=1,
        ):

            planned_prefixes.append({
                "prefix": str(link),
                "type": "routed_link",
                "fabric": fabric_name,
                "brick": brick,
                "link": link_index,
                "status": "reserved",
            })


print(
    "Fabric-A root : "
    + config[
        "fabrics"
    ]["fabric_a"]["prefix"]
)

print(
    "Fabric-B root : "
    + config[
        "fabrics"
    ]["fabric_b"]["prefix"]
)


# ----------------------------------------------------------
# Critical known mapping validation
# ----------------------------------------------------------

print()
print("[5] BRK-B01 ARCHITECTURE CHECK")


b01_a = (
    fabric_summary[
        "fabric_a"
    ]["bricks"][
        "BRK-B01"
    ]["prefix"]
)

b01_b = (
    fabric_summary[
        "fabric_b"
    ]["bricks"][
        "BRK-B01"
    ]["prefix"]
)


print(
    f"BRK-B01 Fabric-A : {b01_a}"
)

print(
    f"BRK-B01 Fabric-B : {b01_b}"
)


if b01_a != "10.60.1.64/27":
    abort(
        "BRK-B01 Fabric-A mapping changed."
    )

if b01_b != "10.70.1.64/27":
    abort(
        "BRK-B01 Fabric-B mapping changed."
    )


print(
    "PASS: BRK-B01 mapping matches "
    "validated Brick architecture."
)


# ----------------------------------------------------------
# Capacity
# ----------------------------------------------------------

print()
print("[6] CAPACITY VALIDATION")


fabric_roots = 2

brick_containers = (
    len(brick_order) * 2
)

routed_links = (
    len(brick_order)
    * 2
    * links_per_brick
)

spare_link_prefixes = (
    len(brick_order)
    * 2
    * spare_links
)


print(
    f"Fabric containers    : "
    f"{fabric_roots}"
)

print(
    f"Brick /27 containers : "
    f"{brick_containers}"
)

print(
    f"Routed /31 links     : "
    f"{routed_links}"
)

print(
    f"Reserved spare /31s  : "
    f"{spare_link_prefixes}"
)

print(
    f"Prefix objects plan  : "
    f"{len(planned_prefixes)}"
)


if routed_links != 560:
    abort(
        f"Expected 560 routed links; "
        f"calculated {routed_links}."
    )


if spare_link_prefixes != 80:
    abort(
        f"Expected 80 spare /31s; "
        f"calculated "
        f"{spare_link_prefixes}."
    )


# ----------------------------------------------------------
# Existing exact-prefix collision check
# ----------------------------------------------------------

print()
print("[7] CURRENT PREFIX COLLISION CHECK")


existing_prefix_strings = {
    item["prefix"]
    for item in prefixes
}


exact_existing = []


for item in planned_prefixes:

    if (
        item["prefix"]
        in existing_prefix_strings
    ):
        exact_existing.append(
            item["prefix"]
        )


if exact_existing:

    for prefix in exact_existing:
        print(
            f"EXISTS: {prefix}"
        )

else:
    print(
        "PASS: no planned Fabric prefix "
        "already exists in current NetBox."
    )


# ----------------------------------------------------------
# Route Target decision
# ----------------------------------------------------------

print()
print("[8] ROUTE TARGET DECISION")

print(
    "NOT PLANNED for the routed underlay."
)

print(
    "Reason: Route Targets will be "
    "reserved for a future L3VPN/"
    "route-leaking requirement."
)


# ----------------------------------------------------------
# Evidence
# ----------------------------------------------------------

result = {
    "mode": "READ-ONLY",
    "vrf": config["vrf"],
    "rir": config["rir"],
    "asn_range": {
        "name": asn_cfg[
            "range_name"
        ],
        "slug": asn_cfg[
            "range_slug"
        ],
        "start": int(
            asn_cfg["start"]
        ),
        "end": int(
            asn_cfg["end"]
        ),
    },
    "planned_asns": planned_asns,
    "fabrics": fabric_summary,
    "summary": {
        "bricks": len(
            brick_order
        ),
        "planned_asns": len(
            planned_asns
        ),
        "fabric_roots": (
            fabric_roots
        ),
        "brick_containers": (
            brick_containers
        ),
        "routed_links": (
            routed_links
        ),
        "spare_link_prefixes": (
            spare_link_prefixes
        ),
        "planned_prefix_objects": (
            len(planned_prefixes)
        ),
        "exact_existing_prefixes": (
            exact_existing
        ),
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
        result,
        handle,
        indent=2,
    )


with TEXT_OUT.open(
    "w",
    encoding="utf-8",
) as handle:

    handle.write(
        "IPAM ROUTING FOUNDATION PLAN\n"
    )

    handle.write(
        "=" * 80
        + "\n"
    )

    handle.write(
        f"VRF: {vrf_name}\n"
    )

    handle.write(
        f"ASN Range: "
        f"{asn_cfg['start']}-"
        f"{asn_cfg['end']}\n"
    )

    handle.write(
        f"Planned ASNs: "
        f"{len(planned_asns)}\n"
    )

    handle.write(
        f"Fabric roots: "
        f"{fabric_roots}\n"
    )

    handle.write(
        f"Brick containers: "
        f"{brick_containers}\n"
    )

    handle.write(
        f"Routed /31 links: "
        f"{routed_links}\n"
    )

    handle.write(
        f"Spare /31 links: "
        f"{spare_link_prefixes}\n"
    )


print()
print("=" * 94)
print("IPAM ROUTING FOUNDATION PLAN: PASS")
print("No NetBox objects were created.")
print("No NetBox objects were modified.")
print("No NetBox objects were deleted.")
print(f"JSON evidence : {JSON_OUT}")
print(f"Text evidence : {TEXT_OUT}")
print("=" * 94)
