# Stage 18F — Physical media, optics, patching, DCI / cross-connect and conceptual optical transport

> **This is a simulated academic Source-of-Truth model, not a production carrier or hyperscale optical design.**
> Every object below is SIMULATED or CONCEPTUAL: no vendor SKU, serial number, real carrier, real circuit identifier, real
> wavelength, real site, internal design or live telemetry is represented. Stage 18F is the last NetBox infrastructure-expansion
> stage of the project.

Status: see §12 (final read-only validation `05-automation/68-stage18f-final-validation.py`).

## 1. Purpose and scope

Demonstrate that a NetBox-based Source of Truth can trace, with native objects and minimal metadata:

```
DEVICE -> INTERFACE -> OPTIC / MEDIA -> CONNECTOR -> PATCHING -> PHYSICAL PATH -> CIRCUIT / DCI -> REMOTE END
       -> EXPECTED NEIGHBOUR -> OPERATIONAL VALIDATION
```

Scope is bounded: two DCI paths (A primary, B secondary) between the Dublin private data centre and one SIMULATED remote site,
one patching canary, one optical validation link and one high-speed optic failure scenario.

| Artifact | Purpose |
|---|---|
| `05-automation/config/stage18f-physical-media-dci.yaml` | declarative desired state (media classes, optic classes, device types, devices, cables, circuits, paths) |
| `05-automation/config/stage18f-optical-fixtures.json` | SIMULATED optical measurements and monitoring events (fixture values) |
| `05-automation/stage18f_paths.py` | media audit, native trace summarisation, path readiness, SoT questions |
| `05-automation/66-stage18f-physical-media-dci.py` | gated reconciler: P precheck, F1 model, F2 devices, F3 patching, F4 DCI, F5 optics, G path readiness |
| `05-automation/67-stage18f-optic-failure-workflow.py` | optic failure canary (reuses the 18E transition table) |
| `05-automation/68-stage18f-final-validation.py` | strict GET/HEAD/OPTIONS final validation |
| `05-automation/66a-…`, `66b-…` | read-only recovery read-backs of two interrupted canaries (§11) |
| `05-automation/test_stage18f.py`, `test_changelog_adapter.py` | offline tests |

Every write follows DISCOVER → PLAN → PRECHECK → DRY-RUN → CANARY → APPLY → READ-BACK → VALIDATE → IDEMPOTENCY → EVIDENCE
(`stage18c_engine.execute_op` read-back postcondition, one attempt, DELETE refused, mode-aware fail-closed results).

## 2. 18F-0 precheck (read-only) — media audit of BRK-B01

Evidence `07-testing/raw/stage18f/18f-P-precheck-20261205T202158Z.json` (PASS 10/10).

| Item | Live finding |
|---|---|
| Console ports | 16, type `rj-45`, 16 cabled, cable type `cat6` (RJ45 serial console) |
| OOB interfaces | 70 `1000base-t` (mgmt0 / bmc0 / OOB switch ports), 40 cabled, all `cat6` |
| 25G interfaces | 672 `25gbase-x-sfp28`, 0 cabled (server-facing, no servers modelled) |
| 100G interfaces | 212 `100gbase-x-qsfp28`, 56 cabled = the 28 fabric links |
| Interface types | `1000base-t`, `25gbase-x-sfp28`, `100gbase-x-qsfp28`, `10gbase-x-sfpp`, `virtual` — no generic `other` |
| Cable media | `smf-os2` 28 (all fabric links), `cat6` 36, `power` 62 |
| RJ45 on production links | none |
| Speed/media mismatches | none (56/56 cabled production interfaces coherent) |
| Circuits / providers / front + rear ports / modules / device bays | 0 / 0 / 0 / 0 / 0 |
| Inventory items | 10 (18D/18E simulated DIMMs / disks) |

Assessment: the existing metadata is **coherent**. The native interface `speed` is unset and the fabric links carry no optic or
length, which is incomplete but not inaccurate; those objects are in the 18D-r2 protected set (any save changes `last_updated`),
so **nothing was corrected** (no blind cleanup).

## 3. 18F-1 physical media model

Media classes are mapped to **native NetBox enumerations** (verified against the live API choices by the final validator):

