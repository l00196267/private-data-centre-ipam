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
    / "brk-b01-full"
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
                f"HTTP {response.status_code}"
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


def sha256_text(value):

    return hashlib.sha256(
        value.encode(
            "utf-8"
        )
    ).hexdigest()


print("=" * 106)
print(
    "BRK-B01 FULL FABRIC "
    "CONFIGURATION RENDER VALIDATION"
)
print("=" * 106)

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
# Intent validation
# ============================================================

loopbacks = intent.get(
    "loopbacks",
    {}
)

sessions = intent.get(
    "sessions",
    []
)

targets = sorted(
    loopbacks.keys()
)


print()
print("[1] ROUTING INTENT")


if len(targets) != 16:

    abort(
        f"Expected 16 devices, "
        f"found {len(targets)}."
    )


if len(sessions) != 28:

    abort(
        f"Expected 28 eBGP sessions, "
        f"found {len(sessions)}."
    )


spines = [
    name
    for name in targets
    if "-spine-" in name
]

tors = [
    name
    for name in targets
    if "-tor-" in name
]


if len(spines) != 2:
    abort(
        f"Expected 2 spines, "
        f"found {len(spines)}."
    )


if len(tors) != 14:
    abort(
        f"Expected 14 ToRs, "
        f"found {len(tors)}."
    )


print(
    "PASS: 16 BRK-B01 devices"
)

print(
    "PASS: 2 Spines + 14 ToRs"
)

print(
    "PASS: 28 eBGP sessions"
)


# ============================================================
# Build independent expected state
# ============================================================

expected = {}


for target in targets:

    expected[target] = {
        "loopback":
            loopbacks[target],

        "router_id":
            str(
                ipaddress.ip_interface(
                    loopbacks[target]
                ).ip
            ),

        "asn":
            None,

        "interfaces":
            [],

        "neighbors":
            [],
    }


for bgp_session in sessions:

    fabric = bgp_session[
        "fabric"
    ]

    prefix = bgp_session[
        "prefix"
    ]


    for side, peer_side in (
        ("spine", "tor"),
        ("tor", "spine"),
    ):

        local = bgp_session[
            side
        ]

        peer = bgp_session[
            peer_side
        ]

        name = local[
            "device"
        ]


        if name not in expected:

            abort(
                f"Unexpected device "
                f"in session: {name}"
            )


        local_asn = int(
            local[
                "local_asn"
            ]
        )


        if (
            expected[name]["asn"]
            is not None
            and expected[name]["asn"]
            != local_asn
        ):

            abort(
                f"{name}: inconsistent "
                "local ASN."
            )


        expected[name]["asn"] = (
            local_asn
        )


        expected[name][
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

            "prefix":
                prefix,

            "fabric":
                fabric,

            "peer":
                peer[
                    "device"
                ],
        })


        expected[name][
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

            "interface":
                local[
                    "interface"
                ],

            "fabric":
                fabric,

            "peer":
                peer[
                    "device"
                ],
        })


for name in targets:

    desired = expected[name]

    expected_links = (
        14
        if name in spines
        else 2
    )


    if desired["asn"] is None:

        abort(
            f"{name}: ASN missing."
        )


    if (
        len(
            desired[
                "interfaces"
            ]
        )
        != expected_links
    ):

        abort(
            f"{name}: expected "
            f"{expected_links} links, "
            f"found "
            f"{len(desired['interfaces'])}."
        )


    if (
        len(
            desired[
                "neighbors"
            ]
        )
        != expected_links
    ):

        abort(
            f"{name}: expected "
            f"{expected_links} neighbors, "
            f"found "
            f"{len(desired['neighbors'])}."
        )


print()
print("[2] EXPECTED FABRIC STATE")

print(
    "Spine neighbor count : 14 each"
)

print(
    "ToR neighbor count   : 2 each"
)

print(
    "Total neighbor sides : 56"
)


total_neighbor_sides = sum(
    len(
        item[
            "neighbors"
        ]
    )
    for item in expected.values()
)


if total_neighbor_sides != 56:

    abort(
        f"Expected 56 neighbor sides, "
        f"found {total_neighbor_sides}."
    )


