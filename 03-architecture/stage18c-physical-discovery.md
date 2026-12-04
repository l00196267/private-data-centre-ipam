# Stage 18C-1 - Live physical discovery (BRK-B01)

Read-only discovery against the live NetBox **4.7.1** API (no plugins), 2026-12-04 17:28:21 -> 17:29:05 UTC.

- Script: `05-automation/55-stage18c-physical-discovery.py` (session guard refuses every method other than GET/HEAD/OPTIONS; 91 GET calls).
- Raw evidence: `07-testing/raw/stage18c/18c1-physical-discovery.json` (sha256 `fea48f83...4c30`).
- Log: `08-evidence/logs/stage18c/18c1-physical-discovery.txt` (sha256 `9a7a816c...8ed5`).
- Read-only proof: `core/object-changes` 4155 before = 4155 after. **No NetBox object was created, changed or deleted.**
- Context read first: `professional-ipam-gap-analysis.md`, `stage18b-before-after.md`, `professional-ipam-audit.json`, `05-automation/config/stage18b-governance.yaml`, git log (HEAD `6cb07e2`).

Classification legend used in sections 9-11: **REUSE** (exists, use as-is) · **CREATE** (does not exist, needed) · **BLOCKED** (cannot be done until a dependency or decision exists) · **NOT REQUIRED** · **FUTURE** (out of 18C-2/18C-3 scope).

---

## 1. CURRENT BRK-B01 PHYSICAL STATE

**16/16 devices confirmed** (`custom_fields.brick_id = BRK-B01`): 2 Spine Switch + 14 ToR Switch; fabric_domain `fabric_a` 8 / `fabric_b` 8. No discrepancy against the expected build.

| Device | Role | Type (U) | Platform | Rack | U | Face | Fabric | ASN | Loopback0 | Ifaces / cabled | Console port (cabled) | PSU ports (cabled) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| dub-b01-spine-a | Spine Switch | Nexus 9364C (2U) | Cisco NX-OS | DUB-B01-R01 | 41-42 | front | fabric_a | 65001 | 10.60.254.1/32 | 68 / 14 | Console rj-45 (0) | PSU1, PSU2 (0) |
| dub-b01-spine-b | Spine Switch | Nexus 9364C (2U) | Cisco NX-OS | DUB-B01-R02 | 41-42 | front | fabric_b | 65002 | 10.60.254.2/32 | 68 / 14 | Console rj-45 (0) | PSU1, PSU2 (0) |
| dub-b01-r03-tor-a | ToR Switch | Nexus 93180YC-FX3 (1U) | Cisco NX-OS | DUB-B01-R03 | 42 | front | fabric_a | 65111 | 10.60.254.11/32 | 56 / 2 | Console rj-45 (0) | PSU1, PSU2 (0) |
| dub-b01-r03-tor-b | ToR Switch | Nexus 93180YC-FX3 (1U) | Cisco NX-OS | DUB-B01-R03 | 41 | front | fabric_b | 65112 | 10.60.254.12/32 | 56 / 2 | Console rj-45 (0) | PSU1, PSU2 (0) |
| dub-b01-r04-tor-a / -b | ToR Switch | Nexus 93180YC-FX3 (1U) | Cisco NX-OS | DUB-B01-R04 | 42 / 41 | front | a / b | 65113 / 65114 | .13 / .14 | 56 / 2 each | rj-45 (0) | 2 (0) |
| dub-b01-r05-tor-a / -b | ToR Switch | Nexus 93180YC-FX3 (1U) | Cisco NX-OS | DUB-B01-R05 | 42 / 41 | front | a / b | 65115 / 65116 | .15 / .16 | 56 / 2 each | rj-45 (0) | 2 (0) |
| dub-b01-r06-tor-a / -b | ToR Switch | Nexus 93180YC-FX3 (1U) | Cisco NX-OS | DUB-B01-R06 | 42 / 41 | front | a / b | 65117 / 65118 | .17 / .18 | 56 / 2 each | rj-45 (0) | 2 (0) |
| dub-b01-r07-tor-a / -b | ToR Switch | Nexus 93180YC-FX3 (1U) | Cisco NX-OS | DUB-B01-R07 | 42 / 41 | front | a / b | 65119 / 65120 | .19 / .20 | 56 / 2 each | rj-45 (0) | 2 (0) |
| dub-b01-r08-tor-a / -b | ToR Switch | Nexus 93180YC-FX3 (1U) | Cisco NX-OS | DUB-B01-R08 | 42 / 41 | front | a / b | 65121 / 65122 | .21 / .22 | 56 / 2 each | rj-45 (0) | 2 (0) |
| dub-b01-r09-tor-a / -b | ToR Switch | Nexus 93180YC-FX3 (1U) | Cisco NX-OS | DUB-B01-R09 | 42 / 41 | front | a / b | 65123 / 65124 | .23 / .24 | 56 / 2 each | rj-45 (0) | 2 (0) |

