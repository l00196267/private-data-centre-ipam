import os
import re
import sys
from pathlib import Path

import requests
from dotenv import load_dotenv


BASE_DIR = Path(__file__).resolve().parent
PROJECT_DIR = BASE_DIR.parent

load_dotenv(PROJECT_DIR / ".env", override=True)

NETBOX_URL = os.getenv("NETBOX_URL", "").strip().rstrip("/")
NETBOX_TOKEN = os.getenv("NETBOX_TOKEN", "").strip()

if not NETBOX_URL or not NETBOX_TOKEN:
    print("ERROR: NETBOX_URL or NETBOX_TOKEN missing.")
    sys.exit(1)


session = requests.Session()
session.headers.update({
    "Authorization": f"Bearer {NETBOX_TOKEN}",
    "Accept": "application/json",
    "Content-Type": "application/json",
})


def slugify(value):
    value = value.lower().strip()
    value = re.sub(r"[^a-z0-9]+", "-", value)
    return value.strip("-")


def get_all(path):
    url = f"{NETBOX_URL}{path}"
    results = []

    while url:
        response = session.get(url, timeout=30)

        if response.status_code != 200:
            print(response.text[:1500])
            sys.exit(
                f"GET failed: HTTP {response.status_code}"
            )

        data = response.json()
        results.extend(data.get("results", []))
        url = data.get("next")

    return results


def create_role(role):
    payload = {
        "name": role["name"],
        "slug": slugify(role["name"]),
        "color": role["color"],
        "description": role["description"],
    }

    response = session.post(
        f"{NETBOX_URL}/api/dcim/device-roles/",
        json=payload,
        timeout=30,
    )

    if response.status_code != 201:
        print("\nFAILED PAYLOAD:")
        print(payload)
        print("\nNETBOX RESPONSE:")
        print(response.text[:3000])
        sys.exit(
            f"POST failed with HTTP "
            f"{response.status_code}"
        )

    return response.json()


NETWORK_ROLES = [
    {
        "name": "Edge Router",
        "color": "f44336",
        "description": (
            "Border routing device providing resilient external "
            "and hybrid connectivity for the simulated private cloud."
        ),
    },
    {
        "name": "Spine Switch",
        "color": "e91e63",
        "description": (
            "High-capacity network fabric device providing "
            "redundant aggregation between rack-level ToR switches."
        ),
    },
    {
        "name": "ToR Switch",
        "color": "ff9800",
        "description": (
            "Top-of-rack switch providing redundant network "
            "connectivity for compute and storage rack devices."
        ),
    },
    {
        "name": "Management Switch",
        "color": "03a9f4",
        "description": (
            "Dedicated switch for out-of-band and infrastructure "
            "management connectivity."
        ),
    },
    {
        "name": "Firewall",
        "color": "9c27b0",
        "description": (
            "Network security appliance providing policy enforcement "
            "between external, service and private network domains."
        ),
    },
    {
        "name": "Load Balancer",
        "color": "00bcd4",
        "description": (
            "Application traffic distribution role representing "
            "an ALB-inspired service layer in the simulated private cloud."
        ),
    },
    {
        "name": "Console Server",
        "color": "795548",
        "description": (
            "Out-of-band console access device for infrastructure "
            "recovery and administrative access."
        ),
    },
]


print("=" * 78)
print("NETWORK FABRIC DEVICE ROLE AUTOMATION")
print("=" * 78)

print("\nMODE: APPLY")
print("Operations: GET / POST")
print("DELETE: DISABLED")


print("\n[1] DISCOVER CURRENT DEVICE ROLES")

existing_roles = get_all(
    "/api/dcim/device-roles/"
)

roles_by_name = {
    role["name"]: role
    for role in existing_roles
}

print(
    f"Existing Device Roles: "
    f"{len(existing_roles)}"
)

for role in existing_roles:
    print(
        f"  EXISTING {role['name']} "
        f"(ID={role['id']})"
    )


print("\n[2] CREATE / REUSE NETWORK ROLES")

created = 0
reused = 0

for role_definition in NETWORK_ROLES:

    name = role_definition["name"]

    if name in roles_by_name:

        print(
            f"REUSE  {name} "
            f"(ID={roles_by_name[name]['id']})"
        )

        reused += 1
        continue

    role = create_role(
        role_definition
    )

    roles_by_name[name] = role

    print(
        f"CREATE {name} "
        f"(ID={role['id']})"
    )

    created += 1


print("\n[3] FINAL VALIDATION")

final_roles = get_all(
    "/api/dcim/device-roles/"
)

final_names = {
    role["name"]
    for role in final_roles
}

required_existing = {
    "Core Switch",
    "Hypervisor",
    "Storage",
}

required_new = {
    role["name"]
    for role in NETWORK_ROLES
}

required_all = (
    required_existing
    | required_new
)

missing = (
    required_all
    - final_names
)

checks = [
    (
        len(final_roles) == 10,
        f"Device Roles == 10 "
        f"(actual {len(final_roles)})"
    ),
    (
        not missing,
        "All required roles exist"
    ),
]

failures = []

for passed, description in checks:

    if passed:
        print(f"PASS: {description}")
    else:
        print(f"FAIL: {description}")
        failures.append(description)


print("\nRole inventory:")

for role in sorted(
    final_roles,
    key=lambda item: item["name"],
):
    print(
        f"  {role['name']}"
    )


print("\nSummary:")
print(f"Created : {created}")
print(f"Reused  : {reused}")
print(
    f"Total   : {len(final_roles)}"
)


if failures:

    print("\n" + "=" * 78)
    print("DEVICE ROLE DEPLOYMENT: FAIL")

    for failure in failures:
        print(f"- {failure}")

    print("=" * 78)
    sys.exit(1)


print("\n" + "=" * 78)
print("DEVICE ROLE DEPLOYMENT: PASS")
print("Required network fabric roles are available.")
print("Existing roles were preserved.")
print("No DELETE operations were performed.")
print("=" * 78)
