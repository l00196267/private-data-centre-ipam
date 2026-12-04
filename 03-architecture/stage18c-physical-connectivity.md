# Stage 18C - Physical connectivity: OOB management (18C-2A), console (18C-2B), power A/B (18C-3), physical validation (18C-4), native cooling (18C-5)

> Sections 1-10 are the Stage 18C-2 record (committed in 668997c), kept as written. Sections 11-19 complete Stage 18C.
> Summary: OOB, console and power A/B are implemented and traced end-to-end for 20/20 BRK-B01 operational devices.
> The native cooling topology is implemented. Rack/device cooling metadata enrichment is PARTIAL / TYPE-CONTROLLED.
> Wireless is DEFERRED (FUTURE, P2).

Live NetBox 4.7.1, 2026-12-04 17:50-18:49 UTC. Builds on the read-only discovery in `stage18c-physical-discovery.md` (18C-1, accepted).

- Reconciler: `05-automation/56-stage18c2-oob-console.py`; desired state: `05-automation/config/stage18c2-oob-console.yaml`.
- Evidence: `07-testing/raw/stage18c/18c2-<substage>-<mode>-<UTC>.json` (one immutable file per run); logs: `08-evidence/logs/stage18c/18c2-*.txt`.
- 18C-1 evidence (`18c1-physical-discovery.*`) and the Stage 18A baseline (`07-testing/processed/professional-ipam-audit-18a-baseline.json`) are untouched.

## 1. Design statement

**Failure-domain-separated OOB infrastructure with a single management attachment per network device.**

- A-side (Fabric A, failure domain `a`) devices land on OOB Management Switch A and Console Server A in rack DUB-B01-R01; B-side devices land on Switch B and Console Server B in DUB-B01-R02.
- Each network device has exactly **one** `mgmt0` and exactly **one** console port. So each device has one OOB Ethernet path and one console path. **No per-device OOB path redundancy is claimed.** Losing OOB Switch A, or rack R01, removes OOB/console access to the 8 A-side devices only. The B-side devices keep theirs, and the production fabric is unaffected.
- All new hardware is **SIMULATED / generic** (manufacturer `Simulated Infrastructure`). It does not claim any real or proprietary product. No electrical draw values were set or invented. PSU ports exist (connector type IEC C14 only) for Stage 18C-3.

```
                    DUB-B01-R01 (failure domain a)                 DUB-B01-R02 (failure domain b)
U41-42  dub-b01-spine-a                                    dub-b01-spine-b
U40     dub-b01-r01-oob-sw-a  10.10.10.10                  dub-b01-r02-oob-sw-b  10.10.10.11
          Gi1/0/1..8  <- mgmt0 of the 8 A-side devices        Gi1/0/1..8  <- mgmt0 of the 8 B-side devices
          Gi1/0/9     <- cs-a mgmt0                           Gi1/0/9     <- cs-b mgmt0
          Gi1/0/10..24 spare                                  Gi1/0/10..24 spare
U39     dub-b01-r01-cs-a      10.10.10.30                  dub-b01-r02-cs-b      10.10.10.31
          Port 1..8  -> Console of the 8 A-side devices       Port 1..8  -> Console of the 8 B-side devices
          Port 9..16 spare capacity                           Port 9..16 spare capacity
```

Access ports in use are `mode access`, untagged VLAN 110 `OOB-MGMT`; all addresses come from `10.10.10.0/24` (role Management, VLAN 110).

**Known limitation (FUTURE):** the OOB switches' own upstream (to an OOB router/firewall/core) is not modelled. Their `mgmt0` carries the management IP but has no cable. The OOB plane therefore ends at the two switches. This is reported, not hidden.

## 2. Precheck (read-only, `18c2-P-precheck-20261204T175037Z`): PASS 13/13

| Check | Result |
|---|---|
| 16 BRK-B01 network devices | PASS |
| A/B mapping 8/8 from metadata (`fabric_domain` AND `failure_domain` must agree; not by name) | PASS |
| `mgmt0` present, mgmt_only, uncabled, no IP on all 16 | PASS |
| exactly one uncabled console port per device | PASS |
| **R01 U40, R01 U39, R02 U40, R02 U39 free on front AND rear, no rack reservation** | PASS (elevation half-units 39.0/39.5/40.0/40.5 unoccupied on both faces; 0 reservations) |
| new names unused; roles `management-switch` and `console-server` exist (REUSED) | PASS |
| owner Network Engineering + functional contacts exist | PASS |
| Cisco/Dell types untouched by design (new slugs) | PASS |
| 10.10.10.0/24 active, VLAN 110 OOB-MGMT; 243 available; no duplicate global IPs | PASS |
| T01-T10 invariants | PASS |

