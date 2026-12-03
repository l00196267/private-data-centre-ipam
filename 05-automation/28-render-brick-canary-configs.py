import hashlib
import ipaddress
import json
import os
import re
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

OUTPUT_DIR = (
    PROJECT
    / "08-evidence"
    / "rendered-configs"
)

TARGETS = [
    "dub-b01-spine-a",
    "dub-b01-r03-tor-a",
]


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


OUTPUT_DIR.mkdir(
    parents=True,
    exist_ok=True,
)


session = requests.Session()

session.headers.update({
    "Authorization":
        f"Bearer {NETBOX_TOKEN}",

    "Accept":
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
                response.text[:5000]
            )

            abort(
                f"GET {path} returned "
                f"HTTP "
                f"{response.status_code}"
            )

        payload = response.json()

        results.extend(
            payload.get(
                "results",
                []
            )
        )

        url = payload.get("next")

    return results


def get_detail(
    path,
    object_id,
):

    response = session.get(
        (
            f"{NETBOX_URL}"
            f"{path}"
            f"{object_id}/"
        ),
        timeout=30,
    )

    if response.status_code != 200:

        print(
            response.text[:5000]
        )

        abort(
            f"GET {path}{object_id}/ "
            f"returned HTTP "
            f"{response.status_code}"
        )

    return response.json()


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
            or value.get(
                "display"
            )
        )

    return value


def sha256_text(value):

    return hashlib.sha256(
        value.encode(
            "utf-8"
        )
    ).hexdigest()


print("=" * 104)
print(
    "BRK-B01 NETBOX CANARY "
    "CONFIGURATION RENDER VALIDATION"
)
print("=" * 104)

print()
print("MODE: RENDER-ONLY")
print("NetBox GET              : ENABLED")
print("NetBox render POST      : ENABLED")
print("NetBox object writes    : DISABLED")
print("PATCH                   : DISABLED")
print("DELETE                  : DISABLED")
print("SSH                     : DISABLED")
print("NX-API                  : DISABLED")
print("Network config push     : DISABLED")


# ============================================================
# Build independent expectations from routing intent v2
# ============================================================

print()
print("[1] ROUTING INTENT SOURCE")


loopbacks = intent.get(
    "loopbacks",
    {}
)

sessions = intent.get(
    "sessions",
    []
)


if len(loopbacks) != 16:

    abort(
        f"Expected 16 loopbacks, "
        f"found {len(loopbacks)}."
    )


if len(sessions) != 28:

    abort(
        f"Expected 28 eBGP sessions, "
        f"found {len(sessions)}."
    )


for target in TARGETS:

    if target not in loopbacks:

        abort(
            f"{target}: missing "
            "from loopback intent."
        )


print(
    "PASS: routing-intent-v2 "
    "contains 16 devices"
)

print(
    "PASS: routing-intent-v2 "
    "contains 28 eBGP sessions"
)


# ============================================================
# Derive target expectations
# ============================================================

expectations = {}


for target in TARGETS:

    expectations[target] = {
        "loopback":
            loopbacks[target],

        "local_asns":
            set(),

        "interfaces":
            [],

        "neighbors":
            [],
    }


for routing_session in sessions:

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


        if device_name not in (
            expectations
        ):

            continue


        expectations[
            device_name
        ][
            "local_asns"
        ].add(
            int(
                local[
                    "local_asn"
                ]
            )
        )


        expectations[
            device_name
        ][
            "interfaces"
        ].append({
            "name":
                local[
                    "interface"
                ],

            "address":
                (
                    f"{local['local_ip']}"
                    "/31"
                ),

            "peer":
                peer[
                    "device"
                ],

            "fabric":
                routing_session[
                    "fabric"
                ],

            "prefix":
                routing_session[
                    "prefix"
                ],
        })


        expectations[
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

            "local_interface":
                local[
                    "interface"
                ],

            "peer":
                peer[
                    "device"
                ],

            "fabric":
                routing_session[
                    "fabric"
                ],
        })