# ============================================================
# NetBox foundation
# ============================================================

print()
print("[3] NETBOX FOUNDATION")


devices = get_all(
    "/api/dcim/devices/"
)

devices_by_name = {
    item["name"]:
        item
    for item in devices
}


details = {}


for target in targets:

    if target not in devices_by_name:

        abort(
            f"{target}: NetBox "
            "device missing."
        )


    detail = get_detail(
        "/api/dcim/devices/",
        devices_by_name[
            target
        ][
            "id"
        ],
    )


    if (
        related_name(
            detail.get(
                "platform"
            )
        )
        != "Cisco NX-OS"
    ):

        abort(
            f"{target}: Platform "
            "is not Cisco NX-OS."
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
            f"{target}: routing "
            "Config Context missing."
        )


    context_devices = (
        brk_routing.get(
            "devices"
        )
        or {}
    )


    if target not in context_devices:

        abort(
            f"{target}: missing "
            "from Config Context."
        )


    node = (
        context_devices[
            target
        ]
    )


    desired = expected[
        target
    ]


    if (
        int(
            node[
                "local_asn"
            ]
        )
        != desired[
            "asn"
        ]
    ):

        abort(
            f"{target}: ASN mismatch "
            "between Config Context "
            "and routing intent."
        )


    if (
        node[
            "loopback"
        ]
        != desired[
            "loopback"
        ]
    ):

        abort(
            f"{target}: Loopback "
            "mismatch between Config "
            "Context and routing intent."
        )


    details[target] = detail


print(
    "PASS: all 16 devices use "
    "Cisco NX-OS"
)

print(
    "PASS: all 16 devices receive "
    "BRK-B01 routing context"
)


# ============================================================
# Render + validate
# ============================================================

print()
print("[4] FULL FABRIC RENDER")


results = {}


