"""
Stage 18D / 18E engine: the Stage 18C gated reconciler (stage18c_engine.py, unchanged) re-targeted at the operational stages.

What is reused unchanged from stage18c_engine:
  * execute_op(): one state-changing call + authoritative read-back GET + postcondition (HTTP success alone is never success);
  * MAX_ATTEMPTS_PER_TARGET_ACTION = 1 (no automatic retry), journal only on HTTP_SUCCESS_AND_CONVERGED;
  * DELETE refused at the HTTP layer; gates precheck -> plan -> canary -> apply -> verify (plan must be empty).

What this module changes (documented, deliberate):
  1. evidence/log directories (07-testing/raw/<stage>/, 08-evidence/logs/<stage>/);
  2. journal entries may be written on prefixes, IPs, inventory items and devices (18C allowed DCIM objects only);
  3. the PROTECTED snapshot definition (18D definition), compared to the 18C-3 definition:
       - `prefixes`: semantic hash (id, CIDR, VRF, status, role, scope, is_pool, mark_utilized, tenant) instead of
         (id, CIDR, last_updated): 18D-0 adds metadata (custom field `environment`) that bumps last_updated without changing
         any address-space semantics. A CIDR / VRF / status / role / scope change still fails the invariant.
       - BRK device custom-field hash additionally excludes the operational fields written by 18D/18E (OPERATIONAL_CF).
         All fabric/routing identity fields (bgp_asn, fabric_domain, role, type, rack, position, tags, owner, status) stay in.
       - `oob_ips`: IPs assigned to simulated test assets (tag simulated-test-asset, created by 18D-2) are excluded, so the
         20 pre-existing OOB IPs are compared exactly as before.
       - NEW components: power topology (BRK-B01-PWR cables + operational PSUs) and cooling topology (sources, feeds,
         device cooling_method) so the 18C-3 / 18C-5 results are protected too.
     The 18C-3 definition is still computed and recorded as `legacy_18c_protected_component_sha256` for transparency.
  3b. 18D-r2 (2026-12-05, after the false positive in 18d-D3-canary-20261205T095752Z): cable terminations are hashed by
     IDENTITY (object_type, object_id) instead of the nested API representation. NetBox renders a device's `display` as
     "name (asset_tag)", so filling a native asset_tag on a device (18D-3) changed the nested termination JSON of its cables
     without any cable change. Proof (same run): with only the display suffix reverted the 18C legacy hash returns exactly to
     540d6867f616b6f2, and the change log shows no dcim.cable change except the 6 SIM-B01-* cables created by 18D-2.
     A cable re-termination, re-label or any cable save still fails the invariant (id, label, last_updated, termination ids).
  5. Stage 18H-A authorised baseline evolution: prefixes that exactly match an approved addition in
     config/authorised-baseline-changes.json are reported as `authorised_baseline_additions` and excluded from
     `prefixes_semantic`; the immutable 18D-r2 baseline artifact is not rewritten (see split_authorised_prefixes()).
  4. IP invariant: the set of pre-existing IPs (everything not on a simulated test asset) must be byte-identical
     (id, address, last_updated); new IPs are allowed only on simulated test assets.
"""

import hashlib
import ipaddress
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import stage18c_engine as E  # noqa: E402
import ipam_experiment_common as common  # noqa: E402

PROJECT = E.PROJECT
SIM_TAG = "simulated-test-asset"
OPERATIONAL_CF = {
    "power_redundancy_class",                                 # 18C-3 exclusion (kept)
    "asset_identity_source", "health_state", "readiness_state", "tt_state", "tt_priority", "replacement_state",
    "incident_ticket", "replacement_ticket", "replacement_authorized", "last_health_event",
}
E.OBJ_TYPE.update({
    "ipam/prefixes": "ipam.prefix", "ipam/ip-addresses": "ipam.ipaddress", "dcim/interfaces": "dcim.interface",
    "dcim/inventory-items": "dcim.inventoryitem", "dcim/inventory-item-roles": "dcim.inventoryitemrole",
    "extras/custom-field-choice-sets": "extras.customfieldchoiceset", "extras/tags": "extras.tag",
    "dcim/power-ports": "dcim.powerport",
})
JOURNAL_TYPES = E.JOURNAL_TYPES | {"ipam.prefix", "ipam.ipaddress", "dcim.inventoryitem", "dcim.device", "dcim.devicetype"}
E.ENDPOINTS.update({"inventory_items": "dcim/inventory-items/", "inventory_roles": "dcim/inventory-item-roles/",
                    "choice_sets": "extras/custom-field-choice-sets/"})