for target, expected in (
    expectations.items()
):

    if len(
        expected["local_asns"]
    ) != 1:

        abort(
            f"{target}: expected one "
            "local ASN, found "
            f"{sorted(expected['local_asns'])}"
        )


    expected[
        "local_asn"
    ] = next(
        iter(
            expected[
                "local_asns"
            ]
        )
    )


    del expected[
        "local_asns"
    ]


    expected[
        "router_id"
    ] = str(
        ipaddress.ip_interface(
            expected[
                "loopback"
            ]
        ).ip
    )


    expected_links = (
        14
        if "-spine-" in target
        else 2
    )


    if len(
        expected[
            "interfaces"
        ]
    ) != expected_links:

        abort(
            f"{target}: expected "
            f"{expected_links} "
            "interfaces, found "
            f"{len(expected['interfaces'])}."
        )


    if len(
        expected[
            "neighbors"
        ]
    ) != expected_links:

        abort(
            f"{target}: expected "
            f"{expected_links} "
            "neighbors, found "
            f"{len(expected['neighbors'])}."
        )


print()
print("[2] EXPECTED CANARY STATE")


for target in TARGETS:

    expected = (
        expectations[target]
    )

    print()
    print(target)

    print(
        f"  ASN       : "
        f"AS{expected['local_asn']}"
    )

    print(
        f"  Loopback  : "
        f"{expected['loopback']}"
    )

    print(
        f"  Router ID : "
        f"{expected['router_id']}"
    )

    print(
        f"  Links     : "
        f"{len(expected['interfaces'])}"
    )

    print(
        f"  Neighbors : "
        f"{len(expected['neighbors'])}"
    )


# ============================================================
# NetBox object validation
# ============================================================

print()
print("[3] NETBOX DEVICE FOUNDATION")


devices = get_all(
    "/api/dcim/devices/"
)

platforms = get_all(
    "/api/dcim/platforms/"
)

templates = get_all(
    "/api/extras/config-templates/"
)


devices_by_name = {
    item["name"]:
        item
    for item in devices
}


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


template_id = related_id(
    platform.get(
        "config_template"
    )
)


if template_id is None:

    abort(
        "Cisco NX-OS Platform "
        "has no Config Template."
    )


template_matches = [
    item
    for item in templates
    if item.get("id")
    == template_id
]


if len(template_matches) != 1:

    abort(
        "Platform Config Template "
        "could not be resolved."
    )


print(
    f"Platform : "
    f"{platform['name']}"
)

print(
    f"Template : "
    f"{template_matches[0]['name']}"
)


device_details = {}


for target in TARGETS:

    if target not in devices_by_name:

        abort(
            f"{target}: NetBox "
            "device not found."
        )


    detail = get_detail(
        "/api/dcim/devices/",
        devices_by_name[
            target
        ][
            "id"
        ],
    )


    actual_platform = (
        related_name(
            detail.get(
                "platform"
            )
        )
    )


    if (
        actual_platform
        != "Cisco NX-OS"
    ):

        abort(
            f"{target}: expected "
            "Platform Cisco NX-OS, "
            f"found {actual_platform}."
        )


    config_context = (
        detail.get(
            "config_context"
        )
        or {}
    )


    brk_routing = (
        config_context.get(
            "brk_routing"
        )
    )


    if not isinstance(
        brk_routing,
        dict,
    ):

        abort(
            f"{target}: BRK routing "
            "Config Context missing."
        )


    context_devices = (
        brk_routing.get(
            "devices"
        )
        or {}
    )


    if target not in (
        context_devices
    ):

        abort(
            f"{target}: missing "
            "from rendered Config "
            "Context device map."
        )


    context_node = (
        context_devices[
            target
        ]
    )


    expected = (
        expectations[
            target
        ]
    )


    if (
        int(
            context_node[
                "local_asn"
            ]
        )
        != expected[
            "local_asn"
        ]
    ):

        abort(
            f"{target}: Config Context "
            "ASN differs from "
            "routing-intent-v2."
        )


    if (
        context_node[
            "loopback"
        ]
        != expected[
            "loopback"
        ]
    ):

        abort(
            f"{target}: Config Context "
            "loopback differs from "
            "routing-intent-v2."
        )


    device_details[
        target
    ] = detail


    print(
        f"PASS: {target} "
        "Platform + Config Context"
    )


# ============================================================
# Render two canaries
# ============================================================

print()
print("[4] NETBOX RENDER-CONFIG")


rendered = {}