for index, target in enumerate(
    targets,
    start=1,
):

    detail = details[
        target
    ]

    desired = expected[
        target
    ]


    endpoint = (
        f"{NETBOX_URL}"
        f"/api/dcim/devices/"
        f"{detail['id']}"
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
            "Full fabric render failed."
        )


    config = (
        response.text
        .replace(
            "\r\n",
            "\n"
        )
        .replace(
            "\r",
            "\n"
        )
    )


    failures = []


    if not config.strip():

        failures.append(
            "Rendered configuration "
            "is empty."
        )


    required_once = [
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
            f"{desired['loopback']}"
        ),
        (
            f"router bgp "
            f"{desired['asn']}"
        ),
        (
            f"router-id "
            f"{desired['router_id']}"
        ),
        (
            f"network "
            f"{desired['loopback']}"
        ),
        "maximum-paths 2",
        (
            "bestpath as-path "
            "multipath-relax"
        ),
    ]


    for item in required_once:

        if config.count(item) != 1:

            failures.append(
                f"Expected exactly one "
                f"'{item}', found "
                f"{config.count(item)}."
            )


    # Routed links
    for interface in (
        desired[
            "interfaces"
        ]
    ):

        checks = [
            (
                f"interface "
                f"{interface['name']}"
            ),
            "no switchport",
            (
                "vrf member "
                "DUB-FABRIC-UNDERLAY"
            ),
            (
                f"ip address "
                f"{interface['address']}"
            ),
        ]


        for check in checks:

            if check not in config:

                failures.append(
                    f"{target}: missing "
                    f"'{check}'."
                )


        # /31 transit prefixes must
        # never be BGP network statements.
        if (
            f"network "
            f"{interface['prefix']}"
            in config
        ):

            failures.append(
                f"{target}: transit "
                f"prefix "
                f"{interface['prefix']} "
                "advertised unexpectedly."
            )


    # Neighbors
    for neighbor in (
        desired[
            "neighbors"
        ]
    ):

        checks = [
            (
                f"neighbor "
                f"{neighbor['ip']}"
            ),
            (
                f"remote-as "
                f"{neighbor['remote_asn']}"
            ),
            (
                f"update-source "
                f"{neighbor['interface']}"
            ),
            (
                f"description "
                f"{neighbor['peer']}"
            ),
            "bfd singlehop",
        ]


        for check in checks:

            if check not in config:

                failures.append(
                    f"{target}: neighbor "
                    f"{neighbor['ip']} "
                    f"missing '{check}'."
                )


    expected_neighbor_count = len(
        desired[
            "neighbors"
        ]
    )


    neighbor_count = len(
        re.findall(
            r"(?m)^\s*neighbor\s+"
            r"\d+\.\d+\.\d+\.\d+\s*$",
            config,
        )
    )


    bfd_count = len(
        re.findall(
            r"(?m)^\s*bfd singlehop\s*$",
            config,
        )
    )


    update_source_count = len(
        re.findall(
            r"(?m)^\s*update-source\s+\S+\s*$",
            config,
        )
    )


    network_lines = re.findall(
        r"(?m)^\s*network\s+(\S+)\s*$",
        config,
    )


    if (
        neighbor_count
        != expected_neighbor_count
    ):

        failures.append(
            "Neighbor count mismatch: "
            f"expected "
            f"{expected_neighbor_count}, "
            f"found {neighbor_count}."
        )


    if (
        bfd_count
        != expected_neighbor_count
    ):

        failures.append(
            "BFD count mismatch: "
            f"expected "
            f"{expected_neighbor_count}, "
            f"found {bfd_count}."
        )


    if (
        update_source_count
        != expected_neighbor_count
    ):

        failures.append(
            "update-source count "
            f"mismatch: expected "
            f"{expected_neighbor_count}, "
            f"found "
            f"{update_source_count}."
        )


    if network_lines != [
        desired[
            "loopback"
        ]
    ]:

        failures.append(
            "BGP network policy "
            "differs from Loopback-only "
            f"policy: {network_lines}"
        )


    forbidden = [
        "{{",
        "{%",
        "StrictUndefined",
        "password ",
        "secret ",
        "enable secret",
        "copy running-config",
        "write memory",
        "reload",
        "erase",
    ]


    for marker in forbidden:

        if (
            marker.lower()
            in config.lower()
        ):

            failures.append(
                f"Forbidden marker: "
                f"{marker}"
            )


    digest = sha256_text(
        config
    )


    output_file = (
        OUTPUT_DIR
        / f"{target}.cfg"
    )


    output_file.write_text(
        config,
        encoding="utf-8",
    )


    status = (
        "PASS"
        if not failures
        else "FAIL"
    )


    results[target] = {
        "status":
            status,

        "role":
            (
                "spine"
                if target in spines
                else "tor"
            ),

        "asn":
            desired["asn"],

        "loopback":
            desired["loopback"],

        "expected_neighbors":
            expected_neighbor_count,

        "neighbor_count":
            neighbor_count,

        "bfd_count":
            bfd_count,

        "update_source_count":
            update_source_count,

        "bgp_networks":
            network_lines,

        "bytes":
            len(
                config.encode(
                    "utf-8"
                )
            ),

        "sha256":
            digest,

        "failures":
            failures,
    }


    print(
        f"[{index:02}/16] "
        f"{target:<28} "
        f"AS{desired['asn']:<5} "
        f"peers={neighbor_count:<2} "
        f"{status}"
    )


    if failures:

        for failure in failures:

            print(
                f"        FAIL: "
                f"{failure}"
            )


# ============================================================
# Aggregate validation
# ============================================================

print()
print("[5] AGGREGATE VALIDATION")


failed_devices = [
    name
    for name, result
    in results.items()
    if result[
        "status"
    ] != "PASS"
]


total_rendered_neighbors = sum(
    result[
        "neighbor_count"
    ]
    for result in results.values()
)


total_bfd = sum(
    result[
        "bfd_count"
    ]
    for result in results.values()
)


total_update_source = sum(
    result[
        "update_source_count"
    ]
    for result in results.values()
)


unique_hashes = {
    result[
        "sha256"
    ]
    for result in results.values()
}


print(
    f"Rendered devices       : "
    f"{len(results)}"
)

print(
    f"Spines                 : "
    f"{len(spines)}"
)

print(
    f"ToRs                   : "
    f"{len(tors)}"
)

print(
    f"Neighbor sides         : "
    f"{total_rendered_neighbors}"
)

print(
    f"BFD statements         : "
    f"{total_bfd}"
)

