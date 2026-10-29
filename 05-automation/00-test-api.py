import os
import sys
import requests
from dotenv import load_dotenv

load_dotenv()

NETBOX_URL = os.getenv("NETBOX_URL")
NETBOX_TOKEN = os.getenv("NETBOX_TOKEN")

if not NETBOX_URL:
    print("ERROR: NETBOX_URL is missing from .env")
    sys.exit(1)

if not NETBOX_TOKEN:
    print("ERROR: NETBOX_TOKEN is missing from .env")
    sys.exit(1)

headers = {
    "Authorization": f"Bearer {NETBOX_TOKEN}",
    "Accept": "application/json",
}

print("=" * 60)
print("NETBOX REST API CONNECTIVITY TEST")
print("=" * 60)

# ------------------------------------------------------------
# Test 1 - NetBox status
# ------------------------------------------------------------

status_url = f"{NETBOX_URL.rstrip('/')}/api/status/"

print(f"\n[TEST 1] GET {status_url}")

try:
    response = requests.get(
        status_url,
        headers=headers,
        timeout=10,
    )

    print(f"HTTP Status: {response.status_code}")

    response.raise_for_status()

    status_data = response.json()

    print("Status endpoint: PASS")

    if "netbox-version" in status_data:
        print(f"NetBox version: {status_data['netbox-version']}")

    if "python-version" in status_data:
        print(f"Python version: {status_data['python-version']}")

except requests.exceptions.RequestException as exc:
    print(f"Status endpoint: FAIL")
    print(f"Error: {exc}")
    sys.exit(1)


# ------------------------------------------------------------
# Test 2 - Retrieve existing sites
# ------------------------------------------------------------

sites_url = f"{NETBOX_URL.rstrip('/')}/api/dcim/sites/"

print(f"\n[TEST 2] GET {sites_url}")

try:
    response = requests.get(
        sites_url,
        headers=headers,
        params={"fields": "id,name,slug,status,region,group"},
        timeout=10,
    )

    print(f"HTTP Status: {response.status_code}")

    response.raise_for_status()

    sites_data = response.json()

    print(f"Sites found: {sites_data['count']}")

    for site in sites_data["results"]:
        status = site.get("status")

        if isinstance(status, dict):
            status = status.get("value")

        print(
            f"- ID={site['id']} | "
            f"Name={site['name']} | "
            f"Slug={site['slug']} | "
            f"Status={status}"
        )

    print("Sites endpoint: PASS")

except requests.exceptions.RequestException as exc:
    print("Sites endpoint: FAIL")
    print(f"Error: {exc}")
    sys.exit(1)


print("\n" + "=" * 60)
print("NetBox API connectivity test: PASS")
print("=" * 60)