_legacy_snapshots = E.snapshots
STAGE_DIR = {"name": None}


def configure(stage_dir):
    """Point evidence + logs of the shared engine at 07-testing/raw/<stage_dir>/ and 08-evidence/logs/<stage_dir>/."""
    STAGE_DIR["name"] = stage_dir
    E.EVID = PROJECT / f"07-testing/raw/{stage_dir}"
    E.LOGS = PROJECT / f"08-evidence/logs/{stage_dir}"


def sha(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True, default=str).encode()).hexdigest()


def term_id(terms):
    return sorted((t["object_type"], t["object_id"]) for t in terms or [])


_SIM_DISPLAY = __import__("re").compile(r" \(SIM-AT-[^)]*\)$")


def strip_asset_display(x):
    """Remove the ' (SIM-AT-...)' suffix NetBox appends to a device display - used to recompute legacy 18C hashes."""
    if isinstance(x, dict):
        y = {k: strip_asset_display(v) for k, v in x.items()}
        if isinstance(y.get("display"), str):
            y["display"] = _SIM_DISPLAY.sub("", y["display"])
        return y
    if isinstance(x, list):
        return [strip_asset_display(v) for v in x]
    return x


def sim_device_ids(L):
    return {d["id"] for d in L["devices"] if any(t["slug"] == SIM_TAG for t in d["tags"])}


def ip_device_id(ip):
    return ((ip.get("assigned_object") or {}).get("device") or {}).get("id")


# ===================================================================== authorised baseline evolution (Stage 18H-A)
# The immutable 18D-r2 baseline is never rewritten. A change approved after it (e.g. CHG-18H-A-AWS-IPAM-RESERVATION) is
# declared in config/authorised-baseline-changes.json with its exact semantics. Prefixes that match a declared addition
# EXACTLY are reported separately and left out of `prefixes_semantic`; anything else (an undeclared prefix, or the declared
# CIDR with any different semantic field) stays in the protected hash and fails the invariant as before.
AUTHORISED_CHANGES_FILE = Path(__file__).resolve().parent / "config" / "authorised-baseline-changes.json"


def _prefix_semantic_matches(p, sem):
    return (p["prefix"] == sem["prefix"] and E.oid(p.get("vrf")) == sem["vrf"] and E.val(p.get("status")) == sem["status"]
            and ((p.get("role") or {}).get("slug")) == sem["role_slug"] and p.get("scope_type") == sem["scope_type"]
            and ((p.get("scope") or {}).get("slug")) == sem["scope_slug"] and p.get("is_pool") == sem["is_pool"]
            and p.get("mark_utilized") == sem["mark_utilized"] and E.oid(p.get("tenant")) == sem["tenant"])


def split_authorised_prefixes(prefixes):
    """-> (prefixes compared with the baseline, [authorised additions found]). Each declared addition may match at most one prefix."""
    reg = json.loads(AUTHORISED_CHANGES_FILE.read_text(encoding="utf-8")) if AUTHORISED_CHANGES_FILE.exists() else {"changes": []}
    keep, found, used = [], [], set()
    for p in prefixes:
        hit = next((c for c in reg["changes"] if c["kind"] == "prefix_addition" and c["change_reference"] not in used
                    and _prefix_semantic_matches(p, c["semantic"])), None)
        if hit:
            used.add(hit["change_reference"])
            found.append({"change_reference": hit["change_reference"], "id": p["id"], "prefix": p["prefix"]})
        else:
            keep.append(p)
    return keep, sorted(found, key=lambda x: x["prefix"])