print(
    f"update-source          : "
    f"{total_update_source}"
)

print(
    f"Unique config hashes   : "
    f"{len(unique_hashes)}"
)

print(
    f"Failed devices         : "
    f"{len(failed_devices)}"
)


if len(results) != 16:
    abort(
        "Expected 16 rendered devices."
    )


if total_rendered_neighbors != 56:
    abort(
        "Expected 56 total "
        "neighbor sides."
    )


if total_bfd != 56:
    abort(
        "Expected 56 total "
        "BFD statements."
    )


if total_update_source != 56:
    abort(
        "Expected 56 total "
        "update-source statements."
    )


if len(unique_hashes) != 16:
    abort(
        "Expected each device "
        "configuration to have a "
        "unique SHA256 hash."
    )


# ============================================================
# Evidence
# ============================================================

summary = {
    "mode":
        "render-only",

    "brick":
        "BRK-B01",

    "rendered_devices":
        len(results),

    "spines":
        len(spines),

    "tors":
        len(tors),

    "ebgp_sessions":
        28,

    "neighbor_sides":
        total_rendered_neighbors,

    "bfd_statements":
        total_bfd,

    "update_source_statements":
        total_update_source,

    "unique_config_hashes":
        len(unique_hashes),

    "netbox_object_writes":
        False,

    "network_device_writes":
        False,

    "results":
        results,
}


json_file = (
    OUTPUT_DIR
    / "brick-b01-full-render-validation.json"
)

txt_file = (
    OUTPUT_DIR
    / "brick-b01-full-render-validation.txt"
)


json_file.write_text(
    json.dumps(
        summary,
        indent=2,
    ),
    encoding="utf-8",
)


with txt_file.open(
    "w",
    encoding="utf-8",
) as handle:

    handle.write(
        "BRK-B01 FULL FABRIC "
        "RENDER VALIDATION\n"
    )

    handle.write(
        "=" * 76
        + "\n"
    )

    handle.write(
        "Devices: 16\n"
    )

    handle.write(
        "Spines: 2\n"
    )

    handle.write(
        "ToRs: 14\n"
    )

    handle.write(
        "eBGP sessions: 28\n"
    )

    handle.write(
        f"Neighbor sides: "
        f"{total_rendered_neighbors}\n"
    )

    handle.write(
        f"BFD statements: "
        f"{total_bfd}\n"
    )

    handle.write(
        f"Unique hashes: "
        f"{len(unique_hashes)}\n"
    )


    for name, result in (
        results.items()
    ):

        handle.write(
            f"\n{name}\n"
        )

        handle.write(
            f"Status: "
            f"{result['status']}\n"
        )

        handle.write(
            f"ASN: "
            f"AS{result['asn']}\n"
        )

        handle.write(
            f"Neighbors: "
            f"{result['neighbor_count']}\n"
        )

        handle.write(
            f"SHA256: "
            f"{result['sha256']}\n"
        )


print()
print("[6] FINAL RESULT")


if failed_devices:

    print(
        "BRK-B01 FULL FABRIC "
        "CONFIGURATION RENDER: FAIL"
    )

    print(
        "Failed devices:"
    )

    for device in (
        failed_devices
    ):

        print(
            f"  - {device}"
        )

    sys.exit(1)


print(
    "PASS: all 16 BRK-B01 "
    "candidate configurations rendered"
)

print(
    "PASS: 56 expected BGP "
    "neighbor sides validated"
)

print(
    "PASS: 56 BFD statements "
    "validated"
)

print(
    "PASS: 56 update-source "
    "statements validated"
)

print(
    "PASS: all devices advertise "
    "Loopback0 only"
)

print(
    "PASS: 16 unique configuration "
    "hashes generated"
)

print(
    "PASS: no NetBox objects modified"
)

print(
    "PASS: no network device "
    "was contacted"
)

print()
print(
    f"JSON evidence : "
    f"{json_file}"
)

print(
    f"Text evidence : "
    f"{txt_file}"
)

print()
print("=" * 106)
print(
    "BRK-B01 FULL FABRIC "
    "CONFIGURATION RENDER: PASS"
)
print("=" * 106)
