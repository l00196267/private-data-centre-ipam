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

BRICK_PLAN = (
    PROJECT
    / "08-evidence"
    / "logs"
    / "brick-architecture-plan.json"
)

load_dotenv(PROJECT / ".env", override=True)

NETBOX_URL = os.getenv("NETBOX_URL", "").strip().rstrip("/")
NETBOX_TOKEN = os.getenv("NETBOX_TOKEN", "").strip()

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

if not BRICK_PLAN.exists():
    abort(f"Missing Brick plan: {BRICK_PLAN}")


with BRICK_PLAN.open("r", encoding="utf-8") as handle:
    brick_plan = json.load(handle)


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
        response = session.get(url, timeout=30)

        if response.status_code != 200:
            print(response.text[:3000])
            abort(
                f"GET {path} returned "
                f"HTTP {response.status_code}"
            )

        data = response.json()
        results.extend(data.get("results", []))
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
        print(json.dumps(payload, indent=2))
        print()
        print("NETBOX RESPONSE:")
        print(response.text[:4000])

        abort(
            f"POST {path} returned "
            f"HTTP {response.status_code}"
        )

    return response.json()


def value_of(value):
    if isinstance(value, dict):
        return value.get("value") or value.get("name")
    return value


def related_id(value):
    if isinstance(value, dict):
        return value.get("id")

    return value


def prefix_vrf_id(prefix_object):
    return related_id(
        prefix_object.get("vrf")
    )


def find_prefix_in_vrf(
    prefix,
    vrf_id,
):
    prefix = str(prefix)

    for item in prefixes:

        if item.get("prefix") != prefix:
            continue

        if prefix_vrf_id(item) != vrf_id:
            continue

        return item

    return None


print("=" * 92)
print("BRK-B01 IPAM ROUTING FOUNDATION CANARY")
print("=" * 92)

if args.apply:
    print("MODE: APPLY")
    print("Operations: GET / POST")
else:
    print("MODE: DRY-RUN")
    print("Operations: GET only")

print("PATCH: DISABLED")
print("DELETE: DISABLED")


# ------------------------------------------------------------------
# Current state
# ------------------------------------------------------------------

print()
print("[1] CURRENT STATE")

vrfs = get_all("/api/ipam/vrfs/")
rirs = get_all("/api/ipam/rirs/")
asn_ranges = get_all("/api/ipam/asn-ranges/")
asns = get_all("/api/ipam/asns/")
prefixes = get_all("/api/ipam/prefixes/")

print(f"VRFs       : {len(vrfs)}")
print(f"RIRs       : {len(rirs)}")
print(f"ASN Ranges : {len(asn_ranges)}")
print(f"ASNs       : {len(asns)}")
print(f"Prefixes   : {len(prefixes)}")


vrfs_by_name = {
    item["name"]: item
    for item in vrfs
}

rirs_by_name = {
    item["name"]: item
    for item in rirs
}

asn_ranges_by_name = {
    item["name"]: item
    for item in asn_ranges
}

asns_by_number = {
    int(item["asn"]): item
    for item in asns
}

# Prefix identity in NetBox is VRF-aware.
# Never reuse an identical CIDR from another routing table.


# ------------------------------------------------------------------
# Desired foundation
# ------------------------------------------------------------------

print()
print("[2] FOUNDATION PLAN")

vrf_name = "DUB-FABRIC-UNDERLAY"

rir_name = "RFC 6996 Private ASN"

asn_range_name = "DUB Private Fabric ASN Range"

desired_asns = {
    65001: "Fabric-A Spine",
    65002: "Fabric-B Spine",
    65111: "BRK-B01 ToR",
}


# ------------------------------------------------------------------
# Locate BRK-B01 from validated architecture
# ------------------------------------------------------------------

matches = [
    brick
    for brick in brick_plan["bricks"]
    if brick["name"] == "BRK-B01"
]

if len(matches) != 1:
    abort(
        f"Expected exactly one BRK-B01, "
        f"found {len(matches)}."
    )

brick = matches[0]


fabric_a = ipaddress.ip_network(
    "10.60.1.64/27"
)

fabric_b = ipaddress.ip_network(
    "10.70.1.64/27"
)


print(f"Fabric-A BRK-B01 : {fabric_a}")
print(f"Fabric-B BRK-B01 : {fabric_b}")


# 14 routed /31s inside each /27.
fabric_a_links = list(
    fabric_a.subnets(new_prefix=31)
)[:14]

fabric_b_links = list(
    fabric_b.subnets(new_prefix=31)
)[:14]


if len(fabric_a_links) != 14:
    abort("Fabric-A /31 generation failed.")

if len(fabric_b_links) != 14:
    abort("Fabric-B /31 generation failed.")


# ------------------------------------------------------------------
# Collision protection
# ------------------------------------------------------------------

print()
print("[3] PREFIX COLLISION PROTECTION")

existing_target_vrf = (
    vrfs_by_name.get(vrf_name)
)

target_existing_vrf_id = (
    existing_target_vrf["id"]
    if existing_target_vrf
    else None
)