def snapshots(L):
    legacy = _legacy_snapshots(L)
    legacy_display_reverted = _legacy_snapshots({**L, "cables": strip_asset_display(L["cables"])})
    sims = sim_device_ids(L)
    brown = [d for d in L["devices"] if not E.cfv(d, "brick_id")]
    brown_ids = {d["id"] for d in brown}
    brk = E.network_devices(L)
    brk_ids = {d["id"] for d in brk}
    ops = E.operational_devices(L)
    ops_ids = {d["id"] for d in ops}
    cisco_dell = {t["id"] for t in L["dtypes"] if t["manufacturer"]["slug"] in ("cisco", "dell-technologies")}
    cmp_ = lambda items, ids: sorted((x["id"], x["name"], x["last_updated"], E.oid(x.get("cable"))) for x in items if x["device"]["id"] in ids)  # noqa: E731
    brownfield = {
        "devices": sorted((d["id"], d["name"], d["last_updated"], E.oid(d.get("primary_ip4")), E.oid(d.get("rack")), d.get("position"))
                          for d in brown),
        "interfaces": cmp_(L["interfaces"], brown_ids), "console_ports": cmp_(L["console_ports"], brown_ids),
        "power_ports": cmp_(L["power_ports"], brown_ids),
        "ips": sorted((ip["id"], ip["address"], ip["last_updated"]) for ip in L["ips"]
                      if ip.get("assigned_object") and ip["assigned_object"].get("device", {}).get("id") in brown_ids),
    }
    fabric_cables = [c for c in L["cables"] if all(t["object_type"] == "dcim.interface" and str((t.get("object") or {}).get("name", "")).startswith("Ethernet")
                                                   for t in (c.get("a_terminations") or []) + (c.get("b_terminations") or []))]
    cf_hash = lambda d: sha({k: v for k, v in (d.get("custom_fields") or {}).items() if k not in OPERATIONAL_CF})  # noqa: E731
    baseline_prefixes, authorised = split_authorised_prefixes(L["prefixes"])
    protected = {
        "fabric_cables": sorted((c["id"], c.get("label"), c["last_updated"], (c.get("type") or ""), term_id(c["a_terminations"]), term_id(c["b_terminations"])) for c in fabric_cables),
        "brk_non_mgmt_interfaces": sorted((i["id"], i["name"], i["last_updated"], E.oid(i.get("cable"))) for i in L["interfaces"]
                                          if i["device"]["id"] in brk_ids and i["name"] != "mgmt0"),
        "brk_devices_identity": sorted((d["id"], d["name"], E.oid(d["role"]), E.oid(d["device_type"]), E.oid(d.get("platform")),
                                        E.oid(d.get("rack")), d.get("position"), cf_hash(d),
                                        sorted(t["slug"] for t in d["tags"]), E.oid(d.get("owner")), d["status"]["value"])
                                       for d in brk),
        "underlay_and_loopback_ips": sorted((ip["id"], ip["address"], ip["last_updated"], ip.get("assigned_object_id")) for ip in L["ips"] if ip.get("vrf")),
        "asns": sorted((a["id"], a["asn"], a["last_updated"]) for a in L["asns"]),
        "config_contexts": sorted((c["id"], c["last_updated"], sha(c["data"])) for c in L["config_contexts"]),
        "prefixes_semantic": sorted((p["id"], p["prefix"], E.oid(p.get("vrf")), E.val(p.get("status")), E.oid(p.get("role")),
                                     p.get("scope_type"), p.get("scope_id"), p.get("is_pool"), p.get("mark_utilized"), E.oid(p.get("tenant")))
                                    for p in baseline_prefixes),
        "vlans": sorted((v["id"], v["last_updated"]) for v in L["vlans"]),
        "ip_ranges": sorted((r["id"], r["last_updated"]) for r in L["ranges"]),
        "cisco_dell_device_types": sorted((t["id"], t["last_updated"]) for t in L["dtypes"] if t["id"] in cisco_dell),
        "cisco_dell_templates": sorted((k, x["id"], x["last_updated"]) for k in ("if_tpl", "cp_tpl", "pp_tpl", "csp_tpl", "po_tpl")
                                       for x in L[k] if E.oid(x.get("device_type")) in cisco_dell),
        "oob_console_cables": sorted((c["id"], c.get("label"), c["last_updated"], term_id(c["a_terminations"]), term_id(c["b_terminations"]))
                                     for c in L["cables"] if str(c.get("label") or "").startswith(("BRK-B01-OOB-", "BRK-B01-CON-"))),
        "oob_ips": sorted((ip["id"], ip["address"], ip["last_updated"], ip.get("assigned_object_id")) for ip in L["ips"]
                          if E.in_oob(ip) and ip_device_id(ip) not in sims),
        "primary_ip4": sorted((d["name"], E.oid(d.get("primary_ip4"))) for d in ops),
        # NEW in 18D: 18C-3 power and 18C-5 cooling results are protected as well
        "power_topology": sorted([("cable", c["id"], c.get("label"), c["last_updated"], term_id(c["a_terminations"]), term_id(c["b_terminations"]))
                                  for c in L["cables"] if str(c.get("label") or "").startswith("BRK-B01-PWR-")]
                                 + [("psu", p["id"], p["name"], E.oid(p.get("cable"))) for p in L["power_ports"] if p["device"]["id"] in ops_ids]
                                 + [("feed", f["id"], f["name"], f["last_updated"]) for f in L["power_feeds"]]
                                 + [("panel", p["id"], p["name"], p["last_updated"]) for p in L["power_panels"]]),
        "cooling_topology": sorted([("source", c["id"], c["name"], c["last_updated"]) for c in L["cooling_sources"]]
                                   + [("feed", f["id"], f["name"], f["last_updated"], E.oid(f.get("rack"))) for f in L["cooling_feeds"]]
                                   + [("device", d["id"], E.val(d.get("cooling_method"))) for d in ops]),
    }
    pre_ips = sorted((ip["id"], ip["address"], ip["last_updated"]) for ip in L["ips"] if ip_device_id(ip) not in sims)
    return {"brownfield_sha256": sha(brownfield), "protected_sha256": sha(protected),
            "protected_component_sha256": {k: sha(v)[:16] for k, v in protected.items()},
            "brownfield_counts": {k: len(v) for k, v in brownfield.items()},
            "protected_counts": {k: len(v) for k, v in protected.items()},
            "preexisting_ips_sha256": sha(pre_ips), "preexisting_ip_count": len(pre_ips),
            "simulated_asset_ips": sorted(ip["address"] for ip in L["ips"] if ip_device_id(ip) in sims),
            "legacy_18c_protected_sha256": legacy["protected_sha256"],
            "legacy_18c_protected_component_sha256": legacy["protected_component_sha256"],
            "legacy_18c_protected_component_sha256_display_reverted": legacy_display_reverted["protected_component_sha256"],
            "protected_definition": "18D-r2 (see stage18d_engine.py docstring)",
            "authorised_baseline_additions": authorised,
            "prefixes_semantic_raw_sha256": sha(sorted((p["id"], p["prefix"], E.oid(p.get("vrf")), E.val(p.get("status")),
                                                        E.oid(p.get("role")), p.get("scope_type"), p.get("scope_id"), p.get("is_pool"),
                                                        p.get("mark_utilized"), E.oid(p.get("tenant"))) for p in L["prefixes"]))[:16]}


