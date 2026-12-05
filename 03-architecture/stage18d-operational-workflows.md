# Stage 18D — Operational foundation: prefix governance, asset identity, health, simulated monitoring, ticketing and readiness gate

Status: **CLOSED — final read-only validation PASS 35/35** (`07-testing/raw/stage18d/18d-final-validation-20261205T104555Z.json`, the
gate for 18E; re-run PASS 35/35 after the D2 contact correction: `18d-final-validation-20261205T111719Z.json`).
Scope: the 20 BRK-B01 operational devices (spines, ToRs, OOB switches, console servers) + 2 SIMULATED test assets = **22 devices**.
Everything below is a research simulation in a single NetBox 4.7.1 instance. Generic terms are used throughout:
*operational source of truth*, *readiness gate*, *break/fix workflow*, *return-to-service workflow*,
*automated network troubleshooting workflow*. No proprietary system, internal URL, hostname, command, workflow implementation,
credential or employee identity is represented.

## 1. Sub-stages and evidence

| Sub-stage | Script | Purpose | apply | verify | idempotency |
|---|---|---|---|---|---|
| D0 | `61-stage18d0-prefix-governance.py` | P0 "prefix ownership / tenant / environment": `environment=simulated_lab` on all prefixes (choice set *Deployment Environment*); tenancy judged NOT REQUIRED (single administrative domain), no tenant created | PASS | PASS | PASS (`18d0-D0-idempotency-20261205T103951Z`) |
| D1 | `62-stage18d-operational-foundation.py --substage D1` | schema: choice sets Health/Readiness/TT State/TT Priority/Replacement/Asset Identity Source, 7 custom fields, tag `simulated-test-asset`, inventory roles | PASS | PASS | PASS (`…D1-idempotency-20261205T104052Z`) |
| D2 | `… --substage D2` | 2 SIMULATED assets (compute R03 U20, storage R04 U20) with BMC IP, OOB + dual A/B power cabling, DIMM/disk inventory items; contact assignment added post-18E (see 18E doc §6) | PASS | PASS | PASS (latest D2 run after the contact correction) |
| D3 | `… --substage D3` | asset identity: native `asset_tag` = `SIM-AT-BRK-B01-nnnn`, `asset_identity_source=simulated`, `serial` left EMPTY (never faked) | PASS (`…D3-apply-20261205T101906Z`) | PASS | PASS (`…D3-idempotency-20261205T102110Z`) |
| D4 | `… --substage D4` | health baseline: `health_state=healthy`, `replacement_state=none`, `replacement_authorized=false`, no TT | PASS (`…D4-apply-20261205T102456Z`, 5 writes) | PASS | PASS (`…D4-idempotency-20261205T102728Z`) |
| G | `63-stage18d-readiness-gate.py` | readiness gate — the ONLY writer of `readiness_state` | PASS (21 writes) | PASS | PASS (`18d5-G-idempotency-20261205T103704Z`) |

Audit 52 after D0: **open P0 = []**.

## 2. Concept separation

| Field | Meaning | Written by |
|---|---|---|
| `lifecycle_state` | asset lifecycle | unchanged by 18D/18E |
| `commissioning_state` | deployment state | unchanged by 18D/18E |
| `health_state` | operational condition HEALTHY/DEGRADED/FAILED/UNDER_REPAIR/VALIDATING/READY | D4 baseline, 18E workflows |
| `readiness_state` | readiness gate result | readiness gate (63) and the gate step of the 18E return-to-service workflow |

## 3. Simulated monitoring and ticket model

* Event fixture `05-automation/config/stage18e-monitoring-events.json`: fields event_id, timestamp, device, component, event_type,
  severity, observed_state, source (`SIMULATED_MONITORING`), correlation_key. No live telemetry.
* Ticketing is a **simulated, project-defined J5-style priority TT represented in the source of truth** (device custom fields
  `incident_ticket`, `tt_state`, `tt_priority` + one journal entry per transition). States OPEN → TRIAGED → ASSIGNED → IN_PROGRESS →
  VALIDATING → RESOLVED → CLOSED. Priority = severity × criticality matrix (`config/stage18d-operational.yaml`). It is not an ITSM.

## 4. Readiness gate (generic, Morpheus-style concept, project-defined)