for target in TARGETS:

    device = (
        device_details[
            target
        ]
    )


    endpoint = (
        f"{NETBOX_URL}"
        f"/api/dcim/devices/"
        f"{device['id']}"
        f"/render-config/"
    )


    response = session.post(
        endpoint,
        json={},
        headers={
            "Accept":
                "text/plain",
        },
        timeout=30,
    )


    if response.status_code != 200:

        print()
        print(
            f"RENDER FAILED: "
            f"{target}"
        )

        print(
            f"HTTP "
            f"{response.status_code}"
        )

        print(
            response.text[:5000]
        )

        abort(
            f"{target}: "
            "render-config failed."
        )


    config = (
        response.text
        .replace(
            "\r\n",
            "\n",
        )
        .replace(
            "\r",
            "\n",
        )
    )


    if not config.strip():

        abort(
            f"{target}: rendered "
            "configuration is empty."
        )


    rendered[
        target
    ] = config


    output_file = (
        OUTPUT_DIR
        / f"{target}.cfg"
    )


    output_file.write_text(
        config,
        encoding="utf-8",
    )


    print(
        f"PASS: rendered {target}"
    )

    print(
        f"      HTTP     : "
        f"{response.status_code}"
    )

    print(
        f"      Bytes    : "
        f"{len(config.encode('utf-8'))}"
    )

    print(
        f"      SHA256   : "
        f"{sha256_text(config)}"
    )

    print(
        f"      Evidence : "
        f"{output_file}"
    )


# ============================================================
# Semantic validation
# ============================================================

print()
print("[5] RENDERED CONFIGURATION VALIDATION")


validation_results = {}


for target in TARGETS:

    config = (
        rendered[
            target
        ]
    )

    expected = (
        expectations[
            target
        ]
    )


    failures = []


    required_strings = [
        f"hostname {target}",

        "feature bgp",

        "feature bfd",

        (
            "vrf context "
            "DUB-FABRIC-UNDERLAY"
        ),

        "interface Loopback0",

        (
            f"ip address "
            f"{expected['loopback']}"
        ),

        (
            f"router bgp "
            f"{expected['local_asn']}"
        ),

        (
            f"router-id "
            f"{expected['router_id']}"
        ),

        (
            f"network "
            f"{expected['loopback']}"
        ),

        "maximum-paths 2",

        (
            "bestpath as-path "
            "multipath-relax"
        ),
    ]


    for required in (
        required_strings
    ):

        if required not in config:

            failures.append(
                "Missing required "
                f"configuration: "
                f"{required}"
            )


    # Every routed interface
    for interface in (
        expected[
            "interfaces"
        ]
    ):

        required_interface = (
            f"interface "
            f"{interface['name']}"
        )

        required_address = (
            f"ip address "
            f"{interface['address']}"
        )


        if (
            required_interface
            not in config
        ):

            failures.append(
                f"Missing interface "
                f"{interface['name']}"
            )


        if (
            required_address
            not in config
        ):

            failures.append(
                f"Missing address "
                f"{interface['address']}"
            )


        # P2P link prefixes must not
        # be advertised as BGP networks.
        if (
            f"network "
            f"{interface['prefix']}"
            in config
        ):

            failures.append(
                "Point-to-point prefix "
                f"advertised unexpectedly: "
                f"{interface['prefix']}"
            )


    # Every eBGP neighbor
    for neighbor in (
        expected[
            "neighbors"
        ]
    ):

        required_neighbor = (
            f"neighbor "
            f"{neighbor['ip']}"
        )

        required_remote_as = (
            f"remote-as "
            f"{neighbor['remote_asn']}"
        )

        required_source = (
            f"update-source "
            f"{neighbor['local_interface']}"
        )


        if (
            required_neighbor
            not in config
        ):

            failures.append(
                f"Missing neighbor "
                f"{neighbor['ip']}"
            )


        if (
            required_remote_as
            not in config
        ):

            failures.append(
                "Missing remote-as "
                f"{neighbor['remote_asn']}"
            )


        if (
            required_source
            not in config
        ):

            failures.append(
                "Missing update-source "
                f"{neighbor['local_interface']}"
            )


    neighbor_lines = re.findall(
        r"(?m)^\s*neighbor\s+\S+\s*$",
        config,
    )


    expected_neighbor_count = len(
        expected[
            "neighbors"
        ]
    )


    if (
        len(neighbor_lines)
        != expected_neighbor_count
    ):

        failures.append(
            "Neighbor stanza count "
            f"expected "
            f"{expected_neighbor_count}, "
            f"found "
            f"{len(neighbor_lines)}."
        )


    bfd_count = len(
        re.findall(
            r"(?m)^\s*bfd singlehop\s*$",
            config,
        )
    )


    if (
        bfd_count
        != expected_neighbor_count
    ):

        failures.append(
            f"BFD count expected "
            f"{expected_neighbor_count}, "
            f"found {bfd_count}."
        )


    network_lines = re.findall(
        r"(?m)^\s*network\s+\S+\s*$",
        config,
    )


    if len(network_lines) != 1:

        failures.append(
            "Expected exactly one "
            "BGP network statement, "
            f"found {len(network_lines)}."
        )


    forbidden_markers = [
        "{{",
        "{%",
        "StrictUndefined",
    ]


    for marker in (
        forbidden_markers
    ):

        if marker in config:

            failures.append(
                "Unrendered Jinja "
                f"marker detected: "
                f"{marker}"
            )


    validation_results[
        target
    ] = {
        "status":
            (
                "PASS"
                if not failures
                else "FAIL"
            ),

        "expected_local_asn":
            expected[
                "local_asn"
            ],

        "expected_loopback":
            expected[
                "loopback"
            ],

        "expected_neighbors":
            expected_neighbor_count,

        "rendered_neighbor_stanzas":
            len(
                neighbor_lines
            ),

        "rendered_bfd_statements":
            bfd_count,

        "rendered_network_statements":
            len(
                network_lines
            ),

        "sha256":
            sha256_text(
                config
            ),

        "failures":
            failures,
    }


    print()
    print(target)

    print(
        f"  ASN validation       : "
        f"{'PASS' if not any('router bgp' in x for x in failures) else 'FAIL'}"
    )

    print(
        f"  Expected neighbors   : "
        f"{expected_neighbor_count}"
    )

    print(
        f"  Rendered neighbors   : "
        f"{len(neighbor_lines)}"
    )

    print(
        f"  BFD statements       : "
        f"{bfd_count}"
    )

    print(
        f"  BGP networks         : "
        f"{len(network_lines)}"
    )


    if failures:

        print(
            "  Result               : FAIL"
        )

        for failure in failures:

            print(
                f"    - {failure}"
            )

    else:

        print(
            "  Result               : PASS"
        )