Common to all 16 (live): site Dublin Private Data Centre, location Data Hall B, status active, native owner **Network Engineering**, operational_owner `network`, lifecycle_state `active`, commissioning_state `complete`, console_required `true`, management_method `network_console`, failure_domain `a`/`b` matching the fabric, tags include `brick`, `canary`, `fabric-a|b`, `managed-python`.

Not present on any of the 16: **primary_ip4 (0/16)**, **oob_ip (0/16)**, IP on `mgmt0` (0/16, interface exists, 1000base-t, mgmt_only), serial (0), asset tag (0), power_redundancy_class (0/16), cooling_method (0). Device airflow: only the 2 spines (`front-to-rear`, inherited from the Nexus 9364C type); 93180YC-FX3 type airflow is empty.

## 2. RACK CAPACITY

All racks: 42U, 4-post 19", rack type "Standard 42U 19-inch", starting unit 1, ascending, airflow `front-to-rear` (200/200), cooling_capability / cooling_capacity empty (0/200), **0 rack reservations**, 0 power feeds, 0 cooling feeds. Occupancy from the native rack elevation endpoint (half-U steps folded to whole U).

| Rack | Role | Failure domain | Commissioning | Occupied U | Free U | Devices |
|---|---|---|---|---|---|---|
| DUB-B01-R01 | Network | a | complete | 41, 42 | 40 | spine-a (2U) |
| DUB-B01-R02 | Network | b | complete | 41, 42 | 40 | spine-b (2U) |
| DUB-B01-R03..R07 | Compute | shared | complete | 41, 42 | 40 each | tor-a U42, tor-b U41 |
| DUB-B01-R08..R09 | Storage | shared | complete | 41, 42 | 40 each | tor-a U42, tor-b U41 |
| DUB-B01-R10 | Reserved | (empty) | not_started | - | 42 | none |
| DUB-A01-R01 (brownfield, not BRK) | Network | - | - | 18, 20, 41, 42 | 38 | dc-core-01/02, hypervisor-01/02 |
| DUB-A01-R08 (brownfield, not BRK) | Storage | - | - | 8, 9, 12, 13, 20 | 37 | hypervisor-03, storage-01/02 |

BRK-B01 total: 10 racks, 420 U, 18 U occupied (4.3 %), 402 U free.

**Candidate positions for the console servers (not final):**

| Candidate | Console Server A | Console Server B | For | Against |
|---|---|---|---|---|
| **C1 (preferred)** | DUB-B01-R01 U40 | DUB-B01-R02 U40 | Rack failure_domain `a`/`b` already matches Fabric A/B; directly below the spine of the same fabric; U40 free in both; Network-role racks | Console cables from ToR racks R03-R09 run cross-rack; uses the U a future 3rd 2U spine/expansion would want |
| C2 | DUB-B01-R10 U42 | DUB-B01-R10 U41 | Empty Reserved rack, no conflict at all | Both in one rack = **one failure domain** (breaks A/B separation); R10 is `not_started` / no failure_domain |
| C3 | DUB-B01-R10 U42 | DUB-B01-R01/R02 U40 | - | Asymmetric, no benefit |

Ambiguity that blocks a final choice: (a) whether U40 in R01/R02 should be held for spine expansion, (b) no rack reservations or PDU/cable-manager units are modelled, so "free" means "no device", not "physically clear". Decision requested before 18C-2.

