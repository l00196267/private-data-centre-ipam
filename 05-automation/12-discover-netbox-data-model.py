import json
import os
import sys
from pathlib import Path
from urllib.parse import urlparse

import requests
from dotenv import load_dotenv


BASE_DIR = Path(__file__).resolve().parent
PROJECT_DIR = BASE_DIR.parent

OUTPUT_DIR = (
    PROJECT_DIR
    / "08-evidence"
    / "logs"
)

JSON_OUTPUT = (
    OUTPUT_DIR
    / "netbox-data-model-schema.json"
)

TEXT_OUTPUT = (
    OUTPUT_DIR
    / "netbox-data-model-schema.txt"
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
    print(f"\nERROR: {message}")
    sys.exit(1)


if not NETBOX_URL:
    abort("NETBOX_URL missing.")

if not NETBOX_TOKEN:
    abort("NETBOX_TOKEN missing.")


session = requests.Session()

session.headers.update({
    "Authorization": (
        f"Bearer {NETBOX_TOKEN}"
    ),
    "Accept": "application/json",
})


def get_json(url):

    response = session.get(
        url,
        timeout=30,
    )

    if response.status_code != 200:

        abort(
            f"GET {url} returned "
            f"HTTP {response.status_code}"
        )

    return response.json()


def options_json(url):

    response = session.options(
        url,
        timeout=30,
    )

    if response.status_code != 200:

        return {
            "_error": (
                f"HTTP "
                f"{response.status_code}"
            )
        }

    try:
        return response.json()

    except Exception:
        return {
            "_error": (
                "OPTIONS response "
                "was not JSON"
            )
        }


def endpoint_path(url):

    parsed = urlparse(url)

    return parsed.path


print("=" * 88)
print("NETBOX DATA MODEL & FIELD DISCOVERY")
print("=" * 88)

print()
print("MODE: READ-ONLY")
print("Operations: GET / OPTIONS")
print("POST: DISABLED")
print("PATCH: DISABLED")
print("DELETE: DISABLED")


# ============================================================
# API root
# ============================================================

print()
print("[1] DISCOVER API APPLICATIONS")


api_root_url = (
    f"{NETBOX_URL}/api/"
)

api_root = get_json(
    api_root_url
)


apps = {}


for app_name, app_url in sorted(
    api_root.items()
):

    if not isinstance(
        app_url,
        str,
    ):
        continue

    if "/api/" not in app_url:
        continue

    apps[
        app_name
    ] = app_url

    print(
        f"FOUND APP: "
        f"{app_name:<20} "
        f"{endpoint_path(app_url)}"
    )


if not apps:
    abort(
        "No NetBox API applications "
        "were discovered."
    )


# ============================================================
# Endpoint discovery
# ============================================================

print()
print("[2] DISCOVER MODEL ENDPOINTS")


schema = {
    "netbox_url": NETBOX_URL,
    "mode": "READ-ONLY",
    "applications": {},
}


endpoint_count = 0
field_count = 0


for app_name, app_url in sorted(
    apps.items()
):

    # Authentication and plugin internals are
    # intentionally not part of the DC model.
    if app_name in {
        "users",
        "plugins",
        "status",
    }:
        print(
            f"SKIP APP: {app_name}"
        )
        continue


    try:
        app_root = get_json(
            app_url
        )

    except Exception as exc:

        print(
            f"SKIP APP {app_name}: "
            f"{exc}"
        )

        continue


    app_schema = {}


    for model_name, model_url in sorted(
        app_root.items()
    ):

        if not isinstance(
            model_url,
            str,
        ):
            continue

        if not model_url.startswith(
            ("http://", "https://")
        ):
            print(
                f"SKIP NON-ENDPOINT: "
                f"{app_name}.{model_name}"
            )
            continue


        endpoint_count += 1


        print(
            f"INSPECT "
            f"{app_name}."
            f"{model_name}"
        )


        metadata = options_json(
            model_url
        )


        actions = metadata.get(
            "actions",
            {},
        )


        post_fields = actions.get(
            "POST",
            {}
        )


        fields = {}


        for field_name, field_info in (
            post_fields.items()
        ):

            field_count += 1

            fields[
                field_name
            ] = {
                "label": (
                    field_info.get(
                        "label"
                    )
                ),
                "type": (
                    field_info.get(
                        "type"
                    )
                ),
                "required": (
                    field_info.get(
                        "required"
                    )
                ),
                "read_only": (
                    field_info.get(
                        "read_only"
                    )
                ),
                "help_text": (
                    field_info.get(
                        "help_text"
                    )
                ),
                "choices": (
                    field_info.get(
                        "choices"
                    )
                ),
            }


        app_schema[
            model_name
        ] = {
            "endpoint": (
                endpoint_path(
                    model_url
                )
            ),
            "name": metadata.get(
                "name"
            ),
            "description": metadata.get(
                "description"
            ),
            "fields": fields,
        }


    schema[
        "applications"
    ][
        app_name
    ] = app_schema


# ============================================================
# Write evidence
# ============================================================

OUTPUT_DIR.mkdir(
    parents=True,
    exist_ok=True,
)


with JSON_OUTPUT.open(
    "w",
    encoding="utf-8",
) as handle:

    json.dump(
        schema,
        handle,
        indent=2,
    )


lines = []

lines.append(
    "NETBOX DATA MODEL & FIELD DISCOVERY"
)

lines.append(
    "=" * 88
)

lines.append(
    ""
)

lines.append(
    f"Applications inspected: "
    f"{len(schema['applications'])}"
)

lines.append(
    f"Model endpoints       : "
    f"{endpoint_count}"
)

lines.append(
    f"Writable fields       : "
    f"{field_count}"
)

lines.append(
    ""
)


for app_name, app_schema in sorted(
    schema["applications"].items()
):

    lines.append(
        "=" * 88
    )

    lines.append(
        f"APPLICATION: "
        f"{app_name.upper()}"
    )

    lines.append(
        "=" * 88
    )


    for model_name, model in sorted(
        app_schema.items()
    ):

        lines.append(
            ""
        )

        lines.append(
            f"{app_name}."
            f"{model_name}"
        )

        lines.append(
            f"Endpoint: "
            f"{model['endpoint']}"
        )


        fields = model[
            "fields"
        ]


        if not fields:

            lines.append(
                "  No writable POST "
                "fields reported."
            )

            continue


        for field_name, info in (
            fields.items()
        ):

            flags = []

            if info.get(
                "required"
            ):
                flags.append(
                    "REQUIRED"
                )

            if info.get(
                "read_only"
            ):
                flags.append(
                    "READ-ONLY"
                )


            suffix = ""

            if flags:
                suffix = (
                    " ["
                    + ", ".join(
                        flags
                    )
                    + "]"
                )


            lines.append(
                f"  - "
                f"{field_name:<28} "
                f"{str(info.get('type')):<18}"
                f"{suffix}"
            )


with TEXT_OUTPUT.open(
    "w",
    encoding="utf-8",
) as handle:

    handle.write(
        "\n".join(lines)
    )


print()
print("[3] DISCOVERY SUMMARY")

print(
    f"Applications inspected : "
    f"{len(schema['applications'])}"
)

print(
    f"Model endpoints        : "
    f"{endpoint_count}"
)

print(
    f"Writable fields        : "
    f"{field_count}"
)

print(
    f"JSON evidence          : "
    f"{JSON_OUTPUT}"
)

print(
    f"Text evidence          : "
    f"{TEXT_OUTPUT}"
)


print()
print("=" * 88)
print("NETBOX DATA MODEL DISCOVERY: PASS")
print("No NetBox objects were created.")
print("No NetBox objects were modified.")
print("No NetBox objects were deleted.")
print("=" * 88)