## 3. Execution (DISCOVER -> PRECHECK -> PLAN -> DRY-RUN -> CANARY -> APPLY -> VALIDATE -> SECOND APPLY)

Every sub-stage ran `plan` (dry-run), `canary`, `apply` and `verify` (idempotency). Each mode was gated: canary/apply of N needs a PASS verify of N-1, and apply needs a PASS canary of N. Any BLOCKED operation stops the run before writing anything. Each change carries a `change_ticket` and a journal entry (103 journal entries).

| Sub-stage | Change reference | Canary target | Ops executed | Verify |
|---|---|---|---|---|
| A1 definitions | CHG-18C-2A-1-DEFINITIONS | all (definitional) | 51 | PASS |
| A2 OOB switches | CHG-18C-2A-2-OOB-SWITCHES | oob-sw-a | 8 | PASS |
| A3 OOB cabling | CHG-18C-2A-3-OOB-CABLING | spine-a | 32 | PASS |
| A4 OOB IPAM | CHG-18C-2A-4-OOB-IPAM | spine-a | 18 | PASS |
| A5 primary_ip4 | CHG-18C-2A-5-PRIMARY-IP | spine-a | 18 | PASS |
| B1 console servers | CHG-18C-2B-1-CONSOLE-SERVERS | cs-a | 8 | PASS |
| B2 console cabling | CHG-18C-2B-2-CONSOLE-CABLING | spine-a | 16 | PASS |
| B3 console-server mgmt | CHG-18C-2B-3-CS-MANAGEMENT | cs-a | 8 | PASS |
| B4 commission | CHG-18C-2B-4-COMMISSION | oob-sw-a | 4 | PASS; second apply = 0 ops |

`primary_ip4` is only planned when the address sits on `mgmt0` inside 10.10.10.0/24. For network devices and console servers, `mgmt0` must also be cabled to the expected OOB switch port. Loopback0 was never used. B4 (commissioning `deployment -> complete`) was planned only after the full 16/16 validation passed.

## 4. Objects reused / created

**Reused:** site, location Data Hall B, racks DUB-B01-R01/R02, roles Management Switch and Console Server, owner Network Engineering, contacts and contact roles (18B), tags `brick`/`oob`/`managed-python`, custom fields (`brick_id`, `failure_domain`, `fabric_domain`, `lifecycle_state`, `commissioning_state`, `operational_owner`, `automation_owner`, `management_method`, `change_ticket`), prefix 10.10.10.0/24, VLAN 110, the reserved infra range .1-.9, the 16 existing `mgmt0` interfaces and 16 existing console ports.

**Created (163 write operations):**

| Object | Count |
|---|---|
| Manufacturer `Simulated Infrastructure` (required by NetBox for a device type) | 1 |
| Device type `Simulated OOB Management Switch 24P` (1U; 24 x 1000base-t + mgmt0; PSU1/PSU2) | 1 (+27 templates) |
| Device type `Simulated Console Server 16P` (1U; 16 x RJ-45 CSP + mgmt0; PSU1/PSU2) | 1 (+19 templates) |
| Devices: `dub-b01-r01-oob-sw-a`, `dub-b01-r02-oob-sw-b`, `dub-b01-r01-cs-a`, `dub-b01-r02-cs-b` (instantiating 52 interfaces, 32 console-server ports, 8 power ports) | 4 |
| Contact assignments (operational-owner = Network Engineering Desk, deployment-owner = GND Desk, escalation = DCO Operations Desk) | 12 |
| Cables (cat6, connected, labelled): 16 OOB `BRK-B01-OOB-{A,B}-01..08`, 2 console-server mgmt `BRK-B01-OOB-{A,B}-09`, 16 console `BRK-B01-CON-{A,B}-01..08` | 34 |
| IP addresses in 10.10.10.0/24 | 20 |
| Updates: 20 `primary_ip4`, 4 commissioning, 18 switch access ports (mode/VLAN/description) | 42 |
| Custom-field definitions extended (additive object types): `change_ticket` += ipam.ipaddress, dcim.cable; `automation_owner` += ipam.ipaddress | 2 |

## 5. OOB IP allocation