PDU / power equipment already represented in racks: **none** (no PDU devices, no PDU role, 0 power outlets, 0 feeds).

## 3. NETWORK CABLING

- Cables: **28** total, all `smf-os2`, all `connected`, all labelled (`BRK-B01-A-01`, `BRK-B01-B-02`, ...), 56 terminations, all `dcim.interface`.
- 28/28 cables are BRK-B01 spine<->ToR links (each spine: 14 cabled; each ToR: Ethernet1/49 -> spine-a, Ethernet1/50 -> spine-b).
- Live trace sample: `dub-b01-r03-tor-a:Ethernet1/49` -> 1 segment -> `dub-b01-spine-a:Ethernet1/1`.
- No console, power, management (mgmt0) or brownfield cables exist. 0 front/rear ports (no patch panels), 0 cable bundles.

## 4. CONSOLE GAPS

| Item | Live | Gap |
|---|---|---|
| Console ports | 16 (rj-45, speed empty), only on the 16 BRK devices (from type templates "Console") | 0 cabled |
| Console server ports | **0** | none exist |
| Console-server-port templates | **0** on all 4 device types | no device type can act as a console server |
| Console Server role | exists (`console-server`), 0 devices | REUSE |
| Console server devices | **0** | - |
| Manufacturers | Cisco, Dell Technologies only | no console-server manufacturer |
| Management Switch role | exists, 0 devices | console server network uplink has nothing to land on |
| OOB addressing | 10.10.10.0/24 "Out-of-band management network", VLAN 110 OOB-MGMT, role Management; tag `oob` exists (unused) | REUSE for console-server management IPs |
| Brownfield console | dc-core-01/02 share the Nexus 93180YC-FX3 type but have **no** console port (created before templates were added); R650/ME5024 types have no templates | out of BRK-B01 scope |

Cable enum supports `cat6`/`cat6a`; console port and console-server-port type enum includes `rj-45`; required fields: ConsoleServerPort {device, name}, Cable {} (terminations).

## 5. POWER GAPS

| Item | Live | Gap |
|---|---|---|
| Power ports | 32 = 16 BRK devices x PSU1/PSU2, type `iec-60320-c14`, `maximum_draw`/`allocated_draw` empty on 32/32 | 0 cabled |
| Brownfield power ports | 7 brownfield devices have **0** power ports | out of BRK-B01 scope |
| Power outlets / outlet templates | 0 / 0 | no PDU can be represented |
| Power panels | **0** | - |
| Power feeds | **0** | - |
| PDU devices / PDU role | 0 / no role | - |
| power_redundancy_class (device CF) | empty on 23/23; choices include `dual_a_b` | fill-empty later |
| failure_domain (CF) | already applies to `dcim.powerfeed` (choices a, b, shared, independent, not_applicable) | REUSE for Feed A/B |

The model `Feed A -> Panel/PDU A -> Outlet A -> PSU1` / `Feed B -> Panel/PDU B -> Outlet B -> PSU2` **is supported** natively by NetBox 4.7.1: PowerPanel {name, site, location} -> PowerFeed {name, power_panel, rack, type primary/redundant, supply ac/dc, phase, voltage, amperage, max_utilization} -> cable -> PDU PowerPort (inlet) -> PowerOutlet (feed_leg A/B/C, linked to inlet) -> cable -> device PowerPort (PSU1/PSU2). It is **not representable today** only because no panel, feed, PDU type, PDU device or outlet exists.

Values that would need **clearly-labelled simulated values** later (no real electrical data exists in the project; none is invented here): feed voltage, amperage, phase, supply, max_utilization; PSU `maximum_draw` / `allocated_draw` (W); PDU inlet connector type and outlet count/type; panel names/location. All would carry a `SIMULATED` description and a change ticket.

## 6. COOLING CAPABILITY

**Correction to the Stage 18A/18B audit.** The gap analysis states "No native NetBox cooling object". The live 4.7.1 schema proves this is **wrong for this installation**. Native cooling objects exist (all currently empty):