| Class | NetBox representation | Domain | Instantiated? |
|---|---|---|---|
| RJ45 copper | interface `1000base-t`, cable `cat6` | OOB management | existing 18C |
| Serial console | console port `rj-45`, cable `cat6` | console | existing 18C |
| DAC / twinax, AOC | cable `dac-passive` / `dac-active` / `aoc` | production fabric | reference rule only |
| SFP+, SFP28, QSFP+, QSFP28 | interface `10gbase-x-sfpp`, `25gbase-x-sfp28`, `40gbase-x-qsfpp`, `100gbase-x-qsfp28` | fabric / DCI client | QSFP28 on 18F routers + muxponder clients |
| 400G-class (OSFP concept) | interface `400gbase-x-osfp` | optical transport | muxponder line ports only |
| LC / MPO | front/rear port `lc` / `mpo` | patching / DWDM | patch panels, mux/demux |
| Single-mode / multimode fibre | cable `smf-os2` / `mmf-om4` | fibre | all 14 DCI cables are `smf-os2` |

Optics are **inventory items** (role *Optical Transceiver*) linked natively to their interface (`component_type dcim.interface`),
with a generic class label (`100G-LR4-CLASS`, `400G-COHERENT-DWDM-CLASS`), empty part id and serial, and
`asset_identity_source=simulated`. The only new reusable objects are 1 tag (`sim-dci`), 3 device roles, 1 inventory role,
4 SIMULATED device types (manufacturer *Simulated Infrastructure*; Cisco/Dell types untouched), 1 provider, 1 circuit type and
1 remote site — each used by a live object or a validation.

**Separation of domains:** console/OOB (copper, 18C) — production data fabric (BRK-B01, 18C-protected) — optical/DCI transport
(18F, brick_id `SIM-DCI-01`). 18F interfaces are never named `Ethernet*`, 18F devices have no power, console or OOB cabling and no
IP addresses, so no 18F object can enter the protected fabric, OOB/console, power or IPAM sets.

## 4. 18F-2 console / OOB refinement (documentation only)

**Implemented simplified model (Stage 18C, unchanged):** network device → console server (RJ45 serial, Cat6) and network device
→ OOB management switch (1000BASE-T, Cat6), two console servers and two OOB switches in two racks, management IPs in the OOB /24.

**Refinement — Dedicated Redundant Console/OOB Infrastructure Pod (conceptual).** In a larger facility the console and OOB
functions are grouped into a dedicated, redundant infrastructure pod: a pair of OOB aggregation switches and console servers per
row, each fed from both power sides, with an upstream that is independent from the production fabric, so that a fabric failure
never removes the management path. The project's 18C model already holds the essential properties (dedicated devices, A/B
separation, independence from the production fabric); the pod adds aggregation and an independent upstream, which would add
objects without proving anything new for this research artifact. **Decision: documented, no objects added.** The OOB upstream
remains FUTURE (as recorded in 18C). The 18F DCI devices deliberately have no console/OOB attachment (`console_required=false`)
to keep the protected 18C topology immutable; this is a stated limitation.

## 5. 18F-3 patching canary (front / rear ports)

Native front/rear ports **materially improve traceability**: without them a patch panel is invisible and a cable would claim to
run directly from router to transport equipment. One deterministic canary on path A only (no retrofit of fabric links):

```
sim-dci-rtr-a:qsfp28-0/0/0 -[SIM-DCI-A-PL-01 LC patch lead]-> SIM-PP-A LC-01 (front) => MPO-1 pos 1 (rear)
  -[SIM-DCI-A-BB-01 MPO-12 single-mode backbone, row to row]-> SIM-PP-B MPO-1 pos 1 (rear) => LC-01 (front)
  -[SIM-DCI-A-PL-02 LC patch lead]-> sim-otn-a:client-1
```

NetBox's native cable trace returns exactly this hop list (interface → front → rear → rear → front → interface).
Path B uses a direct inter-rack patch lead (no structured patching) — stated, not hidden.

## 6. 18F-4 / 18F-5 DCI, cross-connect and dual path

| | Path A (primary) | Path B (secondary) |
|---|---|---|
| Local router | sim-dci-rtr-a (DUB-A01-R02 U40) | sim-dci-rtr-b (DUB-A01-R02 U38) |
| Local patching | canary (§5) | direct patch lead |
| Muxponder / mux | sim-otn-a / sim-dwdm-a (DUB-A02-R01) | sim-otn-b / sim-dwdm-b |
| Channel | SIM-CH-01 (synthetic) | SIM-CH-02 (synthetic) |
| Cross-connect / demarcation A | SIM-XC-A-0001, SIM-DEMARC-A port 1 | SIM-XC-A-0002, SIM-DEMARC-B port 1 |
| Provider circuit | SIM-DCI-PRIMARY (SIM-CARRIER-A, dark fibre, simulated) | SIM-DCI-SECONDARY |
| Remote demarcation Z | SIM-XC-Z-0001 | SIM-XC-Z-0002 |
| Remote end | sim-remote-dwdm-a → sim-remote-otn-a → sim-remote-dci-rtr-a | …-b |