Policy (deterministic, reproducible): take the lowest address returned by the native `available-ips` endpoint of 10.10.10.0/24. That set already excludes the reserved .1-.9 infra range and the existing brownfield IPs .20/.21 (storage-01/02). Targets are taken in canonical order: OOB switch A, OOB switch B, then the 16 network devices ordered by (spine before ToR, name); the console servers come in B3. A4 verify re-derived the allocation from (available now ∪ held) and matched it (`policy_reproduced: true`).

| Device | Interface | Address | Prefix | VLAN | Owner | Lifecycle | Automation owner | Change reference |
|---|---|---|---|---|---|---|---|---|
| dub-b01-r01-oob-sw-a | mgmt0 | 10.10.10.10/24 | 10.10.10.0/24 | 110 OOB-MGMT | Network Engineering | active | python | CHG-18C-2A-4-OOB-IPAM |
| dub-b01-r02-oob-sw-b | mgmt0 | 10.10.10.11/24 | 10.10.10.0/24 | 110 OOB-MGMT | Network Engineering | active | python | CHG-18C-2A-4-OOB-IPAM |
| dub-b01-spine-a | mgmt0 | 10.10.10.12/24 | 10.10.10.0/24 | 110 OOB-MGMT | Network Engineering | active | python | CHG-18C-2A-4-OOB-IPAM |
| dub-b01-spine-b | mgmt0 | 10.10.10.13/24 | " | " | " | " | " | " |
| dub-b01-r03-tor-a / -b | mgmt0 | 10.10.10.14 / .15 | " | " | " | " | " | " |
| dub-b01-r04-tor-a / -b | mgmt0 | 10.10.10.16 / .17 | " | " | " | " | " | " |
| dub-b01-r05-tor-a / -b | mgmt0 | 10.10.10.18 / .19 | " | " | " | " | " | " |
| dub-b01-r06-tor-a / -b | mgmt0 | 10.10.10.22 / .23 | " | " | " | " | " | " |
| dub-b01-r07-tor-a / -b | mgmt0 | 10.10.10.24 / .25 | " | " | " | " | " | " |
| dub-b01-r08-tor-a / -b | mgmt0 | 10.10.10.26 / .27 | " | " | " | " | " | " |
| dub-b01-r09-tor-a / -b | mgmt0 | 10.10.10.28 / .29 | " | " | " | " | " | " |
| dub-b01-r01-cs-a | mgmt0 | 10.10.10.30/24 | " | " | " | " | " | CHG-18C-2B-3-CS-MANAGEMENT |
| dub-b01-r02-cs-b | mgmt0 | 10.10.10.31/24 | " | " | " | " | " | CHG-18C-2B-3-CS-MANAGEMENT |

Lifecycle of an IP is the native IP status (`active`). VLAN membership is expressed by the prefix (VLAN 110) and the switch access ports (untagged VLAN 110).

## 6. Final validation (B4 verify, with live cable traces)

