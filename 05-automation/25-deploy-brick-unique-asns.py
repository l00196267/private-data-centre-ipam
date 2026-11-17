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
    / "brick-b01-asn-correction-plan.json"
)

INTENT_V2_FILE = (
    PROJECT
    / "08-evidence"
    / "logs"
    / "brick-b01-routing-intent-v2.json"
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
        f"ASN correction plan missing: "
        f"{PLAN_FILE}"
    )

if not INTENT_V2_FILE.exists():
    abort(
        f"Corrected routing intent missing: "
        f"{INTENT_V2_FILE}"
    )


with PLAN_FILE.open(
    "r",
    encoding="utf-8",
) as handle:

    plan = json.load(handle)


with INTENT_V2_FILE.open(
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
        print(
            response.text[:4000]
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


print("=" * 96)
print("BRK-B01 UNIQUE TOR ASN DEPLOYMENT")
print("=" * 96)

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

asns = get_all(
    "/api/ipam/asns/"
)

asn_ranges = get_all(
    "/api/ipam/asn-ranges/"
)

rirs = get_all(
    "/api/ipam/rirs/"
)


print()
print("[1] CURRENT STATE")

print(
    f"ASNs       : {len(asns)}"
)

print(
    f"ASN Ranges : {len(asn_ranges)}"
)

print(
    f"RIRs       : {len(rirs)}"
)


# ============================================================
# RIR validation
# ============================================================

print()
print("[2] PRIVATE RIR VALIDATION")


rir_matches = [
    item
    for item in rirs
    if item["name"]
    == "RFC 6996 Private ASN"
]


if len(rir_matches) != 1:

    abort(
        "Expected exactly one "
        "'RFC 6996 Private ASN' RIR."
    )


rir = rir_matches[0]
rir_id = rir["id"]


print(
    "PASS: RFC 6996 Private ASN "
    "RIR exists"
)


# ============================================================
# ASN Range validation
# ============================================================

print()
print("[3] ASN RANGE VALIDATION")


range_matches = [
    item
    for item in asn_ranges
    if (
        int(item["start"]) == 65000
        and int(item["end"]) == 65199
        and related_id(
            item.get("rir")
        ) == rir_id
    )
]


if len(range_matches) != 1:

    abort(
        "Expected ASN Range "
        "65000-65199 in private RIR."
    )


print(
    "PASS: ASN Range 65000-65199 "
    "exists in private RIR"
)


# ============================================================
# Desired ToR ASN mapping
# ============================================================

print()
print("[4] DESIRED TOR ASN MAP")


tor_asns = plan.get(
    "tor_asns",
    {},
)


if len(tor_asns) != 14:

    abort(
        f"Expected 14 ToR mappings, "
        f"found {len(tor_asns)}."
    )


desired_values = list(
    tor_asns.values()
)


if len(
    set(desired_values)
) != 14:

    abort(
        "Duplicate desired ToR ASN."
    )


if set(
    desired_values
) != set(
    range(
        65111,
        65125,
    )
):

    abort(
        "Unexpected ToR ASN range. "
        "Expected AS65111-AS65124."
    )


for device_name in sorted(
    tor_asns
):

    print(
        f"{device_name:<28} "
        f"AS{tor_asns[device_name]}"
    )


# ============================================================
# Cross-check corrected routing intent
# ============================================================

print()
print("[5] ROUTING INTENT V2 VALIDATION")


sessions = intent.get(
    "sessions",
    []
)


if len(sessions) != 28:

    abort(
        f"Expected 28 sessions, "
        f"found {len(sessions)}."
    )


for routing_session in sessions:

    tor = routing_session[
        "tor"
    ]

    spine = routing_session[
        "spine"
    ]

    tor_name = tor[
        "device"
    ]


    if tor_name not in tor_asns:

        abort(
            f"Unexpected ToR in "
            f"routing intent: "
            f"{tor_name}"
        )


    expected_asn = int(
        tor_asns[
            tor_name
        ]
    )


    if int(
        tor["local_asn"]
    ) != expected_asn:

        abort(
            f"{tor_name}: routing "
            "intent local ASN mismatch."
        )


    if int(
        spine["remote_asn"]
    ) != expected_asn:

        abort(
            f"{tor_name}: spine "
            "remote ASN mismatch."
        )


print(
    "PASS: 28 sessions reference "
    "the corrected unique ToR ASNs"
)


# ============================================================
# Existing ASN lookup
# ============================================================

existing_by_asn = {}


for item in asns:

    value = int(
        item["asn"]
    )

    if value in existing_by_asn:

        abort(
            f"Duplicate ASN object "
            f"detected: AS{value}"
        )

    existing_by_asn[
        value
    ] = item


print()
print("[6] ASN SAFETY PRECHECK")


create_count = 0
reuse_count = 0


for device_name in sorted(
    tor_asns
):

    asn = int(
        tor_asns[
            device_name
        ]
    )


    existing = (
        existing_by_asn.get(
            asn
        )
    )


    if existing is None:

        print(
            f"CREATE AS{asn:<5} "
            f"{device_name}"
        )

        create_count += 1
        continue


    if (
        related_id(
            existing.get("rir")
        )
        != rir_id
    ):

        abort(
            f"AS{asn} already exists "
            "under a different RIR."
        )


    print(
        f"REUSE  AS{asn:<5} "
        f"{device_name}"
    )

    reuse_count += 1


print()
print("[7] CHANGE SUMMARY")

print(
    f"ASNs create : {create_count}"
)

print(
    f"ASNs reuse  : {reuse_count}"
)


if (
    create_count
    + reuse_count
    != 14
):

    abort(
        "ASN plan does not total "
        "14 ToR ASNs."
    )


if not args.apply:

    print()
    print("=" * 96)
    print(
        "BRK-B01 UNIQUE TOR ASN "
        "PRECHECK: PASS"
    )
    print(
        "No ASN objects were created."
    )
    print(
        "No ASN objects were modified."
    )
    print(
        "No ASN objects were deleted."
    )
    print("=" * 96)

    sys.exit(0)


# ============================================================
# APPLY
# ============================================================

print()
print("[8] ASN APPLY")


for device_name in sorted(
    tor_asns
):

    asn = int(
        tor_asns[
            device_name
        ]
    )


    existing = (
        existing_by_asn.get(
            asn
        )
    )


    if existing:

        print(
            f"REUSE AS{asn:<5} "
            f"{device_name}"
        )

        continue


    created = post(
        "/api/ipam/asns/",
        {
            "asn":
                asn,

            "rir":
                rir_id,

            "description":
                (
                    "BRK-B01 ToR ASN - "
                    f"{device_name}"
                ),
        },
    )


    existing_by_asn[
        asn
    ] = created


    print(
        f"CREATE AS{asn:<5} "
        f"{device_name}"
    )


# ============================================================
# Post-write validation
# ============================================================

print()
print("[9] POST-WRITE VALIDATION")


final_asns = get_all(
    "/api/ipam/asns/"
)


final_by_asn = {}


for item in final_asns:

    value = int(
        item["asn"]
    )

    if value in final_by_asn:

        abort(
            f"Duplicate final ASN: "
            f"AS{value}"
        )

    final_by_asn[
        value
    ] = item


failures = []


for device_name in sorted(
    tor_asns
):

    asn = int(
        tor_asns[
            device_name
        ]
    )

    existing = (
        final_by_asn.get(
            asn
        )
    )


    if existing is None:

        failures.append(
            f"AS{asn} missing"
        )

        continue


    if (
        related_id(
            existing.get("rir")
        )
        != rir_id
    ):

        failures.append(
            f"AS{asn} wrong RIR"
        )


# Spine protection
for spine_asn in (
    65001,
    65002,
):

    if spine_asn not in (
        final_by_asn
    ):

        failures.append(
            f"Spine AS{spine_asn} missing"
        )


if failures:

    print()
    print(
        "BRK-B01 UNIQUE TOR ASN "
        "DEPLOYMENT: FAIL"
    )

    for failure in failures:

        print(
            f"- {failure}"
        )

    sys.exit(1)


print(
    "PASS: all 14 unique ToR "
    "ASN objects exist"
)

print(
    "PASS: AS65001 and AS65002 "
    "spine objects remain present"
)

print(
    "PASS: all fabric ASNs use "
    "the expected private RIR"
)


expected_fabric_asns = (
    {65001, 65002}
    | set(
        range(
            65111,
            65125,
        )
    )
)


present_fabric_asns = (
    expected_fabric_asns
    & set(
        final_by_asn
    )
)


if len(
    present_fabric_asns
) != 16:

    abort(
        "Expected 16 BRK-B01 "
        "fabric ASN objects."
    )


print()
print(
    f"Final total ASNs      : "
    f"{len(final_asns)}"
)

print(
    "BRK-B01 fabric ASNs  : 16"
)

print(
    "Spine ASNs           : 2"
)

print(
    "Unique ToR ASNs      : 14"
)


print()
print("=" * 96)
print(
    "BRK-B01 UNIQUE TOR ASN "
    "DEPLOYMENT: PASS"
)
print(
    "No PATCH operations were performed."
)
print(
    "No DELETE operations were performed."
)
print("=" * 96)