Native objects: Provider, Circuit Type, Circuits, Circuit Terminations (site-terminated; demarcation and cross-connect in the
native `pp_info` / `xconnect_id` fields), Interfaces, Front/Rear Ports, Cables, Inventory Items. No custom field was added:
the existing `criticality` / `operational_owner` / `change_ticket` fields already cover circuits.

**Independence:** the two paths share no device, mux, circuit or channel; both are traced independently. Carrier route
diversity is a **SIMULATED assumption** (one fictitious provider) and is not claimed as real-world diversity.

## 7. 18F-6 conceptual optical transport / DWDM

```
DCI router -[100G QSFP28 LR4-class]-> muxponder client (100G) => muxponder line (400G-class coherent, OSFP concept)
  -> DWDM mux front port SIM-CH-0n => rear port LINE position n -> cross-connect -> circuit A => Z -> remote mux LINE position n
  => front port SIM-CH-0n -> remote muxponder line => client -> remote DCI router
```

The passive mux/demux is modelled with NetBox's native port mapping: four channel front ports map to positions 1–4 of the
`LINE` rear port, so a single fibre carries the four synthetic channels and the trace is position-aware across the circuit.
NetBox tracing stops at an active device (muxponder), so a DCI path is three native traces stitched by the declared
client↔line association. Channel identifiers are synthetic (`SIM-CH-0n`); no real frequency, power budget or carrier design
is calculated or claimed.

## 8. 18F-7 optical validation metadata (SIMULATED)

One link: the patching-canary link (sim-dci-rtr-a:qsfp28-0/0/0 ↔ sim-otn-a:client-1, `100G-LR4-CLASS`). Fixture values, chosen
only for demonstration and deliberately coarse (whole dBm / dB), every set labelled `SIMULATED`:

| Set | TX dBm | RX dBm | Link loss dB | Connector inspection | Polarity | LLDP observed |
|---|---|---|---|---|---|---|
| expected range | −3…3 | −8…2 | ≤ 4 | PASS | PASS | expected neighbour |
| baseline | 0 | −3 | 2 | PASS | PASS | sim-remote-dci-rtr-a:qsfp28-0/0/0 |
| failure | −9 | −14 | 2 | PASS | PASS | none |
| after remediation | 0 | −3 | 2 | PASS | PASS | sim-remote-dci-rtr-a:qsfp28-0/0/0 |

Expected neighbour is **derived from the SoT path** (far-end DCI router uplink of the same path; client signal assumed
transparent through the muxponders — conceptual assumption). Never presented as live telemetry.

## 9. 18F-8 high-speed optic failure canary

Scenario TT-18F-0001 on sim-dci-rtr-a / OPT-qsfp28-0/0/0, reusing the **18E transition table unchanged**
(`64-stage18e-failure-workflows.steps()`): SIMULATED_MONITORING EVT-18F-0001 (TX/RX low) → health degraded, optic failed →
duplicate EVT-18F-0002 de-duplicated by correlation key → TT OPEN (readiness not_ready; DCI still serviceable via path B,
checked before any write) → TRIAGED with SoT correlation (interface, optic, patch path, circuit, provider, remote end, owner) →
ASSIGNED → Break-Fix (simulated diagnostic isolates the local optic) → REPLACEMENT_REQUESTED → unauthorised attempt
BLOCKED_BY_POLICY with 0 HTTP calls → AUTHORIZED → SIMULATED_REMEDIATION (original optic retained as decommissioning,
OPT-qsfp28-0/0/0-R1 active on the same interface) → VALIDATING (EVT-18F-0003) → health checks (TX/RX fixture in range, connector
and polarity PASS, expected neighbour observed, path A traced end to end, path B unaffected, circuits unchanged, protected set =
r2 baseline) → path readiness gate READY → RETURN_TO_SERVICE → RESOLVED → CLOSED. No device configuration push, no cabling or
circuit change, no protected BRK-B01 object touched.

## 10. Source-of-Truth questions (18F-9)

The final validator answers 16 questions for the optical/DCI canary from live NetBox objects plus the SIMULATED fixture:
what failed, where, who owns it, interface, optic/media, connector, patch path, physical path, circuit, provider, remote end,
expected neighbour, simulated TX/RX result, incident, health, readiness
(`07-testing/processed/stage18f-physical-media-dci-validation.json`).

## 11. Platform limitation and interrupted runs (recorded)