| Device | Rack/U | Fabric | MGMT0 | OOB IP | MGMT switch:port | MGMT cable | Console port | Console cable | Console server | CS port | primary_ip4 | Owner | Status | Result |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| dub-b01-spine-a | DUB-B01-R01/U41 | fabric_a | mgmt0 | 10.10.10.12/24 | oob-sw-a:Gi1/0/1 | BRK-B01-OOB-A-01 | Console | BRK-B01-CON-A-01 | dub-b01-r01-cs-a | Port 1 | 10.10.10.12/24 | Network Engineering | active | PASS |
| dub-b01-r03-tor-a | DUB-B01-R03/U42 | fabric_a | mgmt0 | 10.10.10.14/24 | oob-sw-a:Gi1/0/2 | BRK-B01-OOB-A-02 | Console | BRK-B01-CON-A-02 | dub-b01-r01-cs-a | Port 2 | 10.10.10.14/24 | Network Engineering | active | PASS |
| dub-b01-r04-tor-a | DUB-B01-R04/U42 | fabric_a | mgmt0 | 10.10.10.16/24 | oob-sw-a:Gi1/0/3 | BRK-B01-OOB-A-03 | Console | BRK-B01-CON-A-03 | dub-b01-r01-cs-a | Port 3 | 10.10.10.16/24 | Network Engineering | active | PASS |
| dub-b01-r05-tor-a | DUB-B01-R05/U42 | fabric_a | mgmt0 | 10.10.10.18/24 | oob-sw-a:Gi1/0/4 | BRK-B01-OOB-A-04 | Console | BRK-B01-CON-A-04 | dub-b01-r01-cs-a | Port 4 | 10.10.10.18/24 | Network Engineering | active | PASS |
| dub-b01-r06-tor-a | DUB-B01-R06/U42 | fabric_a | mgmt0 | 10.10.10.22/24 | oob-sw-a:Gi1/0/5 | BRK-B01-OOB-A-05 | Console | BRK-B01-CON-A-05 | dub-b01-r01-cs-a | Port 5 | 10.10.10.22/24 | Network Engineering | active | PASS |
| dub-b01-r07-tor-a | DUB-B01-R07/U42 | fabric_a | mgmt0 | 10.10.10.24/24 | oob-sw-a:Gi1/0/6 | BRK-B01-OOB-A-06 | Console | BRK-B01-CON-A-06 | dub-b01-r01-cs-a | Port 6 | 10.10.10.24/24 | Network Engineering | active | PASS |
| dub-b01-r08-tor-a | DUB-B01-R08/U42 | fabric_a | mgmt0 | 10.10.10.26/24 | oob-sw-a:Gi1/0/7 | BRK-B01-OOB-A-07 | Console | BRK-B01-CON-A-07 | dub-b01-r01-cs-a | Port 7 | 10.10.10.26/24 | Network Engineering | active | PASS |
| dub-b01-r09-tor-a | DUB-B01-R09/U42 | fabric_a | mgmt0 | 10.10.10.28/24 | oob-sw-a:Gi1/0/8 | BRK-B01-OOB-A-08 | Console | BRK-B01-CON-A-08 | dub-b01-r01-cs-a | Port 8 | 10.10.10.28/24 | Network Engineering | active | PASS |
| dub-b01-spine-b | DUB-B01-R02/U41 | fabric_b | mgmt0 | 10.10.10.13/24 | oob-sw-b:Gi1/0/1 | BRK-B01-OOB-B-01 | Console | BRK-B01-CON-B-01 | dub-b01-r02-cs-b | Port 1 | 10.10.10.13/24 | Network Engineering | active | PASS |
| dub-b01-r03-tor-b | DUB-B01-R03/U41 | fabric_b | mgmt0 | 10.10.10.15/24 | oob-sw-b:Gi1/0/2 | BRK-B01-OOB-B-02 | Console | BRK-B01-CON-B-02 | dub-b01-r02-cs-b | Port 2 | 10.10.10.15/24 | Network Engineering | active | PASS |
| dub-b01-r04-tor-b | DUB-B01-R04/U41 | fabric_b | mgmt0 | 10.10.10.17/24 | oob-sw-b:Gi1/0/3 | BRK-B01-OOB-B-03 | Console | BRK-B01-CON-B-03 | dub-b01-r02-cs-b | Port 3 | 10.10.10.17/24 | Network Engineering | active | PASS |
| dub-b01-r05-tor-b | DUB-B01-R05/U41 | fabric_b | mgmt0 | 10.10.10.19/24 | oob-sw-b:Gi1/0/4 | BRK-B01-OOB-B-04 | Console | BRK-B01-CON-B-04 | dub-b01-r02-cs-b | Port 4 | 10.10.10.19/24 | Network Engineering | active | PASS |
| dub-b01-r06-tor-b | DUB-B01-R06/U41 | fabric_b | mgmt0 | 10.10.10.23/24 | oob-sw-b:Gi1/0/5 | BRK-B01-OOB-B-05 | Console | BRK-B01-CON-B-05 | dub-b01-r02-cs-b | Port 5 | 10.10.10.23/24 | Network Engineering | active | PASS |
| dub-b01-r07-tor-b | DUB-B01-R07/U41 | fabric_b | mgmt0 | 10.10.10.25/24 | oob-sw-b:Gi1/0/6 | BRK-B01-OOB-B-06 | Console | BRK-B01-CON-B-06 | dub-b01-r02-cs-b | Port 6 | 10.10.10.25/24 | Network Engineering | active | PASS |
| dub-b01-r08-tor-b | DUB-B01-R08/U41 | fabric_b | mgmt0 | 10.10.10.27/24 | oob-sw-b:Gi1/0/7 | BRK-B01-OOB-B-07 | Console | BRK-B01-CON-B-07 | dub-b01-r02-cs-b | Port 7 | 10.10.10.27/24 | Network Engineering | active | PASS |
| dub-b01-r09-tor-b | DUB-B01-R09/U41 | fabric_b | mgmt0 | 10.10.10.29/24 | oob-sw-b:Gi1/0/8 | BRK-B01-OOB-B-08 | Console | BRK-B01-CON-B-08 | dub-b01-r02-cs-b | Port 8 | 10.10.10.29/24 | Network Engineering | active | PASS |