def inv_ok(b, a):
    return {
        "t01_t10": E.t_ok(a) and b["canonical_address_set_sha256"] == a["canonical_address_set_sha256"] and b["canonical_count"] == a["canonical_count"],
        "no_deletes": b["changelog_deletes"] == a["changelog_deletes"],
        "preexisting_ips_unchanged": b["preexisting_ips_sha256"] == a["preexisting_ips_sha256"],
        "brownfield_unchanged": b["brownfield_sha256"] == a["brownfield_sha256"],
        "protected_unchanged": b["protected_sha256"] == a["protected_sha256"],
        **_baseline_check(a),
    }


def _baseline_check(a):
    """When the immutable 18D-r2 baseline exists, the protected state after every run must equal it exactly."""
    files = sorted((PROJECT / "07-testing/raw/stage18d").glob("18d-r2-baseline-*.json"))
    if len(files) != 1:
        return {}
    b2 = json.loads(files[0].read_text(encoding="utf-8"))
    return {"protected_equals_r2_baseline": a["protected_sha256"] == b2["protected_sha256"]}


E.snapshots = snapshots           # E.invariants() resolves these names at call time
E.inv_ok = inv_ok


# ===================================================================== mode-aware, fail-closed result (18D evidence semantics)
MODES = ("precheck", "plan", "canary", "apply", "verify", "idempotency")