**Observed NetBox 4.7.1 API serialization limitation.** During Stage 18F, NetBox 4.7.1 returned SerializerNotFound when
detailed `core/object-changes` API results included internal PortTemplateMapping records. The project therefore separated
server-side change counts from bounded detailed change inspection. This preserved delete/change invariants without modifying
NetBox core or suppressing legitimate change records. (`stage18c_engine.object_change_count` / `bounded_object_changes`; the
internal `dcim.portmapping` / `dcim.porttemplatemapping` types are excluded from detailed serialization only, with ContentType
ids resolved live; totals include them; a failing count raises — never 0. Tested in `test_changelog_adapter.py`.)

**Interrupted F1 canary `18f-F1-canary-20261205T202734Z`** — classification BLOCKED_BY_CHANGELOG_SERIALIZATION /
WRITE_STATE_REQUIRES_READBACK. All 37 creates converged (read-back), then the post-write invariant collection hit the
limitation above; the process stopped before writing evidence, so that run has **no raw evidence file** and 9 journal entries
reference the never-written name. Read-only recovery (`18f-recovery-F1-canary-20261205T202734Z-readback-20261205T205704Z.json`):
37/37 present and converged, 16/16 port mappings correct, no duplicate or unexpected object, invariants intact →
**CANARY RECOVERED**; the canary was then re-run idempotently (0 writes, PASS).

**Interrupted F4 canary (2026-12-05 ~21:25Z)** — the circuit SIM-DCI-PRIMARY and its A termination were created and converged,
then a journal entry on the circuit termination was refused by NetBox (circuit terminations do not support journaling; the type
had been wrongly added to the journal types — fixed). No raw evidence for that run; read-only recovery
`18f-recovery-F4-canary-interrupted-readback-20261205T212830Z.json` → partial; the minimal remaining plan created only the Z
termination in the next canary. Both recovery files were renamed (content unchanged, before commit) from a `18f-F*-canary-…`
prefix to `18f-recovery-…` because the first name matched the gate glob of the canary evidence.

## 12. Results

| Step | Evidence (07-testing/raw/stage18f/) | Result |
|---|---|---|
| P precheck | `18f-P-precheck-20261205T202158Z` | PASS 10/10 |
| F1 model | canary (recovered) `…F1-canary-20261205T205940Z`, apply, verify, idempotency | PASS, 37 objects, 0 writes after recovery |
| F2 devices | `…F2-apply-20261205T210944Z` (26 writes); verify / idempotency re-run `…222927Z` / `…223033Z` | PASS 14/14 |
| F3 patching | `…F3-apply-20261205T211901Z` | PASS 4/4 (native trace end to end) |
| F4 DCI | `…F4-apply-20261205T213950Z` (14 writes) | PASS 17/17 (both transport traces) |
| F5 optics | `…F5-apply-20261205T215756Z` (11 writes) | PASS 12/12 |
| G readiness | `…G-apply-20261205T221314Z` (13 writes) | PASS 14/14 ready |
| Optic failure | `18f-optic-apply-20261205T222219Z` (31 writes), verify / idempotency 0 writes | PASS |
| Final validation | `18f-final-validation-20261205T223145Z` | **PASS 57/57** |

A first final validation (`18f-final-validation-20261205T222809Z`, FAIL 56/57) is kept: the F2 validator still required the
operational creation baseline (`replacement_state=none`, `replacement_authorized=false`) on `sim-dci-rtr-a`, which the optic
workflow had legitimately moved to `return_to_service`. F2 now writes the operational baseline only at creation and accepts every
legitimate post-workflow terminal state (as 18D separates D2/D4 from the workflows); F2 verify/idempotency were re-run (PASS).

18D (35/35) and 18E (53/53) final validations still PASS after 18F; T01–T10, brownfield, protected set (= r2 baseline), pre-existing
IPs, IP count and delete count (291) unchanged. Audit 52: two new domains, Physical Media 2 and Optical/DCI 2 (Structured);
all previous domain levels unchanged; P0 open 0.

## 13. Limitations and future work

Simulated objects only; fixture-driven measurements and events (no live optics telemetry, no LLDP collection); optics as
inventory items (NetBox modules not used); muxponder client↔line association declared, not natively traced; DCI devices have
no power, console or OOB attachment and no IP addressing; one fictitious provider; route diversity assumed; one validated
optical link; NetBox is not an optical planning tool (no power budget, dispersion or ITU grid). Future: real optic inventory
from vendor data, LLDP/telemetry ingestion, DCI addressing and routing intent, modules for pluggables.