Summary: management paths **16/16**, OOB IPs **16/16**, primary_ip4 on mgmt0 **16/16** (0 loopback), console paths **16/16**, duplicate global IPs **0**, cable termination conflicts **0**, duplicate cable labels **0**.

| Infrastructure | Rack/U | Mgmt IP = primary_ip4 | Uplink | Connections | Owner | Commissioning |
|---|---|---|---|---|---|---|
| dub-b01-r01-oob-sw-a | DUB-B01-R01/U40 | 10.10.10.10/24 | not modelled (FUTURE) | 9 access ports | Network Engineering | complete |
| dub-b01-r02-oob-sw-b | DUB-B01-R02/U40 | 10.10.10.11/24 | not modelled (FUTURE) | 9 access ports | Network Engineering | complete |
| dub-b01-r01-cs-a | DUB-B01-R01/U39 | 10.10.10.30/24 | oob-sw-a Gi1/0/9 | 8 console (Port 9-16 spare) | Network Engineering | complete |
| dub-b01-r02-cs-b | DUB-B01-R02/U39 | 10.10.10.31/24 | oob-sw-b Gi1/0/9 | 8 console (Port 9-16 spare) | Network Engineering | complete |

## 7. Invariants (precheck -> final)

| Invariant | Before | After |
|---|---|---|
| T01-T10 canonical set sha256 / count | c01f9570... / 120 | identical / 120 |
| canonical CSV sha256; Prefix 14 utilisation | OK; 47.2441 | OK; 47.2441 |
| change-log deletes | 291 | 291 (no DELETE issued) |
| IP addresses | 199 | 219 (+20 = IPs created) |
| cables | 28 | 62 (+34) |
| brownfield snapshot (7 devices, interfaces, ports, IPs, last_updated) | 4f7ac1e4... | identical |
| protected snapshot: 28 fabric cables, BRK interfaces except mgmt0, underlay/loopback IPs, ASNs, config contexts, all prefixes/VLANs/IP ranges, Cisco/Dell device types + templates, BRK device attributes except primary_ip4 | 36191e48... | identical |

The BGP intent, ASNs, /31 links, loopbacks, production Fabric A/B cabling and shared Cisco/Dell device types are unchanged. The config template references only `device.name` and the config context, both unchanged, so setting `primary_ip4` cannot alter the rendered configs. Rendering itself (a POST) was not re-executed. No configuration was pushed to any device.

## 8. Evidence-based correction: cooling (recorded, not rewritten)

The Stage 18A gap analysis (`professional-ipam-gap-analysis.md`, row "Cooling / environmental", and the baseline JSON) states "No native NetBox cooling object". The 18C-1 live schema discovery (`07-testing/raw/stage18c/18c1-physical-discovery.json`, `schema.cooling_paths`) shows this is **incorrect for NetBox 4.7.1**. The installation natively exposes `dcim/cooling-sources`, `dcim/cooling-feeds`, `dcim/cooling-intakes`, `dcim/cooling-outflows` and their templates, plus rack `cooling_capability`/`cooling_capacity` and device `cooling_method`. The historical 18A/18B documents and baseline are left as they were. This section and the 18C-1 document are the dated correction. Cooling remains out of scope (FUTURE).

## 9. Maturity effect (18C-2 snapshot; superseded by section 18)

Physical Connectivity criteria previously blocking level 3 ("0 console cabling, 0 console server ports") are now met for BRK-B01: 16 console cables, 32 console-server ports, 18 OOB Ethernet links, every path traceable. Power A/B (18C-3) is still missing.

## 10. Out of scope / next (18C-2 snapshot; superseded by sections 11-19)

18C-3 power A/B (PDUs, feeds, PSU cabling for 20 devices incl. the 4 new ones), the OOB upstream, brownfield OOB/console, cooling, wireless, Terraform and AWS VPC IPAM are **not started**.

---

## 11. Stage 18C-3: Power A/B

Reconciler `05-automation/57-stage18c3-power.py`, desired state `05-automation/config/stage18c3-power.yaml`, shared engine `05-automation/stage18c_engine.py`.

- Precheck `18c3-P-precheck-20261204T195938Z`: PASS 15/15.
- Sub-stages C1-C6 each ran PLAN -> CANARY (rack DUB-B01-R03) -> APPLY -> VERIFY. All passed.
- C6 second apply: 0 operations.
- Change references CHG-18C-3-1 ... CHG-18C-3-6 are recorded on every object, with 136 journal entries.

