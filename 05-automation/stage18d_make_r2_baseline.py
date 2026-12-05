"""
Create THE immutable Stage 18D-r2 protected baseline artifact (run once; refuses to run if one exists).

  07-testing/raw/stage18d/18d-r2-baseline-<UTC>.json

Source state: `invariants_before` of 18d-D3-canary-20261205T100139Z = the first state measured with the 18D-r2 definition.
The artifact records WHY that point is correct, with proof from the NetBox change log:
  AFTER  D1 schema (18d-D1-verify PASS) and D2 simulated assets (18d-D2-verify PASS);
  BEFORE D3 population across the operational scope (first D3 apply write), D4, any readiness write and any 18E write.
  The only object change between D2 verify and the baseline is the D3 canary target dub-b01-r01-cs-a (asset_tag written by the
  failed canary 18d-D3-canary-20261205T095752Z, kept as evidence) + its journal entry. asset_tag/display are NOT inputs of the
  r2 definition; this is proven by recomputing the r2 hashes on the live state now and by the display-reverted legacy hashes.
READ-ONLY against NetBox (GET only).
"""

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import stage18d_engine as D  # noqa: E402
import ipam_experiment_common as common  # noqa: E402

E = D.E
_request = E.nb.session.request
E.nb.session.request = lambda m, u, *a, **k: (_request(m, u, *a, **k) if m.upper() in ("GET", "HEAD", "OPTIONS")
                                              else (_ for _ in ()).throw(RuntimeError(f"READ-ONLY GUARD {m} {u}")))
RAW = E.PROJECT / "07-testing/raw/stage18d"
SOURCE = "18d-D3-canary-20261205T100139Z.json"
LEGACY_18C = {"fabric_cables": "d8b8f100ae573626", "oob_console_cables": "540d6867f616b6f2", "asns": "e86b1fd6bcfde136",
              "underlay_and_loopback_ips": "6928b3033c6b3fba", "config_contexts": "8689e70c6a463020",
              "cisco_dell_device_types": "322a6b75d9b0fb00", "cisco_dell_templates": "a6cc464f33ce97d6",
              "primary_ip4": "7ae6a815b95bcd8a", "brk_non_mgmt_interfaces": "9b3469a25a55c02c"}


def ts(name):
    return datetime.strptime(name.rsplit("-", 1)[1].split(".")[0], "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)


def iso(t):
    return t.strftime("%Y-%m-%dT%H:%M:%SZ")


def main():
    if list(RAW.glob(D.BASELINE_GLOB)):
        sys.exit("baseline artifact already exists - immutable, not recreated")
    src = json.loads((RAW / SOURCE).read_text(encoding="utf-8"))
    inv = src["invariants_before"]
    assert inv["protected_definition"].startswith("18D-r2")
    d1v = sorted(RAW.glob("18d-D1-verify-*.json"))[0].name
    d2v = sorted(RAW.glob("18d-D2-verify-*.json"))[0].name
    d3a = sorted(RAW.glob("18d-D3-apply-*.json"))[0].name
    t_d2v, t_base, t_d3a = ts(d2v), ts(SOURCE), ts(d3a)
    between = E.get_all("core/object-changes/", time_after=iso(t_d2v), time_before=iso(t_base))
    between_s = sorted({(c["action"]["value"], c["changed_object_type"], str(c["object_repr"])) for c in between})
    allowed = all(t in ("extras.journalentry",) or (t == "dcim.device" and r.startswith("dub-b01-r01-cs-a")) for _, t, r in between_s)
    d3_first = E.get_all("core/object-changes/", time_after=iso(t_base), changed_object_type="dcim.device")
    d3_first = min((c["time"] for c in d3_first), default=None)
    L = E.load()
    now = E.snapshots(L)
    rederive = {k: now["protected_component_sha256"][k] == inv["protected_component_sha256"][k] for k in inv["protected_component_sha256"]}
    legacy = {k: now["legacy_18c_protected_component_sha256_display_reverted"][k] == v for k, v in LEGACY_18C.items()}
    readiness_writes = [c for c in E.get_all("core/object-changes/", time_after=iso(t_base), changed_object_type="dcim.device")
                        if "readiness_state" in json.dumps((c.get("postchange_data") or {}).get("custom_fields", {}))
                        and ((c.get("postchange_data") or {}).get("custom_fields") or {}).get("readiness_state")]
    proof = {
        "after_D1_schema": {"evidence": d1v, "result": json.loads((RAW / d1v).read_text(encoding="utf-8"))["result"]},
        "after_D2_simulated_assets": {"evidence": d2v, "result": json.loads((RAW / d2v).read_text(encoding="utf-8"))["result"]},
        "changes_between_D2_verify_and_baseline": between_s,
        "only_canary_target_and_journal_between": allowed,
        "before_first_D3_apply": {"evidence": d3a, "baseline_before_d3_apply": t_base < t_d3a, "first_device_change_after_baseline": d3_first},
        "readiness_writes_before_artifact": len(readiness_writes),
        "stage18e_evidence_before_artifact": len(list((E.PROJECT / "07-testing/raw/stage18e").glob("18e-*.json"))),
        "r2_hashes_rederived_now_equal": rederive,
        "r2_independent_of_D3_D4_fields": all(rederive.values()),
        "legacy_18c_display_reverted_equal_now": legacy,
    }
    ok = (proof["after_D1_schema"]["result"] == "PASS" and proof["after_D2_simulated_assets"]["result"] == "PASS" and allowed
          and t_base < t_d3a and not readiness_writes and proof["stage18e_evidence_before_artifact"] == 0
          and all(rederive.values()) and all(legacy.values()))
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    art = {
        "artifact": "18D-r2 protected baseline (immutable)", "created_utc": stamp, "definition": inv["protected_definition"],
        "source_evidence": SOURCE, "source_field": "invariants_before", "baseline_state_utc": iso(t_base),
        "scope": "protected set of stage18d_engine.snapshots (18D-r2): fabric cables, BRK interfaces/identity (excl. operational fields), "
                 "underlay/loopback IPs, ASNs, config context, semantic prefixes, VLANs, IP ranges, Cisco/Dell types+templates, "
                 "OOB/console cables, pre-existing OOB IPs, primary_ip4, power topology, cooling topology",
        "why_correct": "first state measured with the r2 definition; after D1+D2 PASS; before D3 scope population, D4, readiness and 18E; "
                       "the only intervening change (cs-a asset_tag from the failed canary) is not an input of r2 (re-derivation equal)",
        "proof": proof, "valid": ok,
        "protected_sha256": inv["protected_sha256"], "protected_component_sha256": inv["protected_component_sha256"],
        "brownfield_sha256": inv["brownfield_sha256"], "canonical_address_set_sha256": inv["canonical_address_set_sha256"],
        "preexisting_ips_sha256": inv["preexisting_ips_sha256"], "changelog_deletes": inv["changelog_deletes"],
        "loader": "stage18d_engine.baseline_r2() loads exactly this file; >1 or 0 artifacts raise (no silent drift)",
    }
    print(json.dumps(proof, indent=1, default=str))
    if not ok:
        sys.exit("BASELINE PROOF FAILED - artifact not written")
    out = RAW / f"18d-r2-baseline-{stamp}.json"
    common.refuse_existing(out)
    common.write_json(out, art)
    print(f"VALID={ok}  wrote {out.relative_to(E.PROJECT)}")


if __name__ == "__main__":
    main()
