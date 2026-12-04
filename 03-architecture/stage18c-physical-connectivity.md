# Stage 18C-2 - Physical connectivity: OOB management plane (2A) and console infrastructure (2B)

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

## 9. Maturity effect (for the next audit re-run; audit not re-run here)

Physical Connectivity criteria previously blocking level 3 ("0 console cabling, 0 console server ports") are now met for BRK-B01: 16 console cables, 32 console-server ports, 18 OOB Ethernet links, every path traceable. Power A/B (18C-3) is still missing.

## 10. Out of scope / next

18C-3 power A/B (PDUs, feeds, PSU cabling for 20 devices incl. the 4 new ones), the OOB upstream, brownfield OOB/console, cooling, wireless, Terraform and AWS VPC IPAM are **not started**.