```
Feed A (primary)   DUB-DHB-PP-A -> {Rxx}-FEED-A -> {rxx}-pdu-a [Inlet] -> Outlet n -> PSU1
Feed B (redundant) DUB-DHB-PP-B -> {Rxx}-FEED-B -> {rxx}-pdu-b [Inlet] -> Outlet n -> PSU2      (Rxx = R01..R09)
```

**Objects created (204 operations).**

| Object | Count |
|---|---|
| Power panels (DUB-DHB-PP-A/B) | 2 |
| Power feeds (A primary, B redundant) | 18 |
| PDU role | 1 |
| PDU device type "Simulated Rack PDU 0U 1-Phase 12xC13", with 1 inlet and 12 outlet templates | 1 |
| PDUs (0U, owner DCO Operations, commissioning complete) | 18 |
| Contact assignments | 54 |
| Cables, feed -> inlet | 18 |
| Cables, outlet -> PSU | 40 |
| `power_redundancy_class = dual_a_b` set on devices | 20 |
| Change-ticket CF extension | 1 |

**Simulated values.** The feeds carry 230 V AC, single-phase, 16 A and 80 % max utilisation, marked SIMULATED. The schema does not require them. No real electrical engineering value is claimed. No PSU draw is recorded, so the power budget cannot be computed (documented risk).

**R10.** R10 holds no operational device, so it is not modelled.

**Two FAIL canaries, both preserved and both diagnosed.**
- `18c3-C3-canary-20261204T201044Z`: the `primary_ip4` snapshot component enumerated every BRK-B01 device, including the new PDUs, so it was a false positive. The hash without the PDUs is exactly `1f101059...`. The component is now scoped to the operational roles.
- `18c3-C5-canary-20261204T202039Z`: in NetBox 4.7.1 the native PSU trace ends at the PDU outlet. The validator now follows `outlet.power_port` (the inlet), then the inlet trace to the feed.

## 12. Stage 18C-4: Full physical trace validation (read-only)

Validator `05-automation/58-stage18c4-physical-validation.py` uses a method guard that allows only GET/HEAD/OPTIONS.
- Final run: `18c4-physical-validation-20261204T232948Z`.
- Processed copy: `07-testing/processed/stage18c-physical-connectivity.json`.
- Change log 5636 -> 5636 (read-only proof).

| Check | Result |
|---|---|
| Devices PASS | **20/20** |
| Rack/U valid | 20/20 |
| OOB path | 18/18 |
| Management IP (primary_ip4 = mgmt0) | 20/20 |
| Console path | 16/16 |
| PSU1 -> PDU A -> Feed A -> PP-A | 20/20 |
| PSU2 -> PDU B -> Feed B -> PP-B | 20/20 |
| PDUs (inlet on correct feed, owner) | 18/18 |
| Cooling feed association (rack served by CRAH-A and CRAH-B) | 20/20 |
| Duplicate IPs / cable termination conflicts / duplicate labels | 0 / 0 / 0 |

**Honest N/A, never counted as PASS.**
- `oob-sw-a/b` OOB path: the OOB switch is itself the attachment point and its upstream router/firewall is not modelled (FUTURE).
- `oob-sw-a/b` and `cs-a/b` console: the simulated types have no console port.

**Reported separately, not required.**
- Device `cooling_method`: 20/20 `air`.
- Rack `cooling_capability`: TYPE-CONTROLLED / NOT SET on 9/9 racks (section 14).

Example row:

| DEVICE | RACK/U | MGMT SWITCH | CONSOLE SERVER | PSU1 / FEED A | PSU2 / FEED B | COOLING FEEDS | RESULT |
|---|---|---|---|---|---|---|---|
| dub-b01-r03-tor-a | R03/U42 | oob-sw-a:Gi1/0/2 | cs-a:Port 2 | r03-pdu-a:Outlet 1 / R03-FEED-A (PP-A) | r03-pdu-b:Outlet 1 / R03-FEED-B (PP-B) | R03-COOL-A, R03-COOL-B | PASS |

## 13. Stage 18C-5: Native cooling

Reconciler `05-automation/59-stage18c5-cooling.py`, config `05-automation/config/stage18c5-cooling.yaml`.
- Precheck `18c5-P-precheck-20261204T200822Z`: PASS 7/7. The schema requires no numeric value.
- The background run was stopped by the host memory reaper after the K2 canary, with no partial write. The rest ran in the foreground, one operation at a time.

```
DUB-DHB-CRAH-A (crah, SIMULATED) -> DUB-B01-Rxx-COOL-A -> rack Rxx -> device cooling_method = air
DUB-DHB-CRAH-B (crah, SIMULATED) -> DUB-B01-Rxx-COOL-B -> rack Rxx                     (Rxx = R01..R09)
```