| Endpoint | Required | Key fields / enums | Count |
|---|---|---|---|
| `dcim/cooling-sources` | name, site, type | type: chiller, cooling-tower, dry-cooler, crac, crah; status; fluid_type: water, water-glycol, dielectric, refrigerant; cooling_capacity (kW); location | 0 |
| `dcim/cooling-feeds` | cooling_source, name | rack, status, cooling_capacity (kW), max_flow + unit (lpm, m3ph, gpm) | 0 |
| `dcim/cooling-intakes` / `cooling-outflows` | device, name | liquid coupling type (uqd, uqdb, qdc, camlock, npt, bsp, proprietary), diameter, max_flow | 0 / 0 |
| `dcim/cooling-intake-templates` / `-outflow-templates` | name | device/module type templates | 0 / 0 |
| Rack fields | - | airflow (front-to-rear / rear-to-front), cooling_capability (air-only, hybrid, liquid-only), cooling_capacity (kW) | airflow 200/200, others 0/200 |
| Device / device-type fields | - | airflow (10 values), cooling_method (air, liquid, hybrid, immersion) | device airflow 2/23, cooling_method 0/23 |

Custom fields for cooling: none exist, and **none are needed**: the native model covers source -> feed -> rack capacity and device airflow/cooling method. Hot/cold aisle containment is the only concept without a native field (FUTURE, optional). Intakes/outflows are for liquid cooling and are NOT REQUIRED for air-cooled Nexus switches. Device airflow for the 93180YC-FX3 is SKU-dependent (port-side intake vs exhaust variants), so it must not be filled without a decision. Cooling is outside the 18C-2/18C-3 scope (FUTURE stage, e.g. 18C-4) and the 18A gap row must be re-scored.

## 7. WIRELESS STATUS

Wireless LAN groups 0, wireless LANs 0, wireless links 0, wireless interfaces 0, AP role none, AP device type none. The schema supports WirelessLANGroup {name, slug}, WirelessLAN {ssid}, WirelessLink {interface_a, interface_b}. Status remains **FUTURE / optional P2**. Any later demonstrator must sit in the management domain (separate VLAN/prefix, AP landing on a management switch, which does not exist yet) and must never attach to a Spine/ToR fabric port.

## 8. BROWNFIELD RISKS

1. **Shared device type**: Nexus 93180YC-FX3 is used by 14 ToRs **and** brownfield dc-core-01/02. Any change to the device type (airflow, power-port template draw values) silently changes the brownfield cores. Fill at device/component level only, never on the type.
2. **Template drift**: dc-core-01/02 have no console/power ports although their type has templates (templates only instantiate at device creation). A future brownfield phase must create components explicitly; 18C must not touch these devices.
3. **No OOB uplink target**: the Management Switch role has 0 devices, so the console servers' own network port cannot be cabled. Only the console-port side of the trace is achievable in 18C-2.
4. **No primary/management IP on BRK-B01 devices** (primary_ip4 0/16, mgmt0 IPs 0/16). The 18A gap row "BRK-B01 build" says "Set Loopback0 as primary_ip4" with stage "done", but the live value is 0/16: the row status label is inconsistent with its own action. Not in 18C scope; recorded for the gap analysis.
5. **No rack reservations**: U40 (R01/R02) is free but unprotected; 18C-2 can create the console servers directly, or create a reservation first (requires `user`).
6. **ToR racks failure_domain = shared**: power A/B is per-PDU inside the rack, so this is consistent, but feeds A/B must carry their own failure_domain (field already applies to `dcim.powerfeed`).
7. **R10 Reserved / not_started**: no failure_domain; placing both console servers there would collapse A/B into one domain.
8. **Power budget impossible today**: 32/32 power ports have no draw value; feed utilisation cannot be computed without simulated values.
9. **Brownfield racks DUB-A01-R01 / R08** mix core, compute and storage; excluded from 18C (BRK-B01 only).
10. No existing console/power cables, no name collisions with "cs"/"oob"/"pdu" names, change log stable at 4155: **no direct conflict** for 18C-2/18C-3 objects.

## 9. REUSE vs CREATE PLAN