def full_scope(checks):
    """(expected, current) from a validator's explicit `scope` block, or (None, None)."""
    sc = checks.get("scope") or {}
    return sc.get("expected"), sc.get("current")


def compute_result(mode, *, invariants_ok, plan_ok=True, planned=0, executed_writes=0, failed_writes=0, remaining=0,
                   blocked=0, canary_target_valid=False, canary_postconditions=True, full_scope_pass=False):
    """Pure function: the ONLY place a Stage 18D run result is decided. Never PASS because HTTP calls succeeded.

      plan         PLANNED  if plan generated and invariants hold (else FAIL)
      canary       PASS     iff canary target converged + canary postconditions + invariants (full scope NOT required)
      apply        PASS     iff all intended scope converged (nothing remaining/failed/blocked) + FULL-SCOPE validation + invariants
      verify       PASS     iff zero corrective writes required + FULL-SCOPE validation + invariants
      idempotency  PASS     iff planned writes = 0 AND executed writes = 0 AND FULL-SCOPE validation + invariants
    """
    if mode == "plan":
        return "PLANNED" if (plan_ok and invariants_ok and not blocked) else ("PLANNED-WITH-BLOCKS" if plan_ok and invariants_ok else "FAIL")
    if not invariants_ok or failed_writes or blocked:
        return "FAIL"
    if mode == "canary":
        return "PASS" if (canary_target_valid and canary_postconditions and not remaining) else "FAIL"
    if mode == "apply":
        return "PASS" if (not remaining and full_scope_pass) else "FAIL"
    if mode == "verify":
        return "PASS" if (planned == 0 and executed_writes == 0 and not remaining and full_scope_pass) else "FAIL"
    if mode == "idempotency":
        return "PASS" if (planned == 0 and executed_writes == 0 and full_scope_pass) else "FAIL"
    return "FAIL"


def validation_block(mode, checks, canary_target_valid=None):
    exp, cur = full_scope(checks)
    blk = {"full_scope_expected": exp, "full_scope_current": cur, "full_scope_pass": bool(checks.get("pass")),
           "full_scope_pass_required_in_this_mode": mode in ("apply", "verify", "idempotency")}
    if mode == "canary":
        blk.update(canary_target_valid=bool(canary_target_valid), canary_pass=bool(canary_target_valid))
    return blk