| Sub-stage | Content | Result |
|---|---|---|
| K1 | `change_ticket` extended to cooling sources/feeds | PASS (plan/canary/apply/verify) |
| K2 | 2 cooling sources CRAH-A/B, owner DCO, no capacity | canary created both; apply/verify 0 ops, PASS |
| K3 | 18 cooling feeds (R01-R09 x A/B), rack-associated | canary 2, apply 16, verify 0: PASS |
| K4 | rack `cooling_capability = air-only` | **NOT APPLIED / TYPE-CONTROLLED** (section 14). Canary FAIL preserved; verify `18c5-K4-verify-20261204T232118Z` = TYPE-CONTROLLED |
| K5 | device `cooling_method = air` on 20 devices | canary 1 (simulated `dub-b01-r01-cs-a`), apply 19, verify 0, second apply 0: PASS, all read-back converged |

**Classification.**
- **NATIVE COOLING TOPOLOGY: IMPLEMENTED.** There are 2 native cooling sources and 18 native cooling feeds, and R01-R09 each have an A and a B cooling domain.
- **RACK/DEVICE COOLING ATTRIBUTE ENRICHMENT: PARTIAL / TYPE-CONTROLLED.**
  - Device `cooling_method` is set (20/20).
  - `rack.cooling_capability` stays null by scope decision.

**Not recorded.**
- No temperature, airflow volume, thermal capacity or CRAH capacity is recorded or claimed.
- Intakes/outflows are NOT REQUIRED: they model liquid couplings and these are air-cooled switches.
- 93180YC-FX3 airflow is SKU-dependent and was not filled.
- Aisle containment has no native field (FUTURE).

**18A assumption and 18C correction (history not rewritten).**
- Stage 18A assumption: cooling thought to require custom fields.
- Stage 18C live-schema correction: NetBox 4.7.1 exposes native cooling objects and fields.
- Stage 18C-5 refinement: of those fields, `rack.cooling_capability` is governed by the RackType.

## 14. Cooling schema constraint and reconciliation defect discovered

**What happened.**
- K4 canary `18c5-K4-canary-20261204T230009Z` sent `PATCH dcim/racks/103/ {"cooling_capability": "air-only"}`. NetBox returned **HTTP 200**, but the value did **not converge**: the read-back was `null`.
- The engine at that time judged success by the HTTP code and re-planned, so it **repeated the same PATCH 8 times** on DUB-B01-R03, producing 8 journal entries for CHG-18C-5-4 on rack 103.
- **No rack cooling value changed.** The change log holds no rack entry, because there was no data diff. Only R03 `last_updated` moved.
- **No delete was performed.** The 8 journal entries are kept as evidence of the defect.
- **Invariants remained intact**: T01-T10, brownfield, protected and delete count all held.

**Root cause (NetBox 4.7.1 source, `dcim/models/racks.py`).**
- `Rack.RACKTYPE_FIELDS` includes `cooling_capability` and `cooling_capacity` ("Fields which cannot be set locally if a RackType is assigned"). `Rack.save()` calls `copy_racktype_attrs()`, which overwrites them from the RackType.
- All **200 racks** share the RackType "Standard 42U 19-inch". The shared RackType was **deliberately not modified**, and no BRK-specific RackType was created: either would exceed BRK-B01 scope.
- `rack.cooling_capability = null` is therefore a **model/schema constraint, not a cooling-topology failure**.
- `device.cooling_method` is different. `Device.save()` inherits it from the DeviceType only when the device is created (`is_new`), so on existing devices it is an independent writable field. It was confirmed read-only first (OPTIONS `read_only=False` plus source), then applied through a canary on a simulated device.

**Engine correction (`stage18c_engine.py`).**
- Every state-changing operation is followed by an **authoritative GET read-back** and a **postcondition check**. HTTP success alone is not success.
- Each operation is classified as one of:
  - `HTTP_SUCCESS_AND_CONVERGED`
  - `HTTP_SUCCESS_BUT_NOT_CONVERGED`, which marks the target `FAILED_NON_CONVERGENT`
  - `HTTP_FAILURE` (recorded, not raised; the run stops)
  - `BLOCKED_BY_POLICY`
  - `ALREADY_DESIRED_STATE` (no write)