| Object | 18C-2 Console | 18C-3 Power | Note |
|---|---|---|---|
| Site / location Data Hall B / BRK racks R01-R09 | REUSE | REUSE | |
| Rack R10 | NOT REQUIRED | FUTURE | no devices |
| Role Console Server | REUSE | - | 0 devices today |
| Role PDU | - | CREATE | none exists |
| Manufacturer for console server / PDU | CREATE (1) | CREATE (1, or same generic) | only Cisco, Dell exist |
| Console-server device type (1U, 16x rj-45 CSP, 2x PSU c14, 1x mgmt) | CREATE | - | model choice = decision |
| PDU device type (0U, 1 inlet + N C13 outlets) | - | CREATE | ratings SIMULATED |
| 16 console ports on BRK devices | REUSE | - | speed fill optional (FUTURE) |
| 32 PSU power ports on BRK devices | - | REUSE | draw values SIMULATED (fill-empty) |
| Console server devices A/B | CREATE (2) | - | |
| Console server ports | CREATE (auto from type: 32) | - | |
| Console cables | CREATE (16) | - | cat6, labelled |
| Console-server mgmt IP (10.10.10.0/24, VLAN 110) | CREATE optional (2) | - | |
| Console-server uplink cable | BLOCKED | - | no management switch |
| Power panels A/B | - | CREATE (2) | |
| Power feeds | - | CREATE (18) | R01-R09 x A/B |
| PDU devices | - | CREATE (18) | R01-R09 x A/B |
| Feed -> PDU cables | - | CREATE (18) | |
| Outlet -> PSU cables | - | CREATE (32 + 4) | +4 for console servers |
| CF failure_domain (powerfeed) / power_redundancy_class (device) | - | REUSE (fill-empty) | |
| CF console_required / management_method / failure_domain (device) | REUSE | - | already set on 16 |
| Owners DCO Operations / Network Engineering, contacts | REUSE | REUSE | |
| Tags `brick`, `canary`, `oob` | REUSE | REUSE | |
| Change tickets / journal (CHG-18C-2-n / CHG-18C-3-n) | REUSE mechanism | REUSE mechanism | 53-style gated apply |
| Cooling sources / feeds / rack cooling fields | FUTURE | FUTURE | native model exists |
| Brownfield console/power components | FUTURE | FUTURE | |
| Patch panels (front/rear ports) | NOT REQUIRED | NOT REQUIRED | P3 |
| Wireless | FUTURE | FUTURE | P2 optional |

## 10. PROPOSED 18C-2 CONSOLE ARCHITECTURE

```
BRK-B01
|-- Console Server A  (Fabric A / failure_domain a)  candidate DUB-B01-R01 U40
|     CSP 1  <- cat6 -> dub-b01-spine-a:Console
|     CSP 2-8 <- cat6 -> dub-b01-r03..r09-tor-a:Console
|     CSP 9-16 spare
`-- Console Server B  (Fabric B / failure_domain b)  candidate DUB-B01-R02 U40
      CSP 1  <- cat6 -> dub-b01-spine-b:Console
      CSP 2-8 <- cat6 -> dub-b01-r03..r09-tor-b:Console
      CSP 9-16 spare
