import json
import os
import sys
from pathlib import Path

import requests
import yaml
from dotenv import load_dotenv


BASE_DIR = Path(__file__).resolve().parent
PROJECT_DIR = BASE_DIR.parent

CONFIG_FILE = (
    BASE_DIR
    / "config"
    / "data-centre-metadata.yaml"
)

SCHEMA_FILE = (
    PROJECT_DIR
    / "08-evidence"
    / "logs"
    / "netbox-data-model-schema.json"
)

OUTPUT_FILE = (
    PROJECT_DIR
    / "08-evidence"
    / "logs"
    / "data-centre-metadata-plan.json"
)


load_dotenv(
    PROJECT_DIR / ".env",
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

if not CONFIG_FILE.exists():
    abort("Metadata configuration missing.")

if not SCHEMA_FILE.exists():
    abort("NetBox schema discovery file missing.")


with CONFIG_FILE.open(
    "r",
    encoding="utf-8",
) as handle:
    config = yaml.safe_load(handle)


with SCHEMA_FILE.open(
    "r",
    encoding="utf-8",
) as handle:
    schema = json.load(handle)


session = requests.Session()

session.headers.update({
    "Authorization": f"Bearer {NETBOX_TOKEN}",
    "Accept": "application/json",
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


print("=" * 84)
print("DATA CENTRE METADATA ARCHITECTURE PLANNER")
print("=" * 84)

print()
print("MODE: READ-ONLY / DRY-RUN")
print("HTTP operations: GET only")
print("POST: DISABLED")
print("PATCH: DISABLED")
print("DELETE: DISABLED")


# ------------------------------------------------------------
# Current metadata state
# ------------------------------------------------------------

print()
print("[1] CURRENT NETBOX METADATA")


custom_fields = get_all(
    "/api/extras/custom-fields/"
)

choice_sets = get_all(
    "/api/extras/custom-field-choice-sets/"
)

tags = get_all(
    "/api/extras/tags/"
)

object_types = get_all(
    "/api/core/object-types/"
)


print(
    f"Custom Fields : {len(custom_fields)}"
)

print(
    f"Choice Sets   : {len(choice_sets)}"
)

print(
    f"Tags          : {len(tags)}"
)

print(
    f"Object Types  : {len(object_types)}"
)


# ------------------------------------------------------------
# Object type mapping
# ------------------------------------------------------------

print()
print("[2] OBJECT TYPE VALIDATION")


object_type_map = {}

for obj in object_types:

    app_label = obj.get(
        "app_label"
    )

    model = obj.get(
        "model"
    )

    if app_label and model:

        object_type_map[
            f"{app_label}.{model}"
        ] = obj


required_object_types = set()


for field in config[
    "custom_fields"
]:

    required_object_types.update(
        field[
            "object_types"
        ]
    )


missing_object_types = []


for object_type in sorted(
    required_object_types
):

    if object_type in object_type_map:

        print(
            f"PASS: {object_type}"
        )

    else:

        print(
            f"FAIL: {object_type}"
        )

        missing_object_types.append(
            object_type
        )


# ------------------------------------------------------------
# Choice set plan
# ------------------------------------------------------------

print()
print("[3] CHOICE SET PLAN")


existing_choice_names = {
    item["name"]
    for item in choice_sets
}


choice_create = []
choice_reuse = []


for key, definition in config[
    "choice_sets"
].items():

    name = definition["name"]

    if name in existing_choice_names:

        choice_reuse.append(
            name
        )

        print(
            f"REUSE  {name}"
        )

    else:

        choice_create.append(
            name
        )

        print(
            f"CREATE {name} "
            f"({len(definition['values'])} choices)"
        )


# ------------------------------------------------------------
# Custom field plan
# ------------------------------------------------------------

print()
print("[4] CUSTOM FIELD PLAN")


existing_field_names = {
    item["name"]
    for item in custom_fields
}


field_create = []
field_reuse = []


for field in config[
    "custom_fields"
]:

    name = field["name"]

    if name in existing_field_names:

        field_reuse.append(
            name
        )

        print(
            f"REUSE  {name}"
        )

    else:

        field_create.append(
            name
        )

        print(
            f"CREATE {name:<28} "
            f"{field['type']:<10} "
            f"{field['group_name']}"
        )


# ------------------------------------------------------------
# Tag plan
# ------------------------------------------------------------

print()
print("[5] TAG PLAN")


existing_tag_slugs = {
    item["slug"]
    for item in tags
}


tag_create = []
tag_reuse = []


for tag in config["tags"]:

    if tag["slug"] in existing_tag_slugs:

        tag_reuse.append(
            tag["slug"]
        )

        print(
            f"REUSE  {tag['name']}"
        )

    else:

        tag_create.append(
            tag["slug"]
        )

        print(
            f"CREATE {tag['name']}"
        )


# ------------------------------------------------------------
# Native-field protection
# ------------------------------------------------------------

print()
print("[6] NATIVE FIELD PROTECTION")


device_schema = (
    schema
    .get("applications", {})
    .get("dcim", {})
    .get("devices", {})
    .get("fields", {})
)


native_requested = config[
    "native_fields"
][
    "dcim.device"
]


native_present = []
native_not_reported = []


for name in native_requested:

    if name in device_schema:

        native_present.append(
            name
        )

        print(
            f"NATIVE PASS: {name}"
        )

    else:

        native_not_reported.append(
            name
        )

        print(
            f"NATIVE INFO: "
            f"{name} not reported "
            f"as writable POST field"
        )


# ------------------------------------------------------------
# Safety checks
# ------------------------------------------------------------

print()
print("[7] ARCHITECTURE VALIDATION")


failures = []


if missing_object_types:

    failures.append(
        "Missing required NetBox "
        "object types."
    )


custom_names = [
    item["name"]
    for item in config[
        "custom_fields"
    ]
]


if len(custom_names) != len(
    set(custom_names)
):

    failures.append(
        "Duplicate custom field names "
        "exist in configuration."
    )


choice_names = [
    item["name"]
    for item in config[
        "choice_sets"
    ].values()
]


if len(choice_names) != len(
    set(choice_names)
):

    failures.append(
        "Duplicate Choice Set names "
        "exist in configuration."
    )


print(
    f"Choice Sets planned : "
    f"{len(config['choice_sets'])}"
)

print(
    f"Custom Fields       : "
    f"{len(config['custom_fields'])}"
)

print(
    f"Tags                : "
    f"{len(config['tags'])}"
)

print(
    f"Object Types used   : "
    f"{len(required_object_types)}"
)


# ------------------------------------------------------------
# Evidence
# ------------------------------------------------------------

plan = {
    "mode": "DRY-RUN",
    "writes_performed": False,
    "choice_sets": {
        "create": choice_create,
        "reuse": choice_reuse,
    },
    "custom_fields": {
        "create": field_create,
        "reuse": field_reuse,
    },
    "tags": {
        "create": tag_create,
        "reuse": tag_reuse,
    },
    "required_object_types": sorted(
        required_object_types
    ),
    "missing_object_types": (
        missing_object_types
    ),
    "native_fields_present": (
        native_present
    ),
    "native_fields_not_reported": (
        native_not_reported
    ),
}


OUTPUT_FILE.parent.mkdir(
    parents=True,
    exist_ok=True,
)


with OUTPUT_FILE.open(
    "w",
    encoding="utf-8",
) as handle:

    json.dump(
        plan,
        handle,
        indent=2,
    )


print()
print("[8] SUMMARY")

print(
    f"Choice Sets create : "
    f"{len(choice_create)}"
)

print(
    f"Choice Sets reuse  : "
    f"{len(choice_reuse)}"
)

print(
    f"Fields create      : "
    f"{len(field_create)}"
)

print(
    f"Fields reuse       : "
    f"{len(field_reuse)}"
)

print(
    f"Tags create        : "
    f"{len(tag_create)}"
)

print(
    f"Tags reuse         : "
    f"{len(tag_reuse)}"
)

print(
    f"Evidence           : "
    f"{OUTPUT_FILE}"
)


if failures:

    print()
    print("=" * 84)
    print("DATA CENTRE METADATA PLAN: FAIL")

    for failure in failures:
        print(f"- {failure}")

    print("=" * 84)

    sys.exit(1)


print()
print("=" * 84)
print("DATA CENTRE METADATA PLAN: PASS")
print("No Custom Fields were created.")
print("No Choice Sets were created.")
print("No Tags were created.")
print("No NetBox objects were modified.")
print("=" * 84)