class Stage(E.Stage):
    """Stage 18D runner. Same write path as stage18c_engine.Stage (execute_op read-back, 1 attempt, journal on convergence),
    with mode-aware fail-closed results (compute_result) and explicit validation scope in every evidence file."""

    def journal(self, otype, obj_id, chg, sub, op, evidence_name):
        if otype not in JOURNAL_TYPES:
            return None
        text = (f"[{chg}] Stage {self.name} {sub} {op['kind']}: {op['reason']}. Fields: {', '.join(sorted(op['payload']))}. "
                f"Actor: {self.actor} (shared API identity). Evidence: 07-testing/raw/{STAGE_DIR['name']}/{evidence_name}")
        return E.write("POST", "extras/journal-entries/", {"assigned_object_type": otype, "assigned_object_id": obj_id,
                                                          "kind": "info", "comments": text})["id"]

    def finish(self, name, payload):
        common.refuse_existing(E.EVID / f"{name}.json", E.LOGS / f"{name}.txt")
        common.write_json(E.EVID / f"{name}.json", payload)
        E.out(f"Evidence: 07-testing/raw/{STAGE_DIR['name']}/{name}.json")
        E.LOGS.mkdir(parents=True, exist_ok=True)
        (E.LOGS / f"{name}.txt").write_text("\n".join(E.LOGBUF) + "\n", encoding="utf-8")

    def gate(self, sub, mode):
        if mode in ("canary", "apply"):
            prev = self.order[self.order.index(sub) - 1]
            need = "precheck" if prev == "P" else "verify"
            if self.latest(prev, need) != "PASS":
                sys.exit(f"GATE: {prev} has no PASS {need} evidence")
        if mode == "apply" and self.latest(sub, "canary") != "PASS":
            sys.exit(f"GATE: {sub} has no PASS canary evidence")
        if mode == "idempotency" and self.latest(sub, "verify") != "PASS":
            sys.exit(f"GATE: {sub} has no PASS verify evidence")

    def main(self):
        import argparse
        from datetime import datetime, timezone
        ap = argparse.ArgumentParser()
        ap.add_argument("--substage", required=True, choices=self.order)
        ap.add_argument("--mode", required=True, choices=MODES)
        a = ap.parse_args()
        sub, mode = a.substage, a.mode
        if (sub == "P") != (mode == "precheck"):
            sys.exit("precheck mode only with --substage P")
        E.EVID.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        name = f"{self.prefix}-{sub}-{mode}-{stamp}"
        out = E.out
        out("=" * 100)
        out(f"Stage {self.name} | substage={sub} | mode={mode} | {stamp} | change reference {self.change_references.get(sub, '-')}")
        out("=" * 100)
        L = E.load()
        inv_before = E.invariants(L)
        out("Invariants before:", json.dumps({k: v for k, v in inv_before.items() if not k.endswith("_counts")}))
        if mode == "precheck":
            R = self.precheck(L)
            for k, v in R["checks"].items():
                out(f"  {'PASS' if v else 'FAIL'}  {k}")
            out("Facts:", json.dumps(R["facts"], indent=1, default=str))
            result = "PASS" if (R["pass"] and E.t_ok(inv_before)) else "FAIL"
            out(f"RESULT: {result}")
            self.finish(name, {"stage": self.name, "substage": sub, "mode": mode, "timestamp_utc": stamp, "result": result,
                               "validation_scope": "PRECHECK", "precheck": R, "invariants": inv_before})
            sys.exit(0 if result == "PASS" else 1)
        if not E.t_ok(inv_before):
            sys.exit("PRECHECK FAILED: T01-T10 invariants do not hold")
        self.gate(sub, mode)
        chg = self.change_references[sub]
        plan = self.plans[sub](L)
        first = {"operations": plan.ops, "blocked": plan.blocked}
        executed, deferred, suppressed = [], [], []
        if mode == "idempotency" and (plan.ops or plan.blocked):
            out(f"  IDEMPOTENCY: plan is not empty ({len(plan.ops)} ops, {len(plan.blocked)} blocked) - nothing written")
        if mode in ("canary", "apply"):
            if plan.blocked:
                for b in plan.blocked:
                    out(f"  BLOCKED {b['target']} {b['field']}: {b['why']} (current={b['current']}, desired={b['desired']})")
                sys.exit("STOP: blocked operations present - nothing written")
            attempts, stop = {}, False
            for _ in range(8):
                todo = [op for op in plan.ops if mode == "apply" or self.in_canary(sub, op)]
                fresh = []
                for op in todo:
                    key = (op["kind"], op["endpoint"], op["target"])
                    if attempts.get(key, 0) >= E.MAX_ATTEMPTS_PER_TARGET_ACTION:
                        if key not in {tuple(x["key"]) for x in suppressed}:
                            suppressed.append({"key": list(key), "why": "re-planned after its single attempt - automatic retry suppressed"})
                    else:
                        fresh.append(op)
                ready = [op for op in fresh if not E.unresolved(op["payload"])]
                if not ready:
                    deferred = [op for op in fresh if E.unresolved(op["payload"])]
                    break
                for op in ready:
                    key = (op["kind"], op["endpoint"], op["target"])
                    attempts[key] = attempts.get(key, 0) + 1
                    rec = E.execute_op(op)
                    otype = E.OBJ_TYPE.get(op["endpoint"].rstrip("/"))
                    rec["object_type"] = otype
                    rec["journal_entry"] = (self.journal(otype, rec["object_id"], chg, sub, op, f"{name}.json")
                                            if rec["outcome"] == E.HTTP_SUCCESS_AND_CONVERGED else None)
                    executed.append(rec)
                    out(f"  {op['kind'].upper():<6} {op['target']:<52} {rec['outcome']:<30} {json.dumps(op['payload'], default=str)[:80]}")
                    if rec["outcome"] not in (E.HTTP_SUCCESS_AND_CONVERGED, E.ALREADY_DESIRED_STATE):
                        out(f"         -> {rec.get('status', rec['outcome'])}: HTTP {rec.get('http_status')} "
                            f"{json.dumps(rec.get('non_converged_fields') or rec.get('http_response'), default=str)[:300]}")
                    if rec["outcome"] == E.HTTP_FAILURE:
                        stop = True
                        break
                if stop:
                    break
                L = E.load()
                plan = self.plans[sub](L)
                if plan.blocked:
                    break
        elif mode == "plan":
            for op in plan.ops:
                tag = "CANARY" if self.in_canary(sub, op) else "      "
                out(f"  {tag} {op['kind'].upper():<6} {op['target']:<52} {json.dumps(op['payload'], default=str)[:110]}")
        L = E.load()
        checks = self.validate(sub, L) if mode != "plan" else {}
        ctv = self.canary_check(sub, L) if mode == "canary" else None
        inv_after = E.invariants(L)
        ok = E.inv_ok(inv_before, inv_after)
        remaining = self.plans[sub](L)
        outcomes = {}
        for e in executed:
            outcomes[e["outcome"]] = outcomes.get(e["outcome"], 0) + 1
        outcomes[E.BLOCKED_BY_POLICY] = len(remaining.blocked)
        failed_writes = [e for e in executed if e["outcome"] in (E.HTTP_FAILURE, E.HTTP_SUCCESS_BUT_NOT_CONVERGED)]
        writes = [e for e in executed if e["outcome"] != E.ALREADY_DESIRED_STATE]
        left = [op for op in remaining.ops if mode in ("apply", "verify", "plan", "idempotency") or self.in_canary(sub, op)]
        vb = validation_block(mode, checks, ctv) if mode != "plan" else {}
        result = compute_result(mode, invariants_ok=all(ok.values()), planned=len(first["operations"]), executed_writes=len(writes),
                                failed_writes=len(failed_writes), remaining=len(left), blocked=len(remaining.blocked),
                                canary_target_valid=bool(ctv), full_scope_pass=bool(checks.get("pass")))
        scope = {"plan": "PLAN", "canary": "CANARY", "apply": "FULL_SCOPE", "verify": "FULL_SCOPE", "idempotency": "FULL_SCOPE+IDEMPOTENCY"}[mode]
        for c in remaining.constraints:
            out(f"  CONSTRAINT {c['target']} {c['field']}: {c['classification']} - {c['why']}")
        out(f"Operations planned={len(first['operations'])} executed={len(writes)} remaining={len(left)} "
            f"blocked={len(remaining.blocked)} deferred={len(deferred)} non_converged={len(failed_writes)} "
            f"retry_suppressed={len(suppressed)}")
        out("Outcomes         :", json.dumps(outcomes))
        out("Invariant checks :", json.dumps(ok))
        if mode != "plan":
            exp, cur = vb["full_scope_expected"], vb["full_scope_current"]
            if mode == "canary":
                out(f"Validation scope : CANARY - canary target valid={vb['canary_target_valid']}; full scope {cur}/{exp} "
                    f"(full-scope pass={vb['full_scope_pass']}, NOT required in canary mode)")
            else:
                out(f"Validation scope : {scope} - full scope {cur}/{exp}, full-scope pass={vb['full_scope_pass']} (REQUIRED)")
            out("Validation detail:", json.dumps({k: v for k, v in checks.items() if k not in ("detail", "pass", "scope")}, default=str)[:2500])
        out(f"RESULT: {result}  [{scope}]")
        self.finish(name, {
            "stage": self.name, "substage": sub, "mode": mode, "change_reference": chg, "timestamp_utc": stamp, "result": result,
            "validation_scope": scope, "validation": vb, "result_rule": compute_result.__doc__.strip(),
            "plan": first, "executed": executed, "remaining_operations": left, "blocked": remaining.blocked,
            "outcomes": outcomes, "constraints": remaining.constraints, "retry_suppressed": suppressed,
            "max_attempts_per_target_action": E.MAX_ATTEMPTS_PER_TARGET_ACTION,
            "invariants_before": inv_before, "invariants_after": inv_after, "invariant_checks": ok,
            "validation_detail": checks, "canary_targets": sorted(self.canary[sub]),
            "protected_baseline": BASELINE_REF,
        })
        sys.exit(0 if result in ("PASS", "PLANNED") else 1)


