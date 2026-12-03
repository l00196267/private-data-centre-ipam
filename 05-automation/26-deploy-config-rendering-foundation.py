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
    / "brick-b01-routing-intent-v2.json"
)

DISCOVERY_FILE = (
    PROJECT
    / "08-evidence"
    / "logs"
    / "config-rendering-api-discovery.json"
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
        f"Routing intent v2 missing: "
        f"{INTENT_FILE}"
    )

if not DISCOVERY_FILE.exists():
    abort(
        f"API discovery evidence missing: "
        f"{DISCOVERY_FILE}"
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

            print(
                response.text[:4000]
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


def get_detail(path, object_id):

    response = session.get(
        f"{NETBOX_URL}{path}{object_id}/",
        timeout=30,
    )

    if response.status_code != 200:

        print(
            response.text[:4000]
        )

        abort(
            f"GET {path}{object_id}/ "
            f"returned HTTP "
            f"{response.status_code}"
        )

    return response.json()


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
            response.text[:5000]
        )

        abort(
            f"POST {path} returned "
            f"HTTP {response.status_code}"
        )

    return response.json()


def related_id(value):

    if isinstance(
        value,
        dict,
    ):
        return value.get("id")

    return value


def normalize_template_code(value):

    if value is None:
        return ""

    return (
        str(value)
        .replace("\r\n", "\n")
        .replace("\r", "\n")
        .rstrip("\n")
    )


def tag_names(obj):

    result = set()

    for tag in (
        obj.get("tags")
        or []
    ):

        if isinstance(
            tag,
            dict,
        ):

            name = tag.get("name")

            if name:
                result.add(name)

    return result


print("=" * 100)
print("BRK-B01 NETBOX CONFIGURATION RENDERING FOUNDATION")
print("=" * 100)

print()

if args.apply:

    print("MODE: APPLY")
    print("Operations: GET / POST")

else:

    print("MODE: DRY-RUN")
    print("Operations: GET only")


print("DEVICE PATCH: DISABLED")
print("DELETE: DISABLED")
print("NETWORK DEVICE PUSH: DISABLED")


# ============================================================
# Current state
# ============================================================

platforms = get_all(
    "/api/dcim/platforms/"
)

manufacturers = get_all(
    "/api/dcim/manufacturers/"
)

devices = get_all(
    "/api/dcim/devices/"
)

tags = get_all(
    "/api/extras/tags/"
)

profiles = get_all(
    "/api/extras/config-context-profiles/"
)

contexts = get_all(
    "/api/extras/config-contexts/"
)

templates = get_all(
    "/api/extras/config-templates/"
)

asns = get_all(
    "/api/ipam/asns/"
)


print()
print("[1] CURRENT STATE")

print(
    f"Platforms                : "
    f"{len(platforms)}"
)

print(
    f"Config Context Profiles  : "
    f"{len(profiles)}"
)

print(
    f"Config Contexts          : "
    f"{len(contexts)}"
)

print(
    f"Config Templates         : "
    f"{len(templates)}"
)

print(
    f"ASNs                     : "
    f"{len(asns)}"
)


# ============================================================
# Manufacturer
# ============================================================

print()
print("[2] CISCO MANUFACTURER")


cisco_matches = [
    item
    for item in manufacturers
    if (
        item.get("name") == "Cisco"
        or item.get("slug") == "cisco"
    )
]


if len(cisco_matches) != 1:

    abort(
        f"Expected exactly one Cisco "
        f"manufacturer, found "
        f"{len(cisco_matches)}."
    )


cisco = cisco_matches[0]


print(
    f"PASS: Cisco manufacturer "
    f"ID {cisco['id']}"
)


# ============================================================
# Target devices
# ============================================================

print()
print("[3] BRK-B01 DEVICE SCOPE")


target_names = set(
    intent.get(
        "loopbacks",
        {}
    )
)


if len(target_names) != 16:

    abort(
        f"Expected 16 target devices, "
        f"found {len(target_names)}."
    )


devices_by_name = {
    item["name"]:
        item
    for item in devices
}


for name in target_names:

    if name not in devices_by_name:

        abort(
            f"Target device missing: "
            f"{name}"
        )


canary_matches = [
    item
    for item in tags
    if item.get("name")
    == "Canary"
]


if len(canary_matches) != 1:

    abort(
        "Expected exactly one "
        "Canary tag."
    )


canary_tag = canary_matches[0]


for name in sorted(
    target_names
):

    device = devices_by_name[
        name
    ]

    if (
        "Canary"
        not in tag_names(device)
    ):

        abort(
            f"{name} is missing "
            "the Canary tag."
        )

    platform = device.get(
        "platform"
    )

    platform_name = None

    if isinstance(
        platform,
        dict,
    ):

        platform_name = (
            platform.get("name")
            or platform.get(
                "display"
            )
        )


    if (
        platform_name
        not in (
            None,
            "Cisco NX-OS",
        )
    ):

        abort(
            f"{name} already has "
            f"unexpected platform: "
            f"{platform_name}"
        )


print(
    "PASS: all 16 target devices "
    "exist and carry Canary tag"
)


all_canary_devices = {
    item["name"]
    for item in devices
    if "Canary" in tag_names(item)
}


if all_canary_devices != target_names:

    unexpected = sorted(
        all_canary_devices
        - target_names
    )

    missing = sorted(
        target_names
        - all_canary_devices
    )

    abort(
        "Canary tag scope is not "
        "exclusive to BRK-B01. "
        f"Unexpected={unexpected}; "
        f"Missing={missing}"
    )


print(
    "PASS: Canary tag currently "
    "resolves exclusively to the "
    "16 BRK-B01 network devices"
)


# ============================================================
# ASN validation
# ============================================================

print()
print("[4] ASN FOUNDATION VALIDATION")


expected_asns = (
    {65001, 65002}
    | set(
        range(
            65111,
            65125,
        )
    )
)


actual_asns = {
    int(item["asn"])
    for item in asns
}


missing_asns = (
    expected_asns
    - actual_asns
)


if missing_asns:

    abort(
        "Missing BRK-B01 ASNs: "
        + ", ".join(
            f"AS{asn}"
            for asn in sorted(
                missing_asns
            )
        )
    )


print(
    "PASS: all 16 BRK-B01 "
    "fabric ASN objects exist"
)


# ============================================================
# Build deterministic context data
# ============================================================

print()
print("[5] ROUTING CONTEXT BUILD")


loopbacks = intent.get(
    "loopbacks",
    {}
)

sessions = intent.get(
    "sessions",
    []
)


if len(sessions) != 28:

    abort(
        f"Expected 28 routing sessions, "
        f"found {len(sessions)}."
    )


nodes = {}


for device_name, loopback in (
    loopbacks.items()
):

    nodes[
        device_name
    ] = {
        "role":
            (
                "spine"
                if "-spine-" in device_name
                else "tor"
            ),

        "router_id":
            str(
                ipaddress.ip_interface(
                    loopback
                ).ip
            ),

        "loopback":
            loopback,

        "local_asn":
            None,

        "interfaces":
            [],

        "neighbors":
            [],
    }


for routing_session in sessions:

    fabric = routing_session[
        "fabric"
    ]

    prefix = routing_session[
        "prefix"
    ]


    for side, peer_side in (
        (
            "spine",
            "tor",
        ),
        (
            "tor",
            "spine",
        ),
    ):

        local = routing_session[
            side
        ]

        peer = routing_session[
            peer_side
        ]

        device_name = local[
            "device"
        ]


        if device_name not in nodes:

            abort(
                f"Session references "
                f"unexpected device: "
                f"{device_name}"
            )


        current_asn = nodes[
            device_name
        ][
            "local_asn"
        ]


        desired_asn = int(
            local[
                "local_asn"
            ]
        )


        if (
            current_asn
            is not None
            and current_asn
            != desired_asn
        ):

            abort(
                f"{device_name} has "
                "inconsistent local ASN."
            )


        nodes[
            device_name
        ][
            "local_asn"
        ] = desired_asn


        local_ip = (
            str(
                ipaddress.ip_interface(
                    local[
                        "local_ip"
                    ]
                    + "/31"
                )
            )
        )


        nodes[
            device_name
        ][
            "interfaces"
        ].append({
            "name":
                local[
                    "interface"
                ],

            "address":
                local_ip,

            "prefix":
                prefix,

            "fabric":
                fabric,

            "peer":
                peer[
                    "device"
                ],
        })


        nodes[
            device_name
        ][
            "neighbors"
        ].append({
            "ip":
                local[
                    "neighbor_ip"
                ],

            "remote_asn":
                int(
                    local[
                        "remote_asn"
                    ]
                ),

            "peer":
                peer[
                    "device"
                ],

            "fabric":
                fabric,

            "local_interface":
                local[
                    "interface"
                ],

            "bfd":
                True,
        })


for device_name, node in (
    nodes.items()
):

    if node[
        "local_asn"
    ] is None:

        abort(
            f"{device_name} has "
            "no local ASN."
        )


    expected_links = (
        14
        if node["role"] == "spine"
        else 2
    )


    if len(
        node["interfaces"]
    ) != expected_links:

        abort(
            f"{device_name}: expected "
            f"{expected_links} routed "
            f"interfaces, found "
            f"{len(node['interfaces'])}."
        )


    if len(
        node["neighbors"]
    ) != expected_links:

        abort(
            f"{device_name}: expected "
            f"{expected_links} neighbors, "
            f"found "
            f"{len(node['neighbors'])}."
        )


    node[
        "interfaces"
    ] = sorted(
        node[
            "interfaces"
        ],
        key=lambda item: (
            item["name"]
        ),
    )


    node[
        "neighbors"
    ] = sorted(
        node[
            "neighbors"
        ],
        key=lambda item: int(
            ipaddress.ip_address(
                item["ip"]
            )
        ),
    )


CONTEXT_DATA = {
    "brk_routing": {
        "brick":
            "BRK-B01",

        "vrf":
            "DUB-FABRIC-UNDERLAY",

        "protocol":
            "ebgp",

        "address_family":
            "ipv4-unicast",

        "maximum_paths":
            2,

        "multipath_relax":
            True,

        "bfd":
            "singlehop",

        "advertise_p2p_links":
            False,

        "devices":
            nodes,
    }
}


print(
    "PASS: routing context contains "
    "16 devices"
)

print(
    "PASS: routing context contains "
    "28 bidirectional session intents"
)


CONTEXT_SCHEMA = {
    "type": "object",
    "required": [
        "brk_routing",
    ],
    "properties": {
        "brk_routing": {
            "type": "object",
            "required": [
                "brick",
                "vrf",
                "protocol",
                "address_family",
                "maximum_paths",
                "multipath_relax",
                "bfd",
                "advertise_p2p_links",
                "devices",
            ],
            "properties": {
                "brick": {
                    "type": "string",
                    "enum": [
                        "BRK-B01",
                    ],
                },
                "vrf": {
                    "type": "string",
                    "enum": [
                        "DUB-FABRIC-UNDERLAY",
                    ],
                },
                "protocol": {
                    "type": "string",
                    "enum": [
                        "ebgp",
                    ],
                },
                "address_family": {
                    "type": "string",
                    "enum": [
                        "ipv4-unicast",
                    ],
                },
                "maximum_paths": {
                    "type": "integer",
                    "minimum": 2,
                    "maximum": 2,
                },
                "multipath_relax": {
                    "type": "boolean",
                },
                "bfd": {
                    "type": "string",
                    "enum": [
                        "singlehop",
                    ],
                },
                "advertise_p2p_links": {
                    "type": "boolean",
                },
                "devices": {
                    "type": "object",
                    "minProperties": 16,
                    "maxProperties": 16,
                },
            },
            "additionalProperties": False,
        },
    },
    "additionalProperties": False,
}


# ============================================================
# NX-OS Jinja candidate template
# ============================================================

TEMPLATE_CODE = r'''{# BRK fabric candidate configuration generated from NetBox #}
{% set node = brk_routing["devices"][device.name] %}
hostname {{ device.name }}
!
feature bgp
feature bfd
!
vrf context {{ brk_routing["vrf"] }}
!
interface Loopback0
  description BRK fabric routing loopback
  vrf member {{ brk_routing["vrf"] }}
  ip address {{ node["loopback"] }}
  no shutdown
!
{% for interface in node["interfaces"] %}
interface {{ interface["name"] }}
  description BRK-B01 Fabric-{{ interface["fabric"] }} routed link to {{ interface["peer"] }}
  no switchport
  vrf member {{ brk_routing["vrf"] }}
  ip address {{ interface["address"] }}
  no shutdown
!
{% endfor %}
router bgp {{ node["local_asn"] }}
  vrf {{ brk_routing["vrf"] }}
    router-id {{ node["router_id"] }}
{% if brk_routing["multipath_relax"] %}
    bestpath as-path multipath-relax
{% endif %}
    address-family ipv4 unicast
      network {{ node["loopback"] }}
      maximum-paths {{ brk_routing["maximum_paths"] }}
{% for neighbor in node["neighbors"] %}
    neighbor {{ neighbor["ip"] }}
      remote-as {{ neighbor["remote_asn"] }}
      description {{ neighbor["peer"] }} Fabric-{{ neighbor["fabric"] }}
      update-source {{ neighbor["local_interface"] }}
{% if neighbor["bfd"] %}
      bfd singlehop
{% endif %}
      address-family ipv4 unicast
{% endfor %}
!
end
'''


# ============================================================
# Existing object lookup
# ============================================================

template_name = (
    "Cisco NX-OS BRK Fabric"
)

platform_name = (
    "Cisco NX-OS"
)

profile_name = (
    "DUB Fabric Routing"
)

context_name = (
    "BRK-B01 Routing Intent"
)


template_matches = [
    item
    for item in templates
    if item.get("name")
    == template_name
]

platform_matches = [
    item
    for item in platforms
    if item.get("name")
    == platform_name
]

profile_matches = [
    item
    for item in profiles
    if item.get("name")
    == profile_name
]

context_matches = [
    item
    for item in contexts
    if item.get("name")
    == context_name
]


for label, matches in (
    (
        "Config Template",
        template_matches,
    ),
    (
        "Platform",
        platform_matches,
    ),
    (
        "Config Context Profile",
        profile_matches,
    ),
    (
        "Config Context",
        context_matches,
    ),
):

    if len(matches) > 1:

        abort(
            f"Duplicate {label}: "
            f"{len(matches)} objects."
        )



# Always validate existing objects using their
# detail serializers rather than list serializers.

if template_matches:

    template_matches = [
        get_detail(
            "/api/extras/config-templates/",
            template_matches[0]["id"],
        )
    ]


if platform_matches:

    platform_matches = [
        get_detail(
            "/api/dcim/platforms/",
            platform_matches[0]["id"],
        )
    ]


if profile_matches:

    profile_matches = [
        get_detail(
            "/api/extras/config-context-profiles/",
            profile_matches[0]["id"],
        )
    ]


if context_matches:

    context_matches = [
        get_detail(
            "/api/extras/config-contexts/",
            context_matches[0]["id"],
        )
    ]


print()
print("[6A] EXISTING FOUNDATION SAFETY AUDIT")


if template_matches:

    existing_template = (
        template_matches[0]
    )

    actual_code = normalize_template_code(
        existing_template.get(
            "template_code"
        )
    )

    desired_code = normalize_template_code(
        TEMPLATE_CODE
    )

    if actual_code != desired_code:

        print()
        print(
            "TEMPLATE DRIFT DETECTED"
        )

        print(
            f"Existing length : "
            f"{len(actual_code)}"
        )

        print(
            f"Desired length  : "
            f"{len(desired_code)}"
        )

        abort(
            "Existing Config Template "
            "contains substantive drift. "
            "No automatic PATCH will be "
            "performed."
        )

    print(
        "PASS: existing Config Template "
        "matches desired audited code"
    )


if platform_matches:

    existing_platform = (
        platform_matches[0]
    )

    if (
        related_id(
            existing_platform.get(
                "manufacturer"
            )
        )
        != cisco["id"]
    ):

        abort(
            "Existing Cisco NX-OS "
            "Platform has wrong "
            "manufacturer."
        )


    if template_matches:

        if (
            related_id(
                existing_platform.get(
                    "config_template"
                )
            )
            != template_matches[0]["id"]
        ):

            abort(
                "Existing Cisco NX-OS "
                "Platform references the "
                "wrong Config Template."
            )


    print(
        "PASS: existing Cisco NX-OS "
        "Platform relationships are correct"
    )


if profile_matches:

    existing_profile = (
        profile_matches[0]
    )

    if (
        existing_profile.get(
            "schema"
        )
        != CONTEXT_SCHEMA
    ):

        abort(
            "Existing Config Context "
            "Profile schema differs "
            "from audited schema."
        )

    print(
        "PASS: existing Config Context "
        "Profile schema matches"
    )


if context_matches:

    existing_context = (
        context_matches[0]
    )

    if (
        existing_context.get("data")
        != CONTEXT_DATA
    ):

        abort(
            "Existing Config Context "
            "data differs from desired "
            "routing intent."
        )


    if (
        related_id(
            existing_context.get(
                "profile"
            )
        )
        != profile_matches[0]["id"]
    ):

        abort(
            "Existing Config Context "
            "references wrong profile."
        )


    current_tag_slugs = set()


    for tag in (
        existing_context.get("tags")
        or []
    ):

        if isinstance(tag, str):

            current_tag_slugs.add(
                tag
            )

        elif isinstance(tag, dict):

            slug = tag.get(
                "slug"
            )

            if slug:

                current_tag_slugs.add(
                    slug
                )


    if (
        canary_tag["slug"]
        not in current_tag_slugs
    ):

        abort(
            "Existing Config Context "
            "is missing Canary scope."
        )


    print(
        "PASS: existing Config Context "
        "matches desired routing intent"
    )


if not context_matches:

    print(
        "INFO: BRK-B01 Routing Intent "
        "Config Context does not yet exist."
    )


print()
print("[6] OBJECT PLAN")


if template_matches:

    print(
        f"REUSE CONFIG TEMPLATE "
        f"{template_name}"
    )

else:

    print(
        f"CREATE CONFIG TEMPLATE "
        f"{template_name}"
    )


if platform_matches:

    print(
        f"REUSE PLATFORM "
        f"{platform_name}"
    )

else:

    print(
        f"CREATE PLATFORM "
        f"{platform_name}"
    )


if profile_matches:

    print(
        f"REUSE CONFIG CONTEXT PROFILE "
        f"{profile_name}"
    )

else:

    print(
        f"CREATE CONFIG CONTEXT PROFILE "
        f"{profile_name}"
    )


if context_matches:

    print(
        f"REUSE CONFIG CONTEXT "
        f"{context_name}"
    )

else:

    print(
        f"CREATE CONFIG CONTEXT "
        f"{context_name}"
    )


print()
print("[7] DEVICE WRITE BOUNDARY")

print(
    "Platform assignment to devices "
    ": NOT in this step"
)

print(
    "Config deployment to switches "
    ": DISABLED"
)

print(
    "Network-device SSH/API writes "
    ": DISABLED"
)


if not args.apply:

    print()
    print("=" * 100)
    print(
        "CONFIGURATION RENDERING "
        "FOUNDATION PRECHECK: PASS"
    )
    print(
        "No NetBox objects were created."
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
# APPLY TEMPLATE
# ============================================================

print()
print("[8] CONFIG TEMPLATE APPLY")


if template_matches:

    template = template_matches[0]

    if (
        normalize_template_code(
            template.get(
                "template_code"
            )
        )
        != normalize_template_code(
            TEMPLATE_CODE
        )
    ):

        abort(
            "Existing Config Template "
            "contains substantive drift. "
            "PATCH is intentionally "
            "disabled."
        )


    print(
        f"REUSE CONFIG TEMPLATE "
        f"{template_name}"
    )

else:

    template = post(
        "/api/extras/config-templates/",
        {
            "name":
                template_name,

            "description":
                (
                    "BRK fabric Cisco "
                    "NX-OS candidate "
                    "configuration."
                ),

            "template_code":
                TEMPLATE_CODE,

            "mime_type":
                "text/plain",

            "file_extension":
                "cfg",

            "as_attachment":
                False,

            "environment_params": {
                "undefined":
                    "jinja2.StrictUndefined",

                "trim_blocks":
                    True,

                "lstrip_blocks":
                    True,
            },
        },
    )


    print(
        f"CREATE CONFIG TEMPLATE "
        f"{template_name}"
    )


# ============================================================
# APPLY PLATFORM
# ============================================================

print()
print("[9] PLATFORM APPLY")


if platform_matches:

    platform = platform_matches[0]


    if (
        related_id(
            platform.get(
                "manufacturer"
            )
        )
        != cisco["id"]
    ):

        abort(
            "Existing Cisco NX-OS "
            "Platform has unexpected "
            "manufacturer."
        )


    if (
        related_id(
            platform.get(
                "config_template"
            )
        )
        != template["id"]
    ):

        abort(
            "Existing Cisco NX-OS "
            "Platform has unexpected "
            "Config Template."
        )


    print(
        f"REUSE PLATFORM "
        f"{platform_name}"
    )

else:

    platform = post(
        "/api/dcim/platforms/",
        {
            "name":
                platform_name,

            "slug":
                "cisco-nx-os",

            "manufacturer":
                cisco["id"],

            "config_template":
                template["id"],

            "description":
                (
                    "Cisco NX-OS platform "
                    "for simulated BRK "
                    "network devices."
                ),
        },
    )


    print(
        f"CREATE PLATFORM "
        f"{platform_name}"
    )


# ============================================================
# APPLY PROFILE
# ============================================================

print()
print("[10] CONFIG CONTEXT PROFILE APPLY")


if profile_matches:

    profile = profile_matches[0]

    if (
        profile.get("schema")
        != CONTEXT_SCHEMA
    ):

        abort(
            "Existing Config Context "
            "Profile schema differs "
            "from desired schema."
        )

    print(
        f"REUSE CONFIG CONTEXT PROFILE "
        f"{profile_name}"
    )

else:

    profile = post(
        "/api/extras/config-context-profiles/",
        {
            "name":
                profile_name,

            "description":
                (
                    "Structured routing "
                    "context for DUB "
                    "fabric devices."
                ),

            "schema":
                CONTEXT_SCHEMA,
        },
    )


    print(
        f"CREATE CONFIG CONTEXT PROFILE "
        f"{profile_name}"
    )


# ============================================================
# APPLY CONFIG CONTEXT
# ============================================================

print()
print("[11] CONFIG CONTEXT APPLY")


if context_matches:

    context = context_matches[0]


    if (
        context.get("data")
        != CONTEXT_DATA
    ):

        abort(
            "Existing Config Context "
            "data differs from desired "
            "routing intent. PATCH is "
            "intentionally disabled."
        )


    if (
        related_id(
            context.get(
                "profile"
            )
        )
        != profile["id"]
    ):

        abort(
            "Existing Config Context "
            "uses unexpected profile."
        )


    context_tag_slugs = set()


    for tag in (
        context.get("tags")
        or []
    ):

        if isinstance(tag, str):

            context_tag_slugs.add(
                tag
            )

        elif isinstance(tag, dict):

            slug = tag.get(
                "slug"
            )

            if slug:

                context_tag_slugs.add(
                    slug
                )


    if (
        canary_tag["slug"]
        not in context_tag_slugs
    ):

        abort(
            "Existing Config Context "
            "is not scoped to Canary."
        )


    print(
        f"REUSE CONFIG CONTEXT "
        f"{context_name}"
    )

else:

    context = post(
        "/api/extras/config-contexts/",
        {
            "name":
                context_name,

            "weight":
                1000,

            "profile":
                profile["id"],

            "is_active":
                True,

            "tags": [
                canary_tag["slug"]
            ],

            "data":
                CONTEXT_DATA,

            "description":
                (
                    "BRK-B01 eBGP, BFD, "
                    "ECMP and interface "
                    "routing intent."
                ),
        },
    )


    print(
        f"CREATE CONFIG CONTEXT "
        f"{context_name}"
    )


# ============================================================
# POST-WRITE VALIDATION
# ============================================================

print()
print("[12] POST-WRITE VALIDATION")


final_templates = get_all(
    "/api/extras/config-templates/"
)

final_platforms = get_all(
    "/api/dcim/platforms/"
)

final_profiles = get_all(
    "/api/extras/config-context-profiles/"
)

final_contexts = get_all(
    "/api/extras/config-contexts/"
)


checks = {
    "Config Template":
        [
            item
            for item in final_templates
            if item.get("name")
            == template_name
        ],

    "Platform":
        [
            item
            for item in final_platforms
            if item.get("name")
            == platform_name
        ],

    "Config Context Profile":
        [
            item
            for item in final_profiles
            if item.get("name")
            == profile_name
        ],

    "Config Context":
        [
            item
            for item in final_contexts
            if item.get("name")
            == context_name
        ],
}


for label, matches in (
    checks.items()
):

    if len(matches) != 1:

        abort(
            f"{label} post-write "
            "validation failed."
        )

    print(
        f"PASS: {label} exists "
        "exactly once"
    )


print()
print("=" * 100)
print(
    "CONFIGURATION RENDERING "
    "FOUNDATION: PASS"
)
print(
    "No devices were patched."
)
print(
    "No configurations were pushed "
    "to network devices."
)
print(
    "No objects were deleted."
)
print("=" * 100)
