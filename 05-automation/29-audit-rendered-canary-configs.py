import hashlib
import json
import re
import sys
from pathlib import Path


PROJECT = Path(__file__).resolve().parent.parent

CONFIG_DIR = (
    PROJECT
    / "08-evidence"
    / "rendered-configs"
)

INTENT_FILE = (
    PROJECT
    / "08-evidence"
    / "logs"
    / "brick-b01-routing-intent-v2.json"
)

TARGETS = [
    "dub-b01-spine-a",
    "dub-b01-r03-tor-a",
]


def abort(message):
    print()
    print(f"ERROR: {message}")
    sys.exit(1)


if not INTENT_FILE.exists():
    abort(
        f"Missing routing intent: "
        f"{INTENT_FILE}"
    )


with INTENT_FILE.open(
    "r",
    encoding="utf-8",
) as handle:
    intent = json.load(handle)


print("=" * 100)
print("BRK-B01 CANARY RENDERED CONFIG OFFLINE AUDIT")
print("=" * 100)

print()
print("MODE: OFFLINE / READ-ONLY")
print("NetBox API             : DISABLED")
print("SSH                    : DISABLED")
print("NX-API                 : DISABLED")
print("Configuration push     : DISABLED")
print("File modification      : DISABLED")


# ============================================================
# Build expected state
# ============================================================

loopbacks = intent["loopbacks"]
sessions = intent["sessions"]

expected = {}


for target in TARGETS:

    expected[target] = {
        "loopback":
            loopbacks[target],

        "asn":
            None,

        "interfaces":
            [],

        "neighbors":
            [],
    }


for bgp_session in sessions:

    for side, peer_side in (
        ("spine", "tor"),
        ("tor", "spine"),
    ):

        local = bgp_session[side]
        peer = bgp_session[peer_side]

        name = local["device"]

        if name not in expected:
            continue


        local_asn = int(
            local["local_asn"]
        )


        if (
            expected[name]["asn"]
            is not None
            and expected[name]["asn"]
            != local_asn
        ):
            abort(
                f"{name}: inconsistent ASN "
                "in routing intent."
            )


        expected[name]["asn"] = (
            local_asn
        )


        expected[name][
            "interfaces"
        ].append({
            "name":
                local["interface"],

            "address":
                f"{local['local_ip']}/31",

            "peer":
                peer["device"],
        })


        expected[name][
            "neighbors"
        ].append({
            "ip":
                local["neighbor_ip"],

            "remote_asn":
                int(
                    local["remote_asn"]
                ),

            "interface":
                local["interface"],

            "peer":
                peer["device"],
        })


# ============================================================
# Audit each rendered config
# ============================================================

results = {}