def ensure_choice_set(P, L, name, choices, description, target_prefix="extras.customfieldchoiceset"):
    cs = next((c for c in L["choice_sets"] if c["name"] == name), None)
    want = [list(x) for x in choices]
    if cs is None:
        P.create("extras/custom-field-choice-sets/", f"{target_prefix}:{name}",
                 {"name": name, "extra_choices": want, "description": description}, f"choice set {name}", True)
    elif [list(x) for x in cs["extra_choices"]] != want:
        P.block(f"{target_prefix}:{name}", "extra_choices", cs["extra_choices"], want, "choice set exists with different choices")
    return cs


def ensure_custom_field(P, L, name, spec):
    cf = next((c for c in L["custom_fields"] if c["name"] == name), None)
    if cf is None:
        payload = {"name": name, "label": spec["label"], "type": spec["type"], "object_types": spec["object_types"],
                   "description": spec["description"], "required": False, "group_name": spec.get("group", "")}
        if spec.get("choice_set"):
            payload["choice_set"] = E.idref(L, "choice_set", spec["choice_set"])
        if spec.get("validation_regex"):
            payload["validation_regex"] = spec["validation_regex"]
        P.create("extras/custom-fields/", f"extras.customfield:{name}", payload, f"custom field {name}", True)
        return
    if E.val(cf["type"]) != spec["type"]:
        P.block(f"extras.customfield:{name}", "type", E.val(cf["type"]), spec["type"], "custom field exists with another type")
    missing = [x for x in spec["object_types"] if x not in cf["object_types"]]
    if missing:
        P.update("extras/custom-fields/", cf, f"extras.customfield:{name}", {"object_types": sorted(set(cf["object_types"]) | set(missing))},
                 f"additive object-type extension {missing}", {"object_types": cf["object_types"]}, definitional=True)


