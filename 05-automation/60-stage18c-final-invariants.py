"""
Stage 18C final invariant proof (READ-ONLY). Compares live state with the Stage 18C baselines:
  - delete count / T01-T10 / brownfield: 18c2-P-precheck (start of 18C implementation)
  - protected set (fabric, BGP/ASN, loopbacks, /31, config context, Cisco/Dell types, OOB/console): 18c3-P-precheck
    (definition extended in 18C-3 with OOB/console objects; per-component hashes first recorded in 18c3-C3-canary-20261204T201313Z,
     whose overall protected hash equals the 18c3-P-precheck baseline 1f101059...)
  - Power A/B + OOB/console + cooling topology: latest 18C-4 validation
Writes 07-testing/raw/stage18c/18c-final-invariants-<stamp>.json (+ log). No write to NetBox (method guard).
"""
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import stage18c_engine as E  # noqa: E402

_orig = E.nb.session.request


def _guarded(method, url, *a, **k):
    if method.upper() not in ("GET", "HEAD", "OPTIONS"):
        raise RuntimeError(f"read-only: {method} refused")
    return _orig(method, url, *a, **k)


E.nb.session.request = _guarded
EV = E.EVID


def jl(pattern, idx=-1):
    return json.loads(sorted(EV.glob(pattern))[idx].read_text(encoding="utf-8")), sorted(EV.glob(pattern))[idx].name


def main():
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    name = f"18c-final-invariants-{stamp}"
    ch_before = E.count("core/object-changes/")
    L = E.load()
    now = E.invariants(L)
    b2, n2 = jl("18c2-P-precheck-*.json")
    b3, n3 = jl("18c3-P-precheck-*.json")
    c3, nc3 = json.loads((EV / "18c3-C3-canary-20261204T201313Z.json").read_text(encoding="utf-8")), "18c3-C3-canary-20261204T201313Z.json"
    v4, n4 = jl("18c4-physical-validation-*.json")
    i2, i3, comp0 = b2["invariants"], b3["invariants"], c3["invariants_before"]["protected_component_sha256"]
    comp = now["protected_component_sha256"]
    named = {"28 production fabric cables": "fabric_cables", "BGP intent / config context": "config_contexts", "ASNs": "asns",
             "loopbacks + /31 underlay IPs (VRF)": "underlay_and_loopback_ips", "fabric interfaces": "brk_non_mgmt_interfaces",
             "BRK fabric device identity": "brk_devices_identity", "prefixes": "prefixes", "VLANs": "vlans", "IP ranges": "ip_ranges",
             "Cisco/Dell shared device types": "cisco_dell_device_types", "Cisco/Dell templates": "cisco_dell_templates",
             "OOB/console cables (18C-2)": "oob_console_cables", "OOB IPs (18C-2)": "oob_ips", "primary_ip4 (operational)": "primary_ip4"}
    s4 = v4["summary"]
    checks = {
        "t01_t10_canonical_unchanged": E.t_ok(now) and now["canonical_address_set_sha256"] == i2["canonical_address_set_sha256"],
        "canonical_120_controlled_addresses": now["canonical_count"] == 120,
        "brownfield_unchanged": now["brownfield_sha256"] == i2["brownfield_sha256"] == i3["brownfield_sha256"],
        "protected_unchanged": now["protected_sha256"] == i3["protected_sha256"],
        **{f"{k}_unchanged": comp[v] == comp0[v] for k, v in named.items()},
        "fabric_cable_count_28": now["protected_counts"]["fabric_cables"] == 28,
        "asn_count_16": now["protected_counts"]["asns"] == 16,
        "deletes_unchanged_from_18c_baseline": now["changelog_deletes"] == i2["changelog_deletes"] == 291,
        "oob_console_topology_intact": v4["result"] == "PASS" and s4["oob_path_valid"] == "18/18" and s4["console_path_valid"] == "16/16",
        "power_a_b_intact": s4["psu1_reaches_a"] == "20/20" and s4["psu2_reaches_b"] == "20/20" and s4["pdus_ok"] == "18/18",
        "cooling_topology_intact": s4.get("cooling_feed_association") == "20/20",
    }
    ch_after = E.count("core/object-changes/")
    checks["read_only_this_run"] = ch_before == ch_after
    result = "PASS" if all(checks.values()) else "FAIL"
    for k, v in checks.items():
        E.out(f"  {'PASS' if v else 'FAIL'}  {k}")
    E.out("No configuration push: Stage 18C scripts call only the NetBox REST API (no SSH/NETCONF/Ansible to devices); "
          "config context and platform template unchanged (config_contexts hash).")
    E.out(f"Baselines: {n2}, {n3}, {nc3}; validation {n4}")
    E.out(f"Change log {ch_before} -> {ch_after}; deletes {now['changelog_deletes']}")
    E.out(f"RESULT: {result}")
    E.Stage(prefix="18c").finish(name, {
        "stage": "18C-final", "timestamp_utc": stamp, "result": result, "read_only": checks["read_only_this_run"], "checks": checks,
        "baselines": {"start_of_18c_implementation": n2, "protected_definition": n3, "protected_components": nc3, "validation_18c4": n4},
        "protected_component_sha256_baseline": comp0, "protected_component_sha256_now": comp,
        "no_configuration_push": True, "invariants_now": now,
    })
    sys.exit(0 if result == "PASS" else 1)


if __name__ == "__main__":
    main()