Applicability-aware checks per device: asset_identity_known, ownership_known, lifecycle_valid, health_healthy, no_open_critical_tt,
management_modelled, management_path, console_path (only where console is required — not forced on simulated assets),
power_a_b (dual A/B devices), physical_validation (18C-4 result, or rack/U + 2 cooling feeds for simulated assets),
network_metadata_intact (spine/ToR ASN + loopback), **protected_routing_fabric_intact** (protected set vs the immutable r2 baseline).
Result: 22/22 READY; not-applicable checks are recorded per device in `stage18d-operational-validation.json`.

## 5. Evidence semantics correction (CANARY vs FULL SCOPE)

**Inconsistency.** The rerun canary `18d-D3-canary-20261205T100139Z` printed `RESULT PASS` next to a validation block with
`"pass": false`. The canary validated a single target, while the validator's bare `pass` meant *full scope* (1/22) — two different
questions in one field.

**Fix** (`stage18d_engine.compute_result`, `validation_block`):

* evidence carries `validation_scope` (PLAN / CANARY / FULL_SCOPE / FULL_SCOPE+IDEMPOTENCY) and `validation` =
  {canary_target_valid, canary_pass, full_scope_expected, full_scope_current, full_scope_pass,
  full_scope_pass_required_in_this_mode} and the rule applied (`result_rule`);
* mode-aware, fail-closed result: PLAN → PLANNED; CANARY → PASS iff target converged + canary postconditions + invariants;
  APPLY → PASS iff all scope converged + full validation + invariants; VERIFY → PASS iff 0 corrective writes + full validation +
  invariants; IDEMPOTENCY → PASS iff planned 0 + executed 0 + valid state (never writes);
* any protected invariant false, failed write or block → FAIL in every mutating mode.

Offline regression tests: `05-automation/test_stage18d_semantics.py` (canary 1/22 → PASS, apply 1/22 → FAIL, verify 21/22 → FAIL,
apply 22/22 → PASS, invariant false → FAIL in canary/apply/verify/idempotency).

The earlier evidence (`18d-D3-*-100139Z/100305Z/100438Z`, `18d-D4-*-1005xx..101055Z`) is **kept unmodified**; D3, D4 and G were
re-run with the new semantics and the latest evidence is what the final validation reads.

## 6. 18D-r2 protected invariant (false positive and fix)

The first D3 canary `18d-D3-canary-20261205T095752Z` **FAILED** (`protected_unchanged=false`; components `oob_console_cables` and
`power_topology` moved). Cause: NetBox renders a device's `display` as `name (asset_tag)`, and that string is nested inside cable
termination objects, so writing the synthetic asset tag changed the JSON of the protected cables without any topology change.
Proof: reverting the display suffix restores the 18C hash `540d6867f616b6f2`; the change log shows no cable change.
The failed evidence is preserved.

**r2 definition:** cable terminations are hashed by identity (`object_type`, `object_id`) — never by rendered display text.
Tests (`test_stage18d_semantics.py`) prove that re-termination, endpoint type change, cable deletion, prohibited protected-cable
creation, protected label change, fabric cable edit, OOB and console termination change all still FAIL the invariant, and a
display-only change does not.

**Immutable baseline:** `07-testing/raw/stage18d/18d-r2-baseline-20261205T101559Z.json` (created 2026-12-05T10:15:59Z,
baseline state 2026-12-05T10:01:39Z = `invariants_before` of `18d-D3-canary-20261205T100139Z`).
It is after D1 and D2 verify PASS and before D3 scope population, D4, any readiness write and any 18E evidence; the only
intervening change (cs-a asset tag + journal) is not an r2 input (re-derivation equal). It cannot drift:
`stage18d_engine.baseline_r2()` loads exactly one artifact and raises on 0 or >1; the generator refuses to run if one exists;
raw evidence is write-once (`refuse_existing`); every run since records `protected_equals_r2_baseline=true`.

## 7. Invariants at 18D close

T01–T10 canonical 120-address set unchanged; brownfield unchanged; protected set equals the r2 baseline; pre-existing IPs unchanged;
change-log deletes 291 (unchanged); 18C legacy hashes (fabric cables, underlay/loopback IPs, ASNs, config contexts, Cisco/Dell types
and templates, OOB/console cables, primary IPs, VLANs, IP ranges) unchanged; semantic prefixes and cooling topology unchanged since the
18D-0 precheck; power topology equals the r2 baseline; no device configuration push code.

## 8. Limitations

Asset identity is synthetic (no real serials); brownfield and PDUs have no asset identity; health derives from fixtures only;
NetBox is not a monitoring or ITSM platform; single simulated environment; IP-level ownership/DNS remains P1.
