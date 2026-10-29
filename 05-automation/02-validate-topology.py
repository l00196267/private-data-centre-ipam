from pathlib import Path
import sys
import yaml

CONFIG_FILE = Path(__file__).parent / "config" / "topology.yaml"


def fail(message):
    print(f"ERROR: {message}")
    sys.exit(1)


print("=" * 70)
print("PRIVATE DATA CENTRE TOPOLOGY VALIDATION")
print("=" * 70)

if not CONFIG_FILE.exists():
    fail(f"Configuration file not found: {CONFIG_FILE}")

with CONFIG_FILE.open("r", encoding="utf-8") as file:
    config = yaml.safe_load(file)


# ------------------------------------------------------------
# Read topology configuration
# ------------------------------------------------------------

data_halls = config["data_halls"]
rack_design = config["rack_design"]
layout = rack_design["layout"]
density = config["device_density"]

racks_per_row = rack_design["racks_per_row"]

network_per_row = layout["network"]
compute_per_row = layout["compute"]
storage_per_row = layout["storage"]
reserved_per_row = layout["reserved"]

defined_racks_per_row = (
    network_per_row
    + compute_per_row
    + storage_per_row
    + reserved_per_row
)


# ------------------------------------------------------------
# Structural validation
# ------------------------------------------------------------

print("\n[VALIDATION 1] Rack layout")

print(f"Configured racks per row : {racks_per_row}")
print(f"Defined rack roles total : {defined_racks_per_row}")

if defined_racks_per_row != racks_per_row:
    fail(
        "Rack role distribution does not equal racks_per_row."
    )

print("Rack layout: PASS")


# ------------------------------------------------------------
# Calculate totals
# ------------------------------------------------------------

print("\n[VALIDATION 2] Data centre scale")

total_rows = sum(hall["rows"] for hall in data_halls)
total_racks = total_rows * racks_per_row

total_network_racks = total_rows * network_per_row
total_compute_racks = total_rows * compute_per_row
total_storage_racks = total_rows * storage_per_row
total_reserved_racks = total_rows * reserved_per_row

print(f"Data halls      : {len(data_halls)}")
print(f"Rows            : {total_rows}")
print(f"Racks           : {total_racks}")
print(f"Network racks   : {total_network_racks}")
print(f"Compute racks   : {total_compute_racks}")
print(f"Storage racks   : {total_storage_racks}")
print(f"Reserved racks  : {total_reserved_racks}")


# ------------------------------------------------------------
# Calculate device scale
# ------------------------------------------------------------

print("\n[VALIDATION 3] Device scale")

compute_servers = (
    total_compute_racks
    * density["compute_devices_per_compute_rack"]
)

storage_devices = (
    total_storage_racks
    * density["storage_devices_per_storage_rack"]
)

compute_tors = (
    total_compute_racks
    * density["tor_switches_per_compute_rack"]
)

storage_tors = (
    total_storage_racks
    * density["tor_switches_per_storage_rack"]
)

total_tors = compute_tors + storage_tors

total_workload_devices = compute_servers + storage_devices
total_devices = total_workload_devices + total_tors

print(f"Compute servers : {compute_servers}")
print(f"Storage devices : {storage_devices}")
print(f"ToR switches    : {total_tors}")
print(f"Total devices   : {total_devices}")


# ------------------------------------------------------------
# Naming preview
# ------------------------------------------------------------

print("\n[VALIDATION 4] Naming preview")

row_format = config["naming"]["row_format"]
rack_format = config["naming"]["rack_format"]

for hall in data_halls:
    hall_code = hall["code"]

    first_row = row_format.format(
        hall=hall_code,
        row=1,
    )

    first_rack = rack_format.format(
        hall=hall_code,
        row=1,
        rack=1,
    )

    last_row_number = hall["rows"]

    last_row = row_format.format(
        hall=hall_code,
        row=last_row_number,
    )

    last_rack = rack_format.format(
        hall=hall_code,
        row=last_row_number,
        rack=racks_per_row,
    )

    print(
        f"{hall['name']}: "
        f"{first_row} / {first_rack} "
        f"... "
        f"{last_row} / {last_rack}"
    )


# ------------------------------------------------------------
# Final result
# ------------------------------------------------------------

print("\n" + "=" * 70)
print("Topology validation: PASS")
print(f"Expected Data Halls : {len(data_halls)}")
print(f"Expected Rows       : {total_rows}")
print(f"Expected Racks      : {total_racks}")
print(f"Expected Devices    : {total_devices}")
print("=" * 70)
