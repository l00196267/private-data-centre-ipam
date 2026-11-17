import json
import os
import sys
from collections import Counter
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

JSON_OUT = (
    PROJECT
    / "08-evidence"
    / "logs"
    / "brick-b01-asn-correction-plan.json"
)

CORRECTED_INTENT = (
    PROJECT
    / "08-evidence"
    / "logs"
    / "brick-b01-routing-intent-v2.json"
)

TEXT_OUT = (
    PROJECT
    / "08-evidence"
    / "logs"
    / "brick-b01-asn-correction-plan.txt"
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


print("=" * 96)
print("BRK-B01 ASN STRATEGY CORRECTION PLANNER")
print("=" * 96)

print()
print("MODE: READ-ONLY")
print("GET: ENABLED")
print("POST: DISABLED")
print("PATCH: DISABLED")
print("DELETE: DISABLED")


with INTENT_FILE.open(
    "r",
    encoding="utf-8",
) as handle:

    intent = json.load(handle)


asns = get_all(
    "/api/ipam/asns/"
)

asn_ranges = get_all(
    "/api/ipam/asn-ranges/"
)


print()
print("[1] CURRENT ASN STATE")

print(
    f"ASNs       : {len(asns)}"
)

print(
    f"ASN Ranges : {len(asn_ranges)}"
)


existing_asns = {
    int(item["asn"]):
        item
    for item in asns
}


for asn in sorted(
    existing_asns
):

    description = (
        existing_asns[asn]
        .get("description")
        or ""
    )

    print(
        f"AS{asn:<5} "
        f"{description}"
    )


# ============================================================
# Validate existing spine ASNs
# ============================================================

print()
print("[2] SPINE ASN VALIDATION")


for asn in (
    65001,
    65002,
):

    if asn not in existing_asns:

        abort(
            f"Required spine "
            f"AS{asn} missing."
        )

    print(
        f"PASS: AS{asn} exists"
    )


# ============================================================
# Discover ToRs from routing intent
# ============================================================

sessions = intent.get(
    "sessions",
    []
)


tor_names = sorted({
    session["tor"]["device"]
    for session in sessions
})


if len(tor_names) != 14:

    abort(
        f"Expected 14 ToRs, "
        f"found {len(tor_names)}."
    )


print()
print("[3] UNIQUE TOR ASN PLAN")


tor_asns = {}


for index, name in enumerate(
    tor_names,
    start=65111,
):

    tor_asns[name] = index


if len(set(
    tor_asns.values()
)) != 14:

    abort(
        "Duplicate ToR ASN detected."
    )


for name in tor_names:

    print(
        f"{name:<28} "
        f"AS{tor_asns[name]}"
    )


# ============================================================
# ASN Range validation
# ============================================================

print()
print("[4] ASN RANGE VALIDATION")


range_match = None


for item in asn_ranges:

    start = int(
        item["start"]
    )

    end = int(
        item["end"]
    )

    if (
        start <= 65111
        and end >= 65124
    ):

        range_match = item
        break


if range_match is None:

    abort(
        "No ASN Range contains "
        "AS65111-AS65124."
    )


print(
    f"PASS: ASN Range "
    f"{range_match['start']}-"
    f"{range_match['end']} "
    "covers all 14 ToR ASNs"
)


# ============================================================
# NetBox creation plan
# ============================================================

print()
print("[5] NETBOX ASN OBJECT PLAN")


create_asns = []
reuse_asns = []


for name in tor_names:

    asn = tor_asns[
        name
    ]

    if asn in existing_asns:

        print(
            f"REUSE AS{asn:<5} "
            f"{name}"
        )

        reuse_asns.append(
            asn
        )

    else:

        print(
            f"CREATE AS{asn:<5} "
            f"{name}"
        )

        create_asns.append(
            {
                "asn":
                    asn,

                "device":
                    name,

                "description":
                    (
                        "BRK-B01 ToR ASN - "
                        f"{name}"
                    ),
            }
        )


print()
print(
    f"Create : {len(create_asns)}"
)

print(
    f"Reuse  : {len(reuse_asns)}"
)


if len(
    create_asns
) != 13:

    print(
        "INFO: expected first clean "
        "correction run normally "
        "requires 13 new ASNs."
    )


# ============================================================
# Correct routing intent in local evidence
# ============================================================

corrected = json.loads(
    json.dumps(intent)
)


corrected[
    "asn_strategy"
] = {
    "spine_a":
        65001,

    "spine_b":
        65002,

    "tor_mode":
        "unique-per-tor-within-brick",

    "tor_asns":
        tor_asns,

    "future_scale":
        (
            "ASN positions may be reused "
            "across Bricks only with an "
            "explicit AS-loop policy such "
            "as allowas-in, or migrated "
            "to four-octet private ASNs."
        ),
}


for routing_session in corrected[
    "sessions"
]:

    tor_name = (
        routing_session[
            "tor"
        ][
            "device"
        ]
    )

    tor_asn = tor_asns[
        tor_name
    ]


    routing_session[
        "tor"
    ][
        "local_asn"
    ] = tor_asn


    routing_session[
        "spine"
    ][
        "remote_asn"
    ] = tor_asn


# ============================================================
# Validate corrected sessions
# ============================================================

print()
print("[6] CORRECTED EBGP SESSION VALIDATION")


if len(
    corrected["sessions"]
) != 28:

    abort(
        "Corrected intent does not "
        "contain 28 sessions."
    )


sessions_per_tor = Counter(
    item["tor"]["device"]
    for item in corrected[
        "sessions"
    ]
)


for name in tor_names:

    if sessions_per_tor[
        name
    ] != 2:

        abort(
            f"{name} does not have "
            "exactly two eBGP sessions."
        )


for routing_session in corrected[
    "sessions"
]:

    tor_name = (
        routing_session[
            "tor"
        ][
            "device"
        ]
    )

    expected_asn = tor_asns[
        tor_name
    ]


    if (
        routing_session[
            "tor"
        ][
            "local_asn"
        ]
        != expected_asn
    ):

        abort(
            f"{tor_name}: incorrect "
            "local ASN."
        )


    if (
        routing_session[
            "spine"
        ][
            "remote_asn"
        ]
        != expected_asn
    ):

        abort(
            f"{tor_name}: incorrect "
            "spine remote ASN."
        )


print(
    "PASS: all 14 ToRs have "
    "unique local ASNs"
)

print(
    "PASS: every ToR retains "
    "two direct eBGP sessions"
)

print(
    "PASS: all spine remote-AS "
    "values match the target ToR"
)


# ============================================================
# ECMP policy
# ============================================================

print()
print("[7] ECMP POLICY")


print(
    "Spine-A ASN : AS65001"
)

print(
    "Spine-B ASN : AS65002"
)

print(
    "ToR ASNs    : "
    "AS65111-AS65124"
)

print(
    "ECMP paths  : 2"
)

print(
    "Multipath-relax remains required "
    "because the two spine ASNs differ."
)


corrected[
    "routing_policy"
][
    "multipath_relax_required"
] = True


# ============================================================
# Evidence
# ============================================================

JSON_OUT.parent.mkdir(
    parents=True,
    exist_ok=True,
)


plan_output = {
    "brick":
        "BRK-B01",

    "reason":
        (
            "Replace shared ToR ASN "
            "with unique per-ToR ASNs "
            "to preserve normal BGP "
            "AS_PATH loop protection."
        ),

    "spine_asns": {
        "dub-b01-spine-a":
            65001,

        "dub-b01-spine-b":
            65002,
    },

    "tor_asns":
        tor_asns,

    "netbox_create":
        create_asns,

    "netbox_reuse":
        reuse_asns,

    "summary": {
        "spines":
            2,

        "tors":
            14,

        "unique_tor_asns":
            14,

        "asn_objects_to_create":
            len(create_asns),

        "ebgp_sessions":
            28,
    },
}


with JSON_OUT.open(
    "w",
    encoding="utf-8",
) as handle:

    json.dump(
        plan_output,
        handle,
        indent=2,
    )


with CORRECTED_INTENT.open(
    "w",
    encoding="utf-8",
) as handle:

    json.dump(
        corrected,
        handle,
        indent=2,
    )


with TEXT_OUT.open(
    "w",
    encoding="utf-8",
) as handle:

    handle.write(
        "BRK-B01 ASN CORRECTION PLAN\n"
    )

    handle.write(
        "=" * 80
        + "\n"
    )

    handle.write(
        "Spine-A: AS65001\n"
    )

    handle.write(
        "Spine-B: AS65002\n\n"
    )

    for name in tor_names:

        handle.write(
            f"{name}: "
            f"AS{tor_asns[name]}\n"
        )


print()
print("[8] SUMMARY")

print("Spines             : 2")
print("ToRs               : 14")
print("Unique ToR ASNs    : 14")
print("eBGP sessions      : 28")
print(
    f"ASN objects create : "
    f"{len(create_asns)}"
)

print(
    f"ASN objects reuse  : "
    f"{len(reuse_asns)}"
)


print()
print("=" * 96)
print("BRK-B01 ASN CORRECTION PLAN: PASS")
print("No NetBox objects were created.")
print("No NetBox objects were modified.")
print("No NetBox objects were deleted.")
print(
    f"Corrected intent : "
    f"{CORRECTED_INTENT}"
)
print(
    f"JSON evidence    : "
    f"{JSON_OUT}"
)
print(
    f"Text evidence    : "
    f"{TEXT_OUT}"
)
print("=" * 96)