```

Trace target: `Spine/ToR -> Console Port -> Cable -> Console Server Port -> Console Server -> Rack`. A losing fabric A keeps its console path via a server in a different rack/failure domain from fabric B.

Exact objects 18C-2 would create (subject to the placement and model decisions):

| # | Object | Count | Class |
|---|---|---|---|
| 1 | Manufacturer (console server vendor or generic "Simulated") | 1 | CREATE |
| 2 | Device type: 1U console server, 16 console-server-port templates (rj-45), 2 power-port templates (PSU1/PSU2, c14), 1 interface template (mgmt, 1000base-t, mgmt_only) | 1 (+19 templates) | CREATE |
| 3 | Devices `dub-b01-r01-cs-a`, `dub-b01-r02-cs-b` (role Console Server, Data Hall B, front, brick_id BRK-B01, failure_domain a/b, lifecycle/commissioning, owner, tags brick/oob) | 2 | CREATE |
| 4 | Console server ports (instantiated by the type) | 32 | CREATE (auto) |
| 5 | Power ports / mgmt interfaces on console servers (instantiated) | 4 / 2 | CREATE (auto, cabled in 18C-3) |
| 6 | Console cables ConsolePort <-> ConsoleServerPort, type cat6, labelled (e.g. `BRK-B01-CON-A-01`) | 16 | CREATE |
| 7 | OOB IPs in 10.10.10.0/24 on the cs mgmt interface + oob_ip | 2 | CREATE (optional, decision) |
| 8 | Journal entries / change_ticket CHG-18C-2-n | per object | REUSE mechanism |
| - | Console server uplink cable | 0 | BLOCKED (no management switch) |
| - | Console port speed (9600) on 16 ports | 0 | FUTURE (optional fill-empty) |

Gate: plan -> canary (1 cable: spine-a:Console <-> cs-a CSP1, then trace) -> apply remaining 15 -> verify (16/16 traces, idempotent re-plan = 0 ops, change log delta = expected).

## 11. PROPOSED 18C-3 POWER A/B ARCHITECTURE

```
Power Panel A (Data Hall B)                Power Panel B (Data Hall B)
  `-- Feed A-Rxx (primary, fd=a)             `-- Feed B-Rxx (redundant, fd=b)
        `-- PDU A-Rxx (0U, inlet)                  `-- PDU B-Rxx (0U, inlet)
              `-- Outlet n (leg A)                       `-- Outlet n (leg A)
                    `-- device PSU1                            `-- device PSU2
```
for every BRK rack R01-R09 (R10 FUTURE).

Exact objects 18C-3 would create:

| # | Object | Count | Class |
|---|---|---|---|
| 1 | Device role PDU | 1 | CREATE |
| 2 | Manufacturer for PDU (or reuse the generic one from 18C-2) | 0-1 | CREATE / REUSE |
| 3 | PDU device type: 0U, 1 power-port template (inlet, SIMULATED connector), N power-outlet templates (C13, feed_leg A, linked to inlet); N to be decided (>= 2 needed per rack) | 1 (+1+N templates) | CREATE |
| 4 | Power panels `DUB-DHB-PP-A`, `DUB-DHB-PP-B` (site, location Data Hall B) | 2 | CREATE |
| 5 | Power feeds A/B per rack R01-R09 (type primary/redundant, supply/phase/voltage/amperage/max_utilization **SIMULATED**, failure_domain a/b) | 18 | CREATE |
| 6 | PDU devices A/B per rack R01-R09 (0U, no U position) | 18 | CREATE |
| 7 | Power outlets / PDU inlets (instantiated by type) | 18xN / 18 | CREATE (auto) |
| 8 | Cables Feed -> PDU inlet (type power) | 18 | CREATE |
| 9 | Cables PDU-A outlet -> PSU1, PDU-B outlet -> PSU2 on 16 BRK devices | 32 | CREATE |
| 10 | Cables to console server PSU1/PSU2 (only if 18C-2 done) | 4 | CREATE |
| 11 | power_redundancy_class = `dual_a_b` on 16 (+2) devices; PSU maximum/allocated draw **SIMULATED** (fill-empty) | 16-18 / 32-36 | REUSE (fill-empty PATCH) |
| - | Brownfield devices (7, no power ports) | 0 | FUTURE |
| - | Rack R10 feeds/PDUs | 0 | FUTURE |

Gate: plan -> canary (one rack, e.g. DUB-B01-R03: 2 feeds, 2 PDUs, 4 cables, trace PSU1->Feed A and PSU2->Feed B) -> apply R01-R09 -> verify (every BRK PSU traces to a feed whose failure_domain matches PSU1=a / PSU2=b; no device has both PSUs on one feed; idempotent re-plan = 0).

### Decisions requested before 18C-2 / 18C-3

1. Console-server placement: C1 (R01 U40 / R02 U40, preferred) or another option.
2. Console-server vendor/model: real model vs generic "Simulated 1U 16-port console server" type.
3. Whether to assign OOB IPs from 10.10.10.0/24 now (uplink stays BLOCKED).
4. Owner of console servers and PDUs (Network Engineering vs DCO Operations).
5. PDU outlet count and the simulated electrical values set (voltage/amperage/phase/draw).
