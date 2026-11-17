import json
import os
import sys
from pathlib import Path

import requests
from dotenv import load_dotenv


BASE = Path(__file__).resolve().parent
PROJECT = BASE.parent

JSON_OUT = (
    PROJECT
    / "08-evidence"
    / "logs"
    / "config-rendering-api-discovery.json"
)

TEXT_OUT = (
    PROJECT
    / "08-evidence"
    / "logs"
    / "config-rendering-api-discovery.txt"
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


session = requests.Session()

session.headers.update({
    "Authorization":
        f"Bearer {NETBOX_TOKEN}",
    "Accept":
        "application/json",
})


def get_json(path):

    response = session.get(
        f"{NETBOX_URL}{path}",
        timeout=30,
    )

    if response.status_code != 200:

        print(response.text[:3000])

        abort(
            f"GET {path} returned "
            f"HTTP {response.status_code}"
        )

    return response.json()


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


def options(path):

    response = session.options(
        f"{NETBOX_URL}{path}",
        timeout=30,
    )

    try:
        body = response.json()
    except Exception:
        body = {
            "raw":
                response.text[:3000]
        }

    return {
        "status_code":
            response.status_code,

        "allow":
            response.headers.get(
                "Allow"
            ),

        "body":
            body,
    }


def post_fields(metadata):

    body = metadata.get(
        "body",
        {}
    )

    actions = body.get(
        "actions",
        {}
    )

    post = actions.get(
        "POST",
        {}
    )

    if not isinstance(
        post,
        dict,
    ):
        return {}

    return post


def required_fields(fields):

    return sorted([
        name
        for name, info in fields.items()
        if (
            isinstance(info, dict)
            and info.get("required")
        )
    ])


def writable_fields(fields):

    return sorted([
        name
        for name, info in fields.items()
        if (
            isinstance(info, dict)
            and not info.get(
                "read_only",
                False,
            )
        )
    ])


print("=" * 100)
print("NETBOX CONFIGURATION RENDERING API DISCOVERY")
print("=" * 100)

print()
print("MODE: READ-ONLY")
print("HTTP: GET / OPTIONS")
print("POST: DISABLED")
print("PATCH: DISABLED")
print("DELETE: DISABLED")


resources = {
    "platforms": {
        "path":
            "/api/dcim/platforms/",
    },

    "config_context_profiles": {
        "path":
            "/api/extras/config-context-profiles/",
    },

    "config_contexts": {
        "path":
            "/api/extras/config-contexts/",
    },

    "config_templates": {
        "path":
            "/api/extras/config-templates/",
    },
}


print()
print("[1] CURRENT OBJECT COUNTS")


discovery = {}


for name, spec in resources.items():

    path = spec["path"]

    objects = get_all(
        path
    )

    metadata = options(
        path
    )

    if metadata[
        "status_code"
    ] != 200:

        abort(
            f"OPTIONS {path} returned "
            f"HTTP "
            f"{metadata['status_code']}"
        )


    fields = post_fields(
        metadata
    )


    discovery[name] = {
        "path":
            path,

        "count":
            len(objects),

        "required_fields":
            required_fields(
                fields
            ),

        "writable_fields":
            writable_fields(
                fields
            ),

        "options":
            metadata,
    }


    print(
        f"{name:<26} "
        f"{len(objects):>4}"
    )


print()
print("[2] REQUIRED POST FIELDS")


for name, item in (
    discovery.items()
):

    required = item[
        "required_fields"
    ]

    print()
    print(
        f"{name}:"
    )

    if required:

        for field in required:
            print(
                f"  REQUIRED {field}"
            )

    else:

        print(
            "  No fields reported "
            "as required by OPTIONS."
        )


print()
print("[3] RELEVANT WRITABLE FIELDS")


interesting = {
    "platforms": {
        "name",
        "slug",
        "manufacturer",
        "napalm_driver",
        "napalm_args",
        "config_template",
        "description",
    },

    "config_context_profiles": {
        "name",
        "description",
        "schema",
        "data_source",
        "data_file",
        "data_path",
        "auto_sync_enabled",
    },

    "config_contexts": {
        "name",
        "weight",
        "profile",
        "data",
        "is_active",
        "regions",
        "site_groups",
        "sites",
        "locations",
        "device_types",
        "roles",
        "platforms",
        "cluster_types",
        "cluster_groups",
        "clusters",
        "tenant_groups",
        "tenants",
        "tags",
        "description",
    },

    "config_templates": {
        "name",
        "description",
        "template_code",
        "mime_type",
        "file_name",
        "file_extension",
        "as_attachment",
        "environment_params",
    },
}


for name, item in (
    discovery.items()
):

    writable = set(
        item[
            "writable_fields"
        ]
    )

    wanted = interesting[
        name
    ]

    available = sorted(
        writable & wanted
    )

    print()
    print(
        f"{name}:"
    )

    for field in available:

        print(
            f"  {field}"
        )


# ============================================================
# BRK-B01 target device validation
# ============================================================

print()
print("[4] BRK-B01 DEVICE PLATFORM STATE")


devices = get_all(
    "/api/dcim/devices/"
)


target_names = {
    "dub-b01-spine-a",
    "dub-b01-spine-b",
}


target_names.update({
    item["name"]
    for item in devices
    if (
        item.get("name", "")
        .startswith(
            "dub-b01-r"
        )
        and "-tor-" in item.get(
            "name",
            ""
        )
    )
})


if len(target_names) != 16:

    abort(
        f"Expected 16 BRK-B01 "
        f"network devices, found "
        f"{len(target_names)}."
    )


devices_by_name = {
    item["name"]:
        item
    for item in devices
}


platform_assignments = {}


for name in sorted(
    target_names
):

    device = devices_by_name[
        name
    ]

    platform = device.get(
        "platform"
    )

    if isinstance(
        platform,
        dict,
    ):

        platform_name = (
            platform.get("name")
            or platform.get("display")
        )

    else:

        platform_name = None


    platform_assignments[
        name
    ] = platform_name


    print(
        f"{name:<28} "
        f"{platform_name or 'NONE'}"
    )


# ============================================================
# Inspect config context as returned by NetBox 4.7
# ============================================================

print()
print("[5] DEVICE CONFIG CONTEXT CAPABILITY")


spine = devices_by_name[
    "dub-b01-spine-a"
]


spine_detail = get_json(
    f"/api/dcim/devices/"
    f"{spine['id']}/"
)


has_config_context = (
    "config_context"
    in spine_detail
)


print(
    "Device API includes "
    f"config_context : "
    f"{has_config_context}"
)


if has_config_context:

    current_context = (
        spine_detail.get(
            "config_context"
        )
    )

else:

    current_context = None


# ============================================================
# Render-config endpoint discovery
# ============================================================

print()
print("[6] RENDER-CONFIG ENDPOINT")


render_path = (
    f"/api/dcim/devices/"
    f"{spine['id']}/render-config/"
)


render_options = options(
    render_path
)


print(
    f"Endpoint : {render_path}"
)

print(
    "OPTIONS  : "
    f"HTTP "
    f"{render_options['status_code']}"
)

print(
    "Allow    : "
    f"{render_options.get('allow')}"
)


if render_options[
    "status_code"
] not in (
    200,
    204,
):

    abort(
        "render-config endpoint "
        "is not available to "
        "the current API token."
    )


# ============================================================
# Validate intended architecture
# ============================================================

print()
print("[7] CONFIGURATION ARCHITECTURE")


print(
    "Platform       : Cisco NX-OS"
)

print(
    "Scope          : BRK-B01 "
    "network devices"
)

print(
    "Context source : NetBox "
    "routing/IPAM state"
)

print(
    "Template       : Jinja2"
)

print(
    "Output         : NX-OS "
    "candidate configuration"
)

print(
    "Deployment     : NOT in this phase"
)

print(
    "Device writes  : NONE"
)


# ============================================================
# Evidence
# ============================================================

payload = {
    "mode":
        "read-only",

    "resources":
        discovery,

    "brk_b01_devices":
        sorted(
            target_names
        ),

    "platform_assignments":
        platform_assignments,

    "device_api_has_config_context":
        has_config_context,

    "sample_current_config_context":
        current_context,

    "render_config": {
        "path":
            render_path,

        "status_code":
            render_options[
                "status_code"
            ],

        "allow":
            render_options.get(
                "allow"
            ),
    },

    "planned_architecture": {
        "platform":
            "Cisco NX-OS",

        "config_context_profile":
            "DUB Fabric Routing",

        "config_context":
            "BRK-B01 Routing Intent",

        "config_template":
            "Cisco NX-OS BRK Fabric",

        "deployment":
            False,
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
        payload,
        handle,
        indent=2,
    )


lines = [
    "NETBOX CONFIGURATION RENDERING API DISCOVERY",
    "=" * 90,
    "",
]


for name, item in (
    discovery.items()
):

    lines.append(
        f"{name}: "
        f"count={item['count']}"
    )

    lines.append(
        "  required="
        + ", ".join(
            item[
                "required_fields"
            ]
        )
    )


lines.extend([
    "",
    "BRK-B01 devices: 16",
    (
        "Device API config_context: "
        f"{has_config_context}"
    ),
    (
        "render-config OPTIONS: "
        f"{render_options['status_code']}"
    ),
])


with TEXT_OUT.open(
    "w",
    encoding="utf-8",
) as handle:

    handle.write(
        "\n".join(lines)
    )


print()
print("=" * 100)
print(
    "CONFIGURATION RENDERING "
    "API DISCOVERY: PASS"
)
print(
    "No NetBox objects were created."
)
print(
    "No NetBox objects were modified."
)
print(
    "No configurations were pushed "
    "to network devices."
)
print(
    f"JSON evidence : {JSON_OUT}"
)
print(
    f"Text evidence : {TEXT_OUT}"
)
print("=" * 100)