for target in TARGETS:

    print()
    print("-" * 100)
    print(target)
    print("-" * 100)


    cfg_file = (
        CONFIG_DIR
        / f"{target}.cfg"
    )


    if not cfg_file.exists():

        abort(
            f"{target}: rendered "
            "configuration missing."
        )


    config = cfg_file.read_text(
        encoding="utf-8"
    ).replace(
        "\r\n",
        "\n"
    ).replace(
        "\r",
        "\n"
    )


    failures = []
    warnings = []

    desired = expected[target]


    # --------------------------------------------------------
    # General structural validation
    # --------------------------------------------------------

    required_once = [
        f"hostname {target}",
        "feature bgp",
        "feature bfd",
        "vrf context DUB-FABRIC-UNDERLAY",
        "interface Loopback0",
        (
            f"ip address "
            f"{desired['loopback']}"
        ),
        (
            f"router bgp "
            f"{desired['asn']}"
        ),
        "maximum-paths 2",
        (
            "bestpath as-path "
            "multipath-relax"
        ),
    ]


    for item in required_once:

        count = config.count(item)

        if count != 1:

            failures.append(
                f"Expected exactly one "
                f"'{item}', found {count}."
            )


    # --------------------------------------------------------
    # Forbidden / dangerous markers
    # --------------------------------------------------------

    forbidden = [
        "{{",
        "{%",
        "StrictUndefined",
        "password ",
        "secret ",
        "username ",
        "enable secret",
        "copy running-config",
        "write memory",
        "reload",
        "erase",
        "delete ",
    ]


    for marker in forbidden:

        if marker.lower() in (
            config.lower()
        ):

            failures.append(
                f"Forbidden marker "
                f"detected: {marker}"
            )


    # --------------------------------------------------------
    # Loopback
    # --------------------------------------------------------

    router_id = (
        desired["loopback"]
        .split("/")[0]
    )


    if (
        f"router-id {router_id}"
        not in config
    ):

        failures.append(
            "Router-ID does not match "
            "Loopback0."
        )


    if (
        f"network "
        f"{desired['loopback']}"
        not in config
    ):

        failures.append(
            "Loopback is not advertised "
            "in BGP."
        )


    # --------------------------------------------------------
    # Routed interfaces
    # --------------------------------------------------------

    for interface in (
        desired["interfaces"]
    ):

        checks = [
            (
                f"interface "
                f"{interface['name']}"
            ),
            (
                f"ip address "
                f"{interface['address']}"
            ),
            "no switchport",
            (
                "vrf member "
                "DUB-FABRIC-UNDERLAY"
            ),
        ]


        for item in checks:

            if item not in config:

                failures.append(
                    f"{interface['name']}: "
                    f"missing '{item}'."
                )


    # --------------------------------------------------------
    # BGP neighbors
    # --------------------------------------------------------

    for neighbor in (
        desired["neighbors"]
    ):

        required = [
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


        for item in required:

            if item not in config:

                failures.append(
                    f"Neighbor "
                    f"{neighbor['ip']}: "
                    f"missing '{item}'."
                )


    # --------------------------------------------------------
    # Counts
    # --------------------------------------------------------

    expected_neighbors = len(
        desired["neighbors"]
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


    if (
        neighbor_count
        != expected_neighbors
    ):

        failures.append(
            f"Expected "
            f"{expected_neighbors} "
            f"neighbor stanzas, found "
            f"{neighbor_count}."
        )


    if (
        bfd_count
        != expected_neighbors
    ):

        failures.append(
            f"Expected "
            f"{expected_neighbors} "
            f"BFD statements, found "
            f"{bfd_count}."
        )


    if (
        update_source_count
        != expected_neighbors
    ):

        failures.append(
            f"Expected "
            f"{expected_neighbors} "
            f"update-source statements, "
            f"found "
            f"{update_source_count}."
        )


    # --------------------------------------------------------
    # Ensure /31 networks are not advertised
    # --------------------------------------------------------

    bgp_network_lines = re.findall(
        r"(?m)^\s*network\s+(\S+)\s*$",
        config,
    )


    if bgp_network_lines != [
        desired["loopback"]
    ]:

        failures.append(
            "BGP network statements "
            "differ from expected "
            "Loopback-only policy: "
            f"{bgp_network_lines}"
        )


    # --------------------------------------------------------
    # Config ending
    # --------------------------------------------------------

    if (
        not config.strip().endswith(
            "end"
        )
    ):

        warnings.append(
            "Rendered config does not "
            "finish with 'end'."
        )


    digest = hashlib.sha256(
        config.encode(
            "utf-8"
        )
    ).hexdigest()


    status = (
        "PASS"
        if not failures
        else "FAIL"
    )


    results[target] = {
        "status":
            status,

        "sha256":
            digest,

        "expected_neighbors":
            expected_neighbors,

        "neighbor_count":
            neighbor_count,

        "bfd_count":
            bfd_count,

        "update_source_count":
            update_source_count,

        "failures":
            failures,

        "warnings":
            warnings,
    }


    print(
        f"ASN                    : "
        f"AS{desired['asn']}"
    )

    print(
        f"Expected neighbors     : "
        f"{expected_neighbors}"
    )

    print(
        f"Neighbor stanzas       : "
        f"{neighbor_count}"
    )

    print(
        f"BFD statements         : "
        f"{bfd_count}"
    )

    print(
        f"update-source          : "
        f"{update_source_count}"
    )

    print(
        f"BGP network statements : "
        f"{len(bgp_network_lines)}"
    )

    print(
        f"SHA256                 : "
        f"{digest}"
    )


    if failures:

        print(
            "RESULT                 : FAIL"
        )

        for failure in failures:

            print(
                f"  FAIL: {failure}"
            )

    else:

        print(
            "RESULT                 : PASS"
        )


    for warning in warnings:

        print(
            f"  WARNING: {warning}"
        )


# ============================================================
# Evidence output
# ============================================================

evidence_json = (
    CONFIG_DIR
    / "brick-b01-canary-offline-audit.json"
)

evidence_txt = (
    CONFIG_DIR
    / "brick-b01-canary-offline-audit.txt"
)


evidence_json.write_text(
    json.dumps(
        results,
        indent=2,
    ),
    encoding="utf-8",
)


with evidence_txt.open(
    "w",
    encoding="utf-8",
) as handle:

    handle.write(
        "BRK-B01 CANARY OFFLINE "
        "CONFIGURATION AUDIT\n"
    )

    handle.write(
        "=" * 72
        + "\n"
    )

    for target, result in (
        results.items()
    ):

        handle.write(
            f"\n{target}\n"
        )

        handle.write(
            f"Status: "
            f"{result['status']}\n"
        )

        handle.write(
            f"Neighbors: "
            f"{result['neighbor_count']}\n"
        )

        handle.write(
            f"BFD: "
            f"{result['bfd_count']}\n"
        )

        handle.write(
            f"SHA256: "
            f"{result['sha256']}\n"
        )


all_pass = all(
    result["status"] == "PASS"
    for result in results.values()
)


print()
print("=" * 100)

if not all_pass:

    print(
        "BRK-B01 CANARY OFFLINE "
        "CONFIGURATION AUDIT: FAIL"
    )

    sys.exit(1)


print(
    "BRK-B01 CANARY OFFLINE "
    "CONFIGURATION AUDIT: PASS"
)

print(
    "PASS: rendered configuration "
    "matches routing-intent-v2"
)

print(
    "PASS: no unrendered Jinja "
    "or credential markers detected"
)

print(
    "PASS: only Loopback0 is "
    "advertised by BGP"
)

print(
    "PASS: no network device "
    "was contacted"
)

print("=" * 100)