- Bounded guard: `MAX_ATTEMPTS_PER_TARGET_ACTION = 1`. A re-planned target/action is recorded as `retry_suppressed` and never retried in the same execution.
- **Journal entries are written only for converged changes.** The HTTP response and read-back are kept in the evidence.
- Model constraints are recorded as `constraints` (classification TYPE-CONTROLLED), not as operations.
- Offline test `05-automation/test_stage18c_engine.py` mocks NetBox. It covers non-convergence (1 write, 0 journals, FAIL), HTTP failure, already-desired state, canary by device name, and matcher cases: all pass. The K5 run is the live proof: 20/20 operations were `HTTP_SUCCESS_AND_CONVERGED`.

This finding is evidence of safe automation: bounded scope (no shared-type change), change protection (invariants), idempotency discipline and postcondition validation.

## 15. Wireless

**DEFERRED / FUTURE, P2.** It is not required for an authoritative private data-centre IPAM/DCIM core and must not delay submission. `wireless/*` = 0. The audit row "Operational wireless (Ops WLAN)" stays FUTURE.

## 16. Audit 52 corrections found during the final run (rules, not scores)

- Since 18C the `brick_id` is also carried by OOB switches, console servers and PDUs. The fabric metrics (`brk`) are now scoped to Spine/ToR. Before the fix, "devices with bgp_asn 16/38" falsely downgraded the ASN model to PARTIAL.
- The /31-vs-cabling cross-check excludes the OOB `mgmt0` access cables, which carry no /31 by design. Before the fix it read 28/46; it is 28/28 after.
- Cooling is assessed as **topology** ("Cooling / environmental": IMPLEMENTED when sources and feeds serve the racks and the 18C-4 association is 20/20) and as **metadata enrichment** (new row "Cooling metadata enrichment": PARTIAL, P2).

## 17. Final invariants (`18c-final-invariants-20261204T233801Z`, read-only): PASS 25/25

| Invariant | Stage 18C baseline | Final |
|---|---|---|
| T01-T10 canonical set / count | c01f9570... / 120 | identical / 120; CSV sha OK; Prefix 14 utilisation 47.2441 |
| Brownfield snapshot | 4f7ac1e4... | identical |
| Protected snapshot (18C-3 definition) | 1f101059... | identical |
| 28 fabric cables, config context (BGP intent), 16 ASNs, loopbacks + /31 IPs, fabric interfaces, prefixes, VLANs, IP ranges, Cisco/Dell types + templates, OOB/console cables + IPs | per-component hashes `18c3-C3-canary-20261204T201313Z` | all identical |
| Change-log deletes | 291 | 291 (no DELETE issued in Stage 18C) |
| OOB/console and power A/B topology | - | 18C-4: 18/18, 16/16, 20/20, 20/20, PDUs 18/18 |

**No configuration was pushed.** Stage 18C scripts use only the NetBox REST API. Final counts: IP addresses 219, cables 120, change log 5636.

## 18. Maturity (audit 52, before = HEAD 668997c JSON, after = final 18C run)

| Domain | Before | After |
|---|---|---|
| Physical Connectivity | 2 | **3** (OOB, console, power traced 20/20; native cooling topology) |
| DCIM | 3 | 3 (text updated; not 4: asset identity, brownfield criticality and brownfield physical components missing) |
| Operations | 1 | 1 (physical prerequisites exist, but no operational workflow) |
| IPAM, Routing SoT, Automation, Governance | 3 | 3 |
| Wireless, Monitoring | 0 | 0 |
| Cloud | 1 | 1 |

**Gap rows.**
- Changed to IMPLEMENTED: Console server & console cabling, Console Server, Console Server Ports, Console cabling, Power A/B, Redundant Power A/B, Cooling / environmental.
- New rows: Cooling metadata enrichment (PARTIAL, P2), Brownfield physical components (MISSING, P2), OOB upstream (FUTURE, P2).
- Status totals: IMPLEMENTED 30 -> 37, MISSING 19 -> 13.

## 19. Remaining gaps after Stage 18C

- **P0:** Prefix ownership / tenant / environment (PARTIAL).
- **P1:**
  - IP ownership / DNS
  - Asset identity
  - Brownfield device metadata (criticality)
  - Change log (shared identity)
  - Custom-field schema
  - Service ownership
  - Replacement lifecycle
  - Operational health state
  - Break-fix / priority TT
  - Readiness gate
  - DIMM / media / network failure workflows
  - Monitoring integration
  - Return-to-service validation
- **P2 (physical):** OOB upstream, brownfield physical components, cooling metadata enrichment, wireless.

Not started: Stage 18D, 18E, Terraform, AWS VPC IPAM.