_base_load = E.load


def load():
    L = _base_load()
    L["id"]["choice_set"] = {c["name"]: c["id"] for c in L["choice_sets"]}
    L["id"]["inventory_role"] = {r["slug"]: r["id"] for r in L["inventory_roles"]}
    return L


E.load = load                     # Stage.main() resolves load() at call time



# ===================================================================== immutable 18D-r2 protected baseline
BASELINE_GLOB = "18d-r2-baseline-*.json"
BASELINE_REF = {"artifact": None}


def baseline_r2():
    """Load THE explicit immutable 18D-r2 baseline artifact (07-testing/raw/stage18d/18d-r2-baseline-<UTC>.json).
    Exactly one may exist; zero or several is an error - the baseline never moves forward silently.
    Returns (component_hashes, protected_sha256, artifact_name)."""
    files = sorted((PROJECT / "07-testing/raw/stage18d").glob(BASELINE_GLOB))
    if len(files) != 1:
        raise RuntimeError(f"18D-r2 baseline: expected exactly 1 artifact {BASELINE_GLOB}, found {len(files)}")
    j = json.loads(files[0].read_text(encoding="utf-8"))
    BASELINE_REF["artifact"] = files[0].name
    return j["protected_component_sha256"], j["protected_sha256"], files[0].name
