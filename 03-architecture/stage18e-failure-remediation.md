# Stage 18E — Failure, break/fix, replacement and return-to-service workflows (SIMULATED)

Status: **CLOSED — final read-only validation PASS 53/53** (`07-testing/raw/stage18e/18de-final-validation-20261205T111804Z.json`,
processed: `07-testing/processed/stage18e-failure-validation.json`).
Pre-condition enforced by code: `64-stage18e-failure-workflows.py --mode apply` refuses to run without a PASS Stage 18D final
read-only validation (`18d-final-validation-*.json`); media/network/psu also require a PASS verify of the dimm workflow canary.

Labels: monitoring input = `SIMULATED_MONITORING` (fixture `05-automation/config/stage18e-monitoring-events.json`);
remediation = `SIMULATED_REMEDIATION` (no physical action); ticketing = simulated, project-defined priority TT represented in
the operational source of truth (no ITSM). Readiness = the project's generic readiness gate. No proprietary system, internal URL,
hostname, command, workflow implementation, credential or employee identity is represented.

## 1. Workflow

```
event ingested (health failed/degraded) -> duplicate suppressed by correlation_key -> TT OPEN (readiness not_ready)
 -> TRIAGED -> ASSIGNED -> IN_PROGRESS (break/fix)
 -> [replacement scenarios] REQUESTED -> unauthorised attempt BLOCKED_BY_POLICY (0 HTTP calls) -> AUTHORIZED
    -> REPAIR_OR_REPLACEMENT (guard: authorized; new component active, original -> decommissioning, never deleted)
 -> VALIDATING -> health checks -> HEALTHY -> readiness gate -> READY -> RETURN_TO_SERVICE -> RESOLVED -> CLOSED
```

Every transition is compare-and-set (expected FROM values re-read from NetBox before writing), read back after writing, and
recorded as one journal entry `[TT-id] step NN`. `lifecycle_state` and `commissioning_state` are never written.

## 2. Scenarios and evidence

| Scenario | Asset / component | TT / priority | Replacement | apply | verify | idempotency |
|---|---|---|---|---|---|---|
| DIMM | `dub-b01-r03-sim-cmp-01` (SIMULATED compute) / DIMM-A1 | TT-18E-0001 / p2 | RPL-18E-0001: DIMM-A1 → DIMM-A1-R1 | `18e-dimm-apply-20261205T104751Z` (31 writes) | PASS, 0 writes | PASS, 0 writes |
| Storage media | `dub-b01-r04-sim-sto-01` (SIMULATED storage) / DISK-02 (physical media only; no SAN/VM model) | TT-18E-0002 / p2 | RPL-18E-0002: DISK-02 → DISK-02-R1 | `18e-media-apply-20261205T105245Z` (31 writes) | PASS | PASS |
| Network | `dub-b01-r03-tor-a` / Ethernet1/49 (link BRK-B01-A-01 → spine-a Ethernet1/1) | TT-18E-0003 / p1 | none (monitoring state only) | `18e-network-apply-20261205T105730Z` (23 writes) | PASS | PASS |
| PSU | `dub-b01-r02-cs-b` / PSU1 (A-side) | TT-18E-0004 / p2 | none (input restored) | `18e-psu-apply-20261205T110222Z` (23 writes) | PASS | PASS |

Health checks before RETURN_TO_SERVICE (recorded in step 12):

* DIMM / media: clear event healthy, replacement component active, failed component retained and not active.
* Network: clear event healthy, interface → cable → peer unchanged, fabric/routing model unchanged (no cabling, BGP intent, ASN,
  /31, loopback, rendered configuration or fabric change).
* PSU: at failure the device remained serviceable via PSU2 → feed B (`serviceable_via_psu_b=true`, checked before any write);
  health degraded and readiness not_ready while A/B redundancy was lost; after the simulated restoration PSU1 → feed A and PSU2 →
  feed B were re-validated and the power topology equals the immutable r2 baseline. The Power A/B topology was not modified.

## 3. Policy proofs

* **Unauthorised replacement:** in DIMM and media the replacement was attempted before authorisation and stopped with
  `BLOCKED_BY_POLICY` and **0 HTTP calls**; the REPAIR_OR_REPLACEMENT step carries the `authorized` guard.
* **No deletion:** originals DIMM-A1 and DISK-02 remain as `decommissioning`; change-log delete count stays 291.
* **De-duplication:** EVT-18E-0002 (same correlation key as EVT-18E-0001) produced no second ticket (`DEDUPLICATED`).
* **Return to service:** only after health checks PASS and readiness gate READY; final state of all 4 assets:
  health healthy, readiness ready, TT closed.

## 4. The 13 operational questions (example: DIMM, from the processed validation)

| Question | Answer from the source of truth |
|---|---|
| What failed? | memory_ecc_uncorrectable on DIMM-A1 (SIMULATED_MONITORING) |
| Where is it? | Dublin Private Data Centre / DUB-B01-R03 U20 / dub-b01-r03-sim-cmp-01 |
| Who owns it? | DCO Operations (criticality medium, tier_2) |
| What service/fabric is affected? | BRK-B01 hypervisor service tier tier_2 (fabric not applicable); component role Memory Module |
| Management IP? | 10.10.10.40/24 on bmc0 via dub-b01-r01-oob-sw-a Gi1/0/20 |
| Console? | N/A (console not required for this asset class) |
| Power? | PSU1 → r03 PDU-A / FEED-A (a); PSU2 → r03 PDU-B / FEED-B (b) |
| Ticket? | TT-18E-0001, p2, closed, 14 journal transitions |
| Health? | healthy |
| Replacement authorised? | yes — RPL-18E-0001 |
| Remediation occurred? | yes — SIMULATED_REMEDIATION |
| Validation passed? | yes — health checks step 12, clear event EVT-18E-0003 |
| Can it return to service? | yes — readiness gate ready, no reasons |

All 4 scenarios are answered in `stage18e-failure-validation.json` (`questions_at_failure` and `questions_now`).

## 5. Invariants at 18E close

T01–T10 120-address set unchanged; brownfield unchanged; protected set equals the r2 baseline
(`18d-r2-baseline-20261205T101559Z.json`); 18C legacy component hashes unchanged (fabric cables, ASNs, underlay/loopback /31 and /32,
config contexts, Cisco/Dell types and templates, OOB/console cables); power and cooling topology unchanged; deletes 291; no
device configuration push.

## 6. Post-18E correction recorded

Audit 52 showed DCIM 3 → 2 because the two SIMULATED assets created in D2 had an owner but no contact assignment (45/47).
D2 was extended with the same contact convention as the other DCO-owned devices (DCO Operations Desk / Operational Owner /
primary) and re-run. The first canary (`18d-D2-canary-20261205T111108Z`) **FAILED** because the D2 validator required the
exact original component list, while 18E had legitimately added DIMM-A1-R1 / DISK-02-R1; it is kept as evidence. The validator
now requires every original component and allows only `<original>-R<n>` replacement components (tested in
`test_stage18d_semantics.py`). D2 canary/apply/verify/idempotency then PASSED, and both final validations were re-run (PASS).

## 7. Limitations

Fixture-driven events (no live monitoring); simulated TT (no ITSM); workflows run on demand, not event-driven; single shared API
identity; remediation is simulated; test assets are simulated; NetBox is not a monitoring or ITSM platform.
