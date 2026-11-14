import argparse
import os
import sys
from pathlib import Path

import requests
import yaml
from dotenv import load_dotenv


BASE_DIR = Path(__file__).resolve().parent
PROJECT_DIR = BASE_DIR.parent
CONFIG_FILE = BASE_DIR / "config" / "data-centre-metadata.yaml"

load_dotenv(PROJECT_DIR / ".env", override=True)

NETBOX_URL = os.getenv("NETBOX_URL", "").strip().rstrip("/")
NETBOX_TOKEN = os.getenv("NETBOX_TOKEN", "").strip()

parser = argparse.ArgumentParser()
parser.add_argument(
    "--apply",
    action="store_true",
    help="Create metadata objects in NetBox.",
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

if not CONFIG_FILE.exists():
    abort(f"Missing config: {CONFIG_FILE}")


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
            print(response.text[:3000])
            abort(
                f"GET {path} returned "
                f"HTTP {response.status_code}"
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
        print()
        print("FAILED PAYLOAD:")
        print(payload)

        print()
        print("NETBOX RESPONSE:")
        print(response.text[:4000])

        abort(
            f"POST {path} returned "
            f"HTTP {response.status_code}"
        )

    return response.json()


def choice_value(value):
    if isinstance(value, dict):
        return value.get("value")
    return value


def related_id(value):
    if isinstance(value, dict):
        return value.get("id")
    return value


def related_ids(values):
    result = set()

    for value in values or []:
        if isinstance(value, dict):
            if value.get("id") is not None:
                result.add(value["id"])
        elif isinstance(value, int):
            result.add(value)

    return result


def human_label(value):
    words = value.replace("_", " ").split()

    special = {
        "aws": "AWS",
        "dco": "DCO",
        "dceo": "DCEO",
        "sre": "SRE",
        "bmc": "BMC",
    }

    result = []

    for word in words:
        result.append(
            special.get(
                word.lower(),
                word.capitalize(),
            )
        )

    return " ".join(result)


TYPE_MAP = {
    "text": "text",
    "boolean": "boolean",
    "selection": "select",
}


print("=" * 84)
print("DATA CENTRE METADATA DEPLOYMENT")
print("=" * 84)

print()

if args.apply:
    print("MODE: APPLY")
    print("Operations: GET / POST")
else:
    print("MODE: DRY-RUN")
    print("Operations: GET only")

print("PATCH: DISABLED")
print("DELETE: DISABLED")


# ------------------------------------------------------------------
# Current state
# ------------------------------------------------------------------

print()
print("[1] CURRENT STATE")

choice_sets = get_all(
    "/api/extras/custom-field-choice-sets/"
)

custom_fields = get_all(
    "/api/extras/custom-fields/"
)

tags = get_all(
    "/api/extras/tags/"
)

object_types = get_all(
    "/api/core/object-types/"
)

print(f"Choice Sets   : {len(choice_sets)}")
print(f"Custom Fields : {len(custom_fields)}")
print(f"Tags          : {len(tags)}")
print(f"Object Types  : {len(object_types)}")


object_type_map = {}

for obj in object_types:
    app_label = obj.get("app_label")
    model = obj.get("model")

    if app_label and model:
        object_type_map[
            f"{app_label}.{model}"
        ] = obj


# ------------------------------------------------------------------
# Validate referenced object types
# ------------------------------------------------------------------

print()
print("[2] OBJECT TYPE VALIDATION")

required_object_types = set()

for field in config["custom_fields"]:
    required_object_types.update(
        field["object_types"]
    )


for name in sorted(required_object_types):

    if name not in object_type_map:
        abort(
            f"Required Object Type "
            f"missing: {name}"
        )

    print(f"PASS: {name}")


# ------------------------------------------------------------------
# Choice Sets
# ------------------------------------------------------------------

print()
print("[3] CHOICE SETS")

choice_sets_by_name = {
    item["name"]: item
    for item in choice_sets
}

choice_created = 0
choice_reused = 0


for key, definition in config[
    "choice_sets"
].items():

    name = definition["name"]

    desired_choices = [
        [
            value,
            human_label(value),
        ]
        for value in definition["values"]
    ]

    if name in choice_sets_by_name:

        existing = choice_sets_by_name[name]

        actual = existing.get(
            "extra_choices"
        ) or []

        actual_normalized = [
            list(item)
            for item in actual
        ]

        if actual_normalized != desired_choices:
            abort(
                f"Choice Set '{name}' exists "
                f"but choices differ."
            )

        print(
            f"REUSE  {name}"
        )

        choice_reused += 1
        continue


    print(
        f"CREATE {name} "
        f"({len(desired_choices)} choices)"
    )


    if args.apply:

        payload = {
            "name": name,
            "description": (
                "Controlled choice set for "
                "Private Data Centre operations."
            ),
            "base_choices": None,
            "extra_choices": desired_choices,
            "choice_colors": {},
            "order_alphabetically": False,
        }

        created = post(
            "/api/extras/"
            "custom-field-choice-sets/",
            payload,
        )

        choice_sets_by_name[
            name
        ] = created


    choice_created += 1


# Dry-run needs placeholder IDs only after real creation.
if args.apply:
    choice_sets = get_all(
        "/api/extras/custom-field-choice-sets/"
    )

    choice_sets_by_name = {
        item["name"]: item
        for item in choice_sets
    }


# ------------------------------------------------------------------
# Tags
# ------------------------------------------------------------------

print()
print("[4] TAGS")

tags_by_slug = {
    item["slug"]: item
    for item in tags
}

tag_created = 0
tag_reused = 0


for definition in config["tags"]:

    name = definition["name"]
    slug = definition["slug"]

    if slug in tags_by_slug:

        existing = tags_by_slug[slug]

        if existing.get("name") != name:
            abort(
                f"Tag slug '{slug}' exists "
                f"with unexpected name "
                f"'{existing.get('name')}'."
            )

        print(
            f"REUSE  {name}"
        )

        tag_reused += 1
        continue


    print(
        f"CREATE {name}"
    )


    if args.apply:

        created = post(
            "/api/extras/tags/",
            {
                "name": name,
                "slug": slug,
                "description": (
                    "Private Data Centre "
                    "operational classification."
                ),
            },
        )

        tags_by_slug[slug] = created


    tag_created += 1


# ------------------------------------------------------------------
# Custom Fields
# ------------------------------------------------------------------

print()
print("[5] CUSTOM FIELDS")

custom_fields_by_name = {
    item["name"]: item
    for item in custom_fields
}

field_created = 0
field_reused = 0


for definition in config[
    "custom_fields"
]:

    name = definition["name"]

    if definition["type"] not in TYPE_MAP:
        abort(
            f"{name}: unsupported configured "
            f"type {definition['type']}"
        )

    api_type = TYPE_MAP[
        definition["type"]
    ]

    desired_object_types = set(
        definition["object_types"]
    )


    desired_choice_set_id = None

    if api_type == "select":

        choice_key = definition.get(
            "choice_set"
        )

        if not choice_key:
            abort(
                f"{name}: selection field "
                f"has no Choice Set."
            )

        choice_definition = config[
            "choice_sets"
        ].get(choice_key)

        if not choice_definition:
            abort(
                f"{name}: unknown Choice Set "
                f"key {choice_key}"
            )


        if args.apply:

            choice_name = (
                choice_definition["name"]
            )

            if choice_name not in (
                choice_sets_by_name
            ):
                abort(
                    f"{name}: Choice Set "
                    f"not available: "
                    f"{choice_name}"
                )

            desired_choice_set_id = (
                choice_sets_by_name[
                    choice_name
                ]["id"]
            )


    if name in custom_fields_by_name:

        existing = (
            custom_fields_by_name[
                name
            ]
        )

        problems = []

        if (
            choice_value(
                existing.get("type")
            )
            != api_type
        ):
            problems.append(
                "type mismatch"
            )

        if (
            existing.get("group_name", "")
            != definition[
                "group_name"
            ]
        ):
            problems.append(
                "group mismatch"
            )

        actual_object_types = set()

        for value in existing.get(
            "object_types",
            []
        ):
            if isinstance(value, str):
                actual_object_types.add(value)

            elif isinstance(value, dict):
                app_label = value.get(
                    "app_label"
                )
                model = value.get(
                    "model"
                )

                if app_label and model:
                    actual_object_types.add(
                        f"{app_label}.{model}"
                    )

        if (
            actual_object_types
            != desired_object_types
        ):
            problems.append(
                "object type mismatch"
            )


        if api_type == "select":

            actual_choice_set_id = (
                related_id(
                    existing.get(
                        "choice_set"
                    )
                )
            )

            if (
                actual_choice_set_id
                != desired_choice_set_id
            ):
                problems.append(
                    "choice set mismatch"
                )


        if problems:

            abort(
                f"Custom Field '{name}' "
                f"exists but differs: "
                + ", ".join(problems)
            )


        print(
            f"REUSE  {name:<28} "
            f"{api_type:<8} "
            f"{definition['group_name']}"
        )

        field_reused += 1
        continue


    print(
        f"CREATE {name:<28} "
        f"{api_type:<8} "
        f"{definition['group_name']}"
    )


    if args.apply:

        payload = {
            "object_types": sorted(
                desired_object_types
            ),
            "type": api_type,
            "name": name,
            "label": definition["label"],
            "group_name": (
                definition["group_name"]
            ),
            "description": (
                definition.get(
                    "description",
                    ""
                )
            ),
            "required": False,
            "unique": False,
        }


        if api_type == "select":
            payload[
                "choice_set"
            ] = desired_choice_set_id


        created = post(
            "/api/extras/custom-fields/",
            payload,
        )

        custom_fields_by_name[
            name
        ] = created


    field_created += 1


# ------------------------------------------------------------------
# Dry-run result
# ------------------------------------------------------------------

print()
print("[6] SUMMARY")

print(
    f"Choice Sets create : "
    f"{choice_created}"
)

print(
    f"Choice Sets reuse  : "
    f"{choice_reused}"
)

print(
    f"Fields create      : "
    f"{field_created}"
)

print(
    f"Fields reuse       : "
    f"{field_reused}"
)

print(
    f"Tags create        : "
    f"{tag_created}"
)

print(
    f"Tags reuse         : "
    f"{tag_reused}"
)


if not args.apply:

    print()
    print("=" * 84)
    print("DATA CENTRE METADATA PRECHECK: PASS")
    print("No NetBox objects were created.")
    print("Run with --apply only after review.")
    print("PATCH operations were not performed.")
    print("DELETE operations were not performed.")
    print("=" * 84)

    sys.exit(0)


# ------------------------------------------------------------------
# Post-write validation
# ------------------------------------------------------------------

print()
print("[7] POST-WRITE VALIDATION")

final_choice_sets = get_all(
    "/api/extras/custom-field-choice-sets/"
)

final_custom_fields = get_all(
    "/api/extras/custom-fields/"
)

final_tags = get_all(
    "/api/extras/tags/"
)


final_choice_names = {
    item["name"]
    for item in final_choice_sets
}

final_field_names = {
    item["name"]
    for item in final_custom_fields
}

final_tag_slugs = {
    item["slug"]
    for item in final_tags
}


expected_choice_names = {
    definition["name"]
    for definition in config[
        "choice_sets"
    ].values()
}

expected_field_names = {
    definition["name"]
    for definition in config[
        "custom_fields"
    ]
}

expected_tag_slugs = {
    definition["slug"]
    for definition in config[
        "tags"
    ]
}


checks = [
    (
        expected_choice_names.issubset(
            final_choice_names
        ),
        "All 14 Choice Sets exist",
    ),
    (
        expected_field_names.issubset(
            final_field_names
        ),
        "All 25 Custom Fields exist",
    ),
    (
        expected_tag_slugs.issubset(
            final_tag_slugs
        ),
        "All 12 Tags exist",
    ),
]


failures = []


for passed, description in checks:

    if passed:
        print(
            f"PASS: {description}"
        )
    else:
        print(
            f"FAIL: {description}"
        )
        failures.append(description)


if failures:

    print()
    print("=" * 84)
    print("DATA CENTRE METADATA DEPLOYMENT: FAIL")

    for failure in failures:
        print(f"- {failure}")

    print()
    print(
        "Recovery rule: do not delete "
        "partial metadata. Correct the "
        "problem and rerun; valid objects "
        "will be reused."
    )

    print("=" * 84)
    sys.exit(1)


print()
print("=" * 84)
print("DATA CENTRE METADATA DEPLOYMENT: PASS")
print("Choice Sets, Custom Fields and Tags validated.")
print("No PATCH operations were performed.")
print("No DELETE operations were performed.")
print("=" * 84)
