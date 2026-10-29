import os
import sys
import requests
from dotenv import load_dotenv

# Always reload the current values from .env
load_dotenv(override=True)

NETBOX_URL = os.getenv("NETBOX_URL", "").strip().rstrip("/")
NETBOX_TOKEN = os.getenv("NETBOX_TOKEN", "").strip()

if not NETBOX_URL:
    print("ERROR: NETBOX_URL is missing from .env")
    sys.exit(1)

if not NETBOX_TOKEN:
    print("ERROR: NETBOX_TOKEN is missing from .env")
    sys.exit(1)

headers = {
    "Authorization": f"Bearer {NETBOX_TOKEN}",
    "Accept": "application/json",
    "Content-Type": "application/json",
}

tags_url = f"{NETBOX_URL}/api/extras/tags/"

TAG_NAME = "API Write Test"
TAG_SLUG = "api-write-test"

print("=" * 70)
print("NETBOX REST API WRITE TEST")
print("=" * 70)

# ------------------------------------------------------------
# Step 1 - Check for an old temporary object
# ------------------------------------------------------------

print("\n[STEP 1] Checking for previous temporary tag")

response = requests.get(
    tags_url,
    headers=headers,
    params={"slug": TAG_SLUG},
    timeout=10,
)

print(f"HTTP Status: {response.status_code}")
response.raise_for_status()

existing = response.json()

if existing["count"] > 0:
    old_tag = existing["results"][0]
    old_id = old_tag["id"]

    print(f"Old temporary tag found: ID={old_id}")
    print("Cleaning it before the test...")

    cleanup = requests.delete(
        f"{tags_url}{old_id}/",
        headers=headers,
        timeout=10,
    )

    print(f"Cleanup HTTP Status: {cleanup.status_code}")

    if cleanup.status_code != 204:
        print("ERROR: Could not clean old temporary tag")
        print(cleanup.text)
        sys.exit(1)
else:
    print("No previous temporary tag found: PASS")


# ------------------------------------------------------------
# Step 2 - POST / create temporary tag
# ------------------------------------------------------------

print("\n[STEP 2] POST temporary tag")

payload = {
    "name": TAG_NAME,
    "slug": TAG_SLUG,
    "color": "9e9e9e",
    "description": "Temporary tag created to validate NetBox REST API write access."
}

response = requests.post(
    tags_url,
    headers=headers,
    json=payload,
    timeout=10,
)

print(f"HTTP Status: {response.status_code}")

if response.status_code != 201:
    print("POST: FAIL")
    print(response.text)
    sys.exit(1)

tag = response.json()
tag_id = tag["id"]

print(f"Created tag ID: {tag_id}")
print(f"Created tag: {tag['name']}")
print("POST: PASS")

request_id = response.headers.get("X-Request-ID")

if request_id:
    print(f"NetBox Request ID: {request_id}")


# ------------------------------------------------------------
# Step 3 - PATCH / update temporary tag
# ------------------------------------------------------------

print("\n[STEP 3] PATCH temporary tag")

detail_url = f"{tags_url}{tag_id}/"

patch_payload = {
    "description":
        "Temporary tag successfully updated through the NetBox REST API."
}

response = requests.patch(
    detail_url,
    headers=headers,
    json=patch_payload,
    timeout=10,
)

print(f"HTTP Status: {response.status_code}")

if response.status_code != 200:
    print("PATCH: FAIL")
    print(response.text)
    sys.exit(1)

print("PATCH: PASS")


# ------------------------------------------------------------
# Step 4 - GET / verify object
# ------------------------------------------------------------

print("\n[STEP 4] GET and validate temporary tag")

response = requests.get(
    detail_url,
    headers=headers,
    timeout=10,
)

print(f"HTTP Status: {response.status_code}")

if response.status_code != 200:
    print("GET verification: FAIL")
    print(response.text)
    sys.exit(1)

tag = response.json()

print(f"Name: {tag['name']}")
print(f"Slug: {tag['slug']}")
print(f"Description: {tag['description']}")

if tag["slug"] != TAG_SLUG:
    print("GET verification: FAIL")
    sys.exit(1)

print("GET verification: PASS")


# ------------------------------------------------------------
# Step 5 - DELETE temporary tag
# ------------------------------------------------------------

print("\n[STEP 5] DELETE temporary tag")

response = requests.delete(
    detail_url,
    headers=headers,
    timeout=10,
)

print(f"HTTP Status: {response.status_code}")

if response.status_code != 204:
    print("DELETE: FAIL")
    print(response.text)
    sys.exit(1)

print("DELETE: PASS")


# ------------------------------------------------------------
# Step 6 - Confirm cleanup
# ------------------------------------------------------------

print("\n[STEP 6] Confirm temporary object is gone")

response = requests.get(
    tags_url,
    headers=headers,
    params={"slug": TAG_SLUG},
    timeout=10,
)

print(f"HTTP Status: {response.status_code}")
response.raise_for_status()

final_result = response.json()

print(f"Matching temporary tags: {final_result['count']}")

if final_result["count"] != 0:
    print("Cleanup validation: FAIL")
    sys.exit(1)

print("Cleanup validation: PASS")

print("\n" + "=" * 70)
print("NetBox API write test: PASS")
print("POST  : PASS")
print("PATCH : PASS")
print("GET   : PASS")
print("DELETE: PASS")
print("No temporary objects remain.")
print("=" * 70)