# ============================================================
# Evidence
# ============================================================

summary = {
    "mode":
        "render-only",

    "netbox_object_writes":
        False,

    "network_device_writes":
        False,

    "targets":
        validation_results,
}


json_file = (
    OUTPUT_DIR
    / "brick-b01-canary-render-validation.json"
)


json_file.write_text(
    json.dumps(
        summary,
        indent=2,
    ),
    encoding="utf-8",
)


text_file = (
    OUTPUT_DIR
    / "brick-b01-canary-render-validation.txt"
)


with text_file.open(
    "w",
    encoding="utf-8",
) as handle:

    handle.write(
        "BRK-B01 CANARY CONFIGURATION "
        "RENDER VALIDATION\n"
    )

    handle.write(
        "=" * 72
        + "\n"
    )


    for target in TARGETS:

        result = (
            validation_results[
                target
            ]
        )

        handle.write(
            f"\n{target}\n"
        )

        handle.write(
            f"Status: "
            f"{result['status']}\n"
        )

        handle.write(
            f"ASN: "
            f"AS{result['expected_local_asn']}\n"
        )

        handle.write(
            f"Loopback: "
            f"{result['expected_loopback']}\n"
        )

        handle.write(
            f"Neighbors: "
            f"{result['rendered_neighbor_stanzas']}\n"
        )

        handle.write(
            f"SHA256: "
            f"{result['sha256']}\n"
        )


all_pass = all(
    result["status"]
    == "PASS"
    for result in (
        validation_results.values()
    )
)


print()
print("[6] FINAL RESULT")


if not all_pass:

    print(
        "BRK-B01 CANARY CONFIGURATION "
        "RENDER: FAIL"
    )

    print(
        f"JSON evidence : "
        f"{json_file}"
    )

    print(
        f"Text evidence : "
        f"{text_file}"
    )

    sys.exit(1)


print(
    "PASS: Spine-A candidate "
    "configuration validated"
)

print(
    "PASS: ToR-A candidate "
    "configuration validated"
)

print(
    "PASS: configuration was "
    "rendered from NetBox "
    "Platform + Config Context"
)

print()
print(
    f"JSON evidence : "
    f"{json_file}"
)

print(
    f"Text evidence : "
    f"{text_file}"
)


print()
print("=" * 104)
print(
    "BRK-B01 CANARY CONFIGURATION "
    "RENDER: PASS"
)
print(
    "No NetBox objects were modified."
)
print(
    "No configuration was pushed "
    "to any network device."
)
print("=" * 104)
