import os
import sys
from pathlib import Path

import requests
import yaml
from dotenv import load_dotenv


BASE_DIR = Path(__file__).resolve().parent
PROJECT_DIR = BASE_DIR.parent
CONFIG_FILE = BASE_DIR / "config" / "network-hardware.yaml"

load_dotenv(PROJECT_DIR / ".env", override=True)

NETBOX_URL = os.getenv("NETBOX_URL", "").strip().rstrip("/")
NETBOX_TOKEN = os.getenv("NETBOX_TOKEN", "").strip()


def abort(message):
    print(f"\nERROR: {message}")
    sys.exit(1)


if not NETBOX_URL:
    abort("NETBOX_URL is missing.")

if not NETBOX_TOKEN:
    abort("NETBOX_TOKEN is missing.")

if not CONFIG_FILE.exists():
    abort(f"Configuration file missing: {CONFIG_FILE}")


with CONFIG_FILE.open("r", encoding="utf-8") as handle:
    config = yaml.safe_load(handle)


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
            print(response.text[:2000])
            abort(
                f"GET {path} returned HTTP "
                f"{response.status_code}"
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
        print("\nPAYLOAD:")
        print(payload)
        print("\nRESPONSE:")
        print(response.text[:3000])

        abort(
            f"POST {path} returned HTTP "
            f"{response.status_code}"
        )

    return response.json()


def nested_id(obj, field):
    value = obj.get(field)

    if isinstance(value, dict):
        return value.get("id")

    return value


def nested_name(obj, field):
    value = obj.get(field)

    if isinstance(value, dict):
        return (
            value.get("name")
            or value.get("model")
            or value.get("display")
        )

    return value


def slugify(value):
    return (
        value.lower()
        .replace(" ", "-")
        .replace("/", "-")
    )


print("=" * 78)
print("NETWORK HARDWARE DEVICE TYPE AUTOMATION")
print("=" * 78)

print("\nMODE: APPLY")
print("Allowed operations: GET / POST")
print("PATCH: DISABLED")
print("DELETE: DISABLED")


# -------------------------------------------------------------------
# Baseline protection
# -------------------------------------------------------------------

print("\n[1] PROTECTED BASELINE")

devices_before = get_all("/api/dcim/devices/")
racks_before = get_all("/api/dcim/racks/")
ips_before = get_all("/api/ipam/ip-addresses/")

if len(devices_before) != 7:
    abort(
        f"Protected device count changed: "
        f"{len(devices_before)}"
    )

if len(racks_before) != 200:
    abort(
        f"Protected rack count changed: "
        f"{len(racks_before)}"
    )

if len(ips_before) != 7:
    abort(
        f"Protected IP count changed: "
        f"{len(ips_before)}"
    )

print("PASS: Devices == 7")
print("PASS: Racks == 200")
print("PASS: IP addresses == 7")


# -------------------------------------------------------------------
# Manufacturer
# -------------------------------------------------------------------

print("\n[2] MANUFACTURER")

manufacturers = get_all(
    "/api/dcim/manufacturers/"
)

cisco_matches = [
    item
    for item in manufacturers
    if item.get("name") == "Cisco"
]

if len(cisco_matches) != 1:
    abort(
        f"Expected one Cisco manufacturer, "
        f"found {len(cisco_matches)}"
    )

cisco = cisco_matches[0]

print(
    f"REUSE Cisco "
    f"(ID={cisco['id']})"
)


# -------------------------------------------------------------------
# Device Types
# -------------------------------------------------------------------

print("\n[3] DEVICE TYPES")

device_types = get_all(
    "/api/dcim/device-types/"
)

device_types_by_model = {
    item["model"]: item
    for item in device_types
}


def ensure_device_type(definition):

    model = definition["model"]

    if model in device_types_by_model:

        existing = device_types_by_model[model]

        actual_manufacturer = nested_name(
            existing,
            "manufacturer",
        )

        if actual_manufacturer != definition["manufacturer"]:
            abort(
                f"{model}: unexpected manufacturer "
                f"{actual_manufacturer}"
            )

        print(
            f"REUSE  {model} "
            f"(ID={existing['id']})"
        )

        return existing, False

    payload = {
        "manufacturer": cisco["id"],
        "model": model,
        "slug": slugify(model),
        "u_height": definition["u_height"],
        "is_full_depth": definition["full_depth"],
        "airflow": definition["airflow"],
        "description": (
            "Network device type used by the simulated "
            "AWS-inspired private data centre fabric."
        ),
    }

    if definition.get("part_number"):
        payload["part_number"] = definition[
            "part_number"
        ]

    created = post(
        "/api/dcim/device-types/",
        payload,
    )

    device_types_by_model[model] = created

    print(
        f"CREATE {model} "
        f"(ID={created['id']})"
    )

    return created, True


tor_definition = config[
    "network_hardware"
]["tor"]

spine_definition = config[
    "network_hardware"
]["spine"]

tor_type, tor_created = ensure_device_type(
    tor_definition
)

spine_type, spine_created = ensure_device_type(
    spine_definition
)


# -------------------------------------------------------------------
# Load existing templates
# -------------------------------------------------------------------

print("\n[4] COMPONENT TEMPLATE DISCOVERY")

interface_templates = get_all(
    "/api/dcim/interface-templates/"
)

console_templates = get_all(
    "/api/dcim/console-port-templates/"
)

power_templates = get_all(
    "/api/dcim/power-port-templates/"
)

print(
    f"Existing interface templates : "
    f"{len(interface_templates)}"
)

print(
    f"Existing console templates   : "
    f"{len(console_templates)}"
)

print(
    f"Existing power templates     : "
    f"{len(power_templates)}"
)


# -------------------------------------------------------------------
# Generic template helpers
# -------------------------------------------------------------------

interface_created = 0
interface_reused = 0

console_created = 0
console_reused = 0

power_created = 0
power_reused = 0


def find_template(
    collection,
    device_type_id,
    name,
):
    return [
        item
        for item in collection
        if (
            nested_id(
                item,
                "device_type",
            ) == device_type_id
            and item.get("name") == name
        )
    ]


def ensure_interface(
    device_type,
    name,
    interface_type,
    mgmt_only=False,
    description="",
):
    global interface_created
    global interface_reused

    matches = find_template(
        interface_templates,
        device_type["id"],
        name,
    )

    if len(matches) > 1:
        abort(
            f"Duplicate interface template: "
            f"{device_type['model']} {name}"
        )

    if matches:

        existing = matches[0]

        if existing.get("type", {}).get(
            "value"
        ) != interface_type:

            abort(
                f"Interface template mismatch: "
                f"{device_type['model']} {name}"
            )

        if bool(
            existing.get("mgmt_only")
        ) != bool(mgmt_only):

            abort(
                f"Management flag mismatch: "
                f"{device_type['model']} {name}"
            )

        interface_reused += 1

        return existing

    payload = {
        "device_type": device_type["id"],
        "name": name,
        "type": interface_type,
        "mgmt_only": mgmt_only,
        "description": description,
    }

    created = post(
        "/api/dcim/interface-templates/",
        payload,
    )

    interface_templates.append(created)
    interface_created += 1

    return created


def ensure_console(
    device_type,
    definition,
):
    global console_created
    global console_reused

    matches = find_template(
        console_templates,
        device_type["id"],
        definition["name"],
    )

    if len(matches) > 1:
        abort(
            f"Duplicate console template on "
            f"{device_type['model']}"
        )

    if matches:
        console_reused += 1
        return matches[0]

    payload = {
        "device_type": device_type["id"],
        "name": definition["name"],
        "type": definition["type"],
        "speed": definition["speed"],
    }

    created = post(
        "/api/dcim/console-port-templates/",
        payload,
    )

    console_templates.append(created)
    console_created += 1

    return created


def ensure_power(
    device_type,
    definition,
):
    global power_created
    global power_reused

    matches = find_template(
        power_templates,
        device_type["id"],
        definition["name"],
    )

    if len(matches) > 1:
        abort(
            f"Duplicate power template: "
            f"{device_type['model']} "
            f"{definition['name']}"
        )

    if matches:
        power_reused += 1
        return matches[0]

    payload = {
        "device_type": device_type["id"],
        "name": definition["name"],
        "type": definition["type"],
    }

    created = post(
        "/api/dcim/power-port-templates/",
        payload,
    )

    power_templates.append(created)
    power_created += 1

    return created


# -------------------------------------------------------------------
# ToR templates
# -------------------------------------------------------------------

print("\n[5] BUILD ToR TEMPLATE")

ensure_interface(
    tor_type,
    tor_definition["management"]["name"],
    tor_definition["management"]["type"],
    mgmt_only=True,
    description="Out-of-band switch management.",
)

downlinks = tor_definition["downlinks"]

for port in range(
    downlinks["start"],
    downlinks["end"] + 1,
):
    ensure_interface(
        tor_type,
        f"{downlinks['prefix']}{port}",
        downlinks["type"],
        description=(
            "Compute/storage rack-facing "
            "server interface."
        ),
    )

uplinks = tor_definition["uplinks"]

for port in range(
    uplinks["start"],
    uplinks["end"] + 1,
):
    ensure_interface(
        tor_type,
        f"{uplinks['prefix']}{port}",
        uplinks["type"],
        description=(
            "Fabric uplink interface."
        ),
    )

ensure_console(
    tor_type,
    tor_definition["console"],
)

for power in tor_definition["power"]:
    ensure_power(
        tor_type,
        power,
    )

print(
    "PASS: Nexus 93180YC-FX3 "
    "component template established"
)


# -------------------------------------------------------------------
# Spine templates
# -------------------------------------------------------------------

print("\n[6] BUILD SPINE TEMPLATE")

ensure_interface(
    spine_type,
    spine_definition["management"]["name"],
    spine_definition["management"]["type"],
    mgmt_only=True,
    description="Out-of-band spine management.",
)

fabric_ports = spine_definition[
    "fabric_ports"
]

for port in range(
    fabric_ports["start"],
    fabric_ports["end"] + 1,
):
    ensure_interface(
        spine_type,
        f"{fabric_ports['prefix']}{port}",
        fabric_ports["type"],
        description=(
            "High-capacity fabric interface."
        ),
    )

service_ports = spine_definition[
    "service_ports"
]

for port in range(
    service_ports["start"],
    service_ports["end"] + 1,
):
    ensure_interface(
        spine_type,
        f"{service_ports['prefix']}{port}",
        service_ports["type"],
        description=(
            "Spine service or management "
            "network interface."
        ),
    )

ensure_console(
    spine_type,
    spine_definition["console"],
)

for power in spine_definition["power"]:
    ensure_power(
        spine_type,
        power,
    )

print(
    "PASS: Nexus 9364C "
    "component template established"
)


# -------------------------------------------------------------------
# Final validation
# -------------------------------------------------------------------

print("\n[7] FINAL VALIDATION")

final_device_types = get_all(
    "/api/dcim/device-types/"
)

final_interfaces = get_all(
    "/api/dcim/interface-templates/"
)

final_consoles = get_all(
    "/api/dcim/console-port-templates/"
)

final_power = get_all(
    "/api/dcim/power-port-templates/"
)

final_devices = get_all(
    "/api/dcim/devices/"
)

final_racks = get_all(
    "/api/dcim/racks/"
)

final_ips = get_all(
    "/api/ipam/ip-addresses/"
)


def count_for_device_type(
    collection,
    device_type_id,
):
    return len([
        item
        for item in collection
        if nested_id(
            item,
            "device_type",
        ) == device_type_id
    ])


tor_interface_count = count_for_device_type(
    final_interfaces,
    tor_type["id"],
)

spine_interface_count = count_for_device_type(
    final_interfaces,
    spine_type["id"],
)

tor_console_count = count_for_device_type(
    final_consoles,
    tor_type["id"],
)

spine_console_count = count_for_device_type(
    final_consoles,
    spine_type["id"],
)

tor_power_count = count_for_device_type(
    final_power,
    tor_type["id"],
)

spine_power_count = count_for_device_type(
    final_power,
    spine_type["id"],
)


checks = [
    (
        tor_interface_count >= 55,
        f"ToR interface templates >= 55 "
        f"(actual {tor_interface_count})"
    ),
    (
        spine_interface_count >= 67,
        f"Spine interface templates >= 67 "
        f"(actual {spine_interface_count})"
    ),
    (
        tor_console_count >= 1,
        f"ToR console template >= 1 "
        f"(actual {tor_console_count})"
    ),
    (
        spine_console_count >= 1,
        f"Spine console template >= 1 "
        f"(actual {spine_console_count})"
    ),
    (
        tor_power_count >= 2,
        f"ToR power templates >= 2 "
        f"(actual {tor_power_count})"
    ),
    (
        spine_power_count >= 2,
        f"Spine power templates >= 2 "
        f"(actual {spine_power_count})"
    ),
    (
        len(final_devices) == 7,
        f"Existing devices preserved == 7 "
        f"(actual {len(final_devices)})"
    ),
    (
        len(final_racks) == 200,
        f"Racks preserved == 200 "
        f"(actual {len(final_racks)})"
    ),
    (
        len(final_ips) == 7,
        f"Existing IPs preserved == 7 "
        f"(actual {len(final_ips)})"
    ),
]

failures = []

for passed, description in checks:

    if passed:
        print(f"PASS: {description}")
    else:
        print(f"FAIL: {description}")
        failures.append(description)


print("\nDeployment summary:")

print(
    f"Device Types created     : "
    f"{int(tor_created) + int(spine_created)}"
)

print(
    f"Interface templates new  : "
    f"{interface_created}"
)

print(
    f"Interface templates reuse: "
    f"{interface_reused}"
)

print(
    f"Console templates new    : "
    f"{console_created}"
)

print(
    f"Console templates reuse  : "
    f"{console_reused}"
)

print(
    f"Power templates new      : "
    f"{power_created}"
)

print(
    f"Power templates reuse    : "
    f"{power_reused}"
)


if failures:

    print("\n" + "=" * 78)
    print("NETWORK HARDWARE TEMPLATE: FAIL")

    for failure in failures:
        print(f"- {failure}")

    print("=" * 78)
    sys.exit(1)


print("\n" + "=" * 78)
print("NETWORK HARDWARE TEMPLATE: PASS")
print("No devices were created.")
print("No racks were modified.")
print("No IP addresses were modified.")
print("No PATCH operations were performed.")
print("No DELETE operations were performed.")
print("=" * 78)