existing_networks = []


if target_existing_vrf_id is None:

    print(
        "INFO: target VRF does not yet exist."
    )

    print(
        "Global-table prefixes, including "
        "10.0.0.0/8, are isolated from the "
        "planned underlay VRF."
    )

else:

    for item in prefixes:

        if (
            prefix_vrf_id(item)
            != target_existing_vrf_id
        ):
            continue

        existing_networks.append(
            ipaddress.ip_network(
                item["prefix"],
                strict=False,
            )
        )


planned_containers = [
    ipaddress.ip_network("10.60.0.0/16"),
    ipaddress.ip_network("10.70.0.0/16"),
    fabric_a,
    fabric_b,
]


for planned in planned_containers:

    exact_object = None

    if target_existing_vrf_id is not None:

        exact_object = find_prefix_in_vrf(
            planned,
            target_existing_vrf_id,
        )


    if exact_object:

        print(
            f"REUSE EXACT {planned} "
            f"in {vrf_name}"
        )

        continue


    conflicts = [
        existing
        for existing in existing_networks
        if existing.overlaps(planned)
    ]

    # Parent/child overlap is allowed only when the overlap is
    # another object from our own planned hierarchy.
    unsafe = []

    for conflict in conflicts:
        if (
            conflict == ipaddress.ip_network(
                "10.60.0.0/16"
            )
            and planned.subnet_of(conflict)
        ):
            continue

        if (
            conflict == ipaddress.ip_network(
                "10.70.0.0/16"
            )
            and planned.subnet_of(conflict)
        ):
            continue

        unsafe.append(conflict)

    if unsafe:
        abort(
            f"Unsafe collision for {planned}: "
            + ", ".join(
                str(item)
                for item in unsafe
            )
        )

    print(
        f"SAFE CREATE {planned}"
    )


# ------------------------------------------------------------------
# Foundation objects
# ------------------------------------------------------------------

print()
print("[4] OBJECT PLAN")


def ensure_vrf():
    if vrf_name in vrfs_by_name:
        print(f"REUSE VRF {vrf_name}")
        return vrfs_by_name[vrf_name]

    print(f"CREATE VRF {vrf_name}")

    if not args.apply:
        return None

    return post(
        "/api/ipam/vrfs/",
        {
            "name": vrf_name,
            "description": (
                "Private data centre routed "
                "fabric underlay."
            ),
            "enforce_unique": True,
        },
    )


def ensure_rir():
    if rir_name in rirs_by_name:
        print(f"REUSE RIR {rir_name}")
        return rirs_by_name[rir_name]

    print(f"CREATE RIR {rir_name}")

    if not args.apply:
        return None

    return post(
        "/api/ipam/rirs/",
        {
            "name": rir_name,
            "slug": "rfc-6996-private-asn",
            "is_private": True,
            "description": (
                "Private ASN allocation for "
                "the simulated data centre."
            ),
        },
    )


vrf = ensure_vrf()
rir = ensure_rir()


# ------------------------------------------------------------------
# ASN Range
# ------------------------------------------------------------------

if asn_range_name in asn_ranges_by_name:
    print(
        f"REUSE ASN RANGE {asn_range_name}"
    )
else:
    print(
        f"CREATE ASN RANGE {asn_range_name} "
        f"65000-65199"
    )

    if args.apply:

        if not rir:
            abort("RIR missing for ASN Range.")

        post(
            "/api/ipam/asn-ranges/",
            {
                "name": asn_range_name,
                "slug": "dub-private-fabric-asn-range",
                "rir": rir["id"],
                "start": 65000,
                "end": 65199,
                "description": (
                    "Private fabric ASN pool."
                ),
            },
        )


# ------------------------------------------------------------------
# ASNs
# ------------------------------------------------------------------

print()
print("[5] CANARY ASN PLAN")

for asn, description in desired_asns.items():

    if asn in asns_by_number:

        print(
            f"REUSE AS{asn} {description}"
        )

        continue

    print(
        f"CREATE AS{asn} {description}"
    )

    if args.apply:

        if not rir:
            # Refresh if it existed/was created.
            rir_candidates = get_all(
                "/api/ipam/rirs/"
            )

            rir_match = [
                item
                for item in rir_candidates
                if item["name"] == rir_name
            ]

            if len(rir_match) != 1:
                abort("Unable to resolve RIR.")

            rir = rir_match[0]

        post(
            "/api/ipam/asns/",
            {
                "asn": asn,
                "rir": rir["id"],
                "description": description,
            },
        )


# ------------------------------------------------------------------
# Prefix creation helper
# ------------------------------------------------------------------

def ensure_prefix(
    prefix,
    description,
    status="active",
):

    prefix = str(prefix)


    if vrf:

        vrf_id = vrf["id"]

    else:

        current_vrfs = get_all(
            "/api/ipam/vrfs/"
        )

        matches = [
            item
            for item in current_vrfs
            if item["name"] == vrf_name
        ]


        if args.apply:

            if len(matches) != 1:
                abort(
                    "Unable to resolve target VRF."
                )

            vrf_id = matches[0]["id"]

        else:

            vrf_id = (
                matches[0]["id"]
                if len(matches) == 1
                else None
            )


    existing = None


    if vrf_id is not None:

        existing = find_prefix_in_vrf(
            prefix,
            vrf_id,
        )


    if existing:

        print(
            f"REUSE PREFIX {prefix} "
            f"in {vrf_name}"
        )

        return existing


    print(
        f"CREATE PREFIX {prefix}"
    )


    if not args.apply:
        return None


    created = post(
        "/api/ipam/prefixes/",
        {
            "prefix": prefix,
            "vrf": vrf_id,
            "status": status,
            "description": description,
        },
    )

    prefixes.append(
        created
    )

    return created


# ------------------------------------------------------------------
# Fabric hierarchy
# ------------------------------------------------------------------

print()
print("[6] FABRIC PREFIX CANARY")

ensure_prefix(
    "10.60.0.0/16",
    "Fabric-A routed underlay container",
)

ensure_prefix(
    "10.70.0.0/16",
    "Fabric-B routed underlay container",
)

ensure_prefix(
    fabric_a,
    "BRK-B01 Fabric-A routed link container",
)

ensure_prefix(
    fabric_b,
    "BRK-B01 Fabric-B routed link container",
)


for index, subnet in enumerate(
    fabric_a_links,
    start=1,
):

    ensure_prefix(
        subnet,
        (
            f"BRK-B01 Fabric-A routed "
            f"link {index:02d}"
        ),
    )


for index, subnet in enumerate(
    fabric_b_links,
    start=1,
):

    ensure_prefix(
        subnet,
        (
            f"BRK-B01 Fabric-B routed "
            f"link {index:02d}"
        ),
    )


# ------------------------------------------------------------------
# Dry run
# ------------------------------------------------------------------

if not args.apply:

    print()
    print("=" * 92)
    print("BRK-B01 IPAM ROUTING CANARY PRECHECK: PASS")
    print("VRF planned.")
    print("Private ASN foundation planned.")
    print("Fabric root prefixes planned.")
    print("BRK-B01 /27 containers planned.")
    print("28 routed /31 prefixes planned.")
    print("No NetBox objects were created.")
    print("No NetBox objects were modified.")
    print("No NetBox objects were deleted.")
    print("=" * 92)

    sys.exit(0)


# ------------------------------------------------------------------
# Validation after APPLY
# ------------------------------------------------------------------

print()
print("[7] POST-WRITE VALIDATION")

final_vrfs = get_all(
    "/api/ipam/vrfs/"
)

final_rirs = get_all(
    "/api/ipam/rirs/"
)

final_ranges = get_all(
    "/api/ipam/asn-ranges/"
)

final_asns = get_all(
    "/api/ipam/asns/"
)

final_prefixes = get_all(
    "/api/ipam/prefixes/"
)


final_vrf_names = {
    item["name"]
    for item in final_vrfs
}

final_rir_names = {
    item["name"]
    for item in final_rirs
}

final_range_names = {
    item["name"]
    for item in final_ranges
}

final_asn_numbers = {
    int(item["asn"])
    for item in final_asns
}

final_prefix_strings = {
    item["prefix"]
    for item in final_prefixes
}


expected_prefixes = {
    "10.60.0.0/16",
    "10.70.0.0/16",
    str(fabric_a),
    str(fabric_b),
}

expected_prefixes.update(
    str(item)
    for item in fabric_a_links
)

expected_prefixes.update(
    str(item)
    for item in fabric_b_links
)


checks = [
    (
        vrf_name in final_vrf_names,
        "VRF exists",
    ),
    (
        rir_name in final_rir_names,
        "Private RIR exists",
    ),
    (
        asn_range_name in final_range_names,
        "ASN Range exists",
    ),
    (
        set(desired_asns).issubset(
            final_asn_numbers
        ),
        "Canary ASNs exist",
    ),
    (
        expected_prefixes.issubset(
            final_prefix_strings
        ),
        "All BRK-B01 canary prefixes exist",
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
        failures.append(description)


if failures:

    print()
    print("=" * 92)
    print("BRK-B01 IPAM ROUTING CANARY: FAIL")

    for failure in failures:
        print(f"- {failure}")

    print("=" * 92)

    sys.exit(1)


print()
print(
    f"VRFs       : {len(final_vrfs)}"
)

print(
    f"RIRs       : {len(final_rirs)}"
)

print(
    f"ASN Ranges : {len(final_ranges)}"
)

print(
    f"ASNs       : {len(final_asns)}"
)

print(
    f"Prefixes   : {len(final_prefixes)}"
)


print()
print("=" * 92)
print("BRK-B01 IPAM ROUTING CANARY: PASS")
print("No existing prefixes were deleted.")
print("No existing IP addresses were modified.")
print("No PATCH operations were performed.")
print("No DELETE operations were performed.")
print("=" * 92)
