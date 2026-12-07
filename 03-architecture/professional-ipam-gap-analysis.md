# Professional IPAM / DCIM Source-of-Truth Gap Analysis

Audit originated at Stage 18A; current checkpoint: **18I** (latest PASS final validation: `07-testing/processed/stage18i-hybrid-reconciliation-validation.json`). The Stage 18A result itself is preserved unchanged in `07-testing/processed/professional-ipam-audit-18a-baseline.json`.

AWS-inspired private data centre operations and network deployment prototype.
Audit of the **live** NetBox 4.7.1 API, read-only (178 GET calls; change log 6469 → 6469, unchanged = True).
Report source: `05-automation/52-professional-sot-audit.py` (run 2026-12-07T07:41:25.279005+00:00). Machine-readable twin: `07-testing/processed/professional-ipam-audit.json`.

Status: IMPLEMENTED · PARTIAL · MISSING · NOT REQUIRED · FUTURE · UNDEFINED. Priority: P0 authoritative IPAM integrity · P1 operational DCO/GND · P2 professional enhancement · P3 cloud/future.

IMPLEMENTED for an operational workflow requires executable logic and/or evidence of a state transition; a custom field alone is never counted as implementation.

## 1. Live object counts

| Area | Objects (count) |
|---|---|
| dcim | regions 1, site-groups 1, sites 2, locations 2, rack-groups 20, rack-roles 5, rack-types 1, racks 200, rack-reservations 0, manufacturers 3, device-types 13, module-types 0, device-roles 14, platforms 1, devices 61, modules 0, interfaces 1009, front-ports 40, rear-ports 6, console-ports 16, console-server-ports 32, power-ports 62, power-outlets 216, power-panels 2, power-feeds 18, cables 140, virtual-chassis 0, inventory-items 23, mac-addresses 0, cooling-sources 2, cooling-feeds 18, cooling-intakes 0, cooling-outflows 0 |
| tenancy | tenant-groups 0, tenants 0, contact-groups 0, contact-roles 3, contacts 3, contact-assignments 132 |
| ipam | rirs 2, aggregates 1, roles 10, vrfs 1, route-targets 0, asn-ranges 1, asns 16, prefixes 54, ip-ranges 10, ip-addresses 221, vlan-groups 1, vlans 10, services 0, fhrp-groups 0 |
| wireless | wireless-lan-groups 0, wireless-lans 0, wireless-links 0 |
| circuits | providers 1, circuits 2 |
| virtualization | clusters 0, virtual-machines 0 |
| vpn | tunnels 0, l2vpns 0 |
| extras | tags 14, custom-fields 34, custom-field-choice-sets 21, config-contexts 1, config-templates 1, journal-entries 1360, saved-filters 0, export-templates 0, custom-links 0, event-rules 0, webhooks 0, scripts 0 |
| core | object-changes 6469, data-sources 0, jobs 4100 |
| users | owners 3, owner-groups 1 |

## 2. Can the Source of Truth answer it?

| # | Question | Answerable | Evidence |
|---|---|---|---|
| 1 | What address space exists? | YES | 54 prefixes under aggregate(s) ['10.0.0.0/8'] (RIR RFC 1918) + VRF DUB-FABRIC-UNDERLAY |
| 2 | What is allocated? | YES | 221 IPs; status {'active': 221} |
| 3 | What is available? | YES | available-ips / available-prefixes (limit=0) |
| 4 | What is reserved? | YES | reserved prefixes ['10.60.0.0/16', '10.70.0.0/16', '10.100.0.0/16', '10.100.0.0/20', '10.110.0.0/16']; reserved IP ranges 10 |
| 5 | What is utilisation? | YES | native get_utilization(); containers correctly typed |
| 6 | Who owns it? | YES | native owner: devices 61/61, prefixes 54/54, racks 200/200; contacts 3 |
| 7 | What service/environment uses it? | PARTIAL | prefix/VLAN roles 53/54; prefix environment 54/54 {'simulated_lab': 54}; no service objects / service catalogue |
| 8 | Which site/location/rack/device? | YES | devices placed; prefixes scoped 54/54 |
| 9 | Which VLAN? | YES | 10/10 global leaves |
| 10 | Which VRF? | YES | DUB-FABRIC-UNDERLAY / global |
| 11 | Which Brick? | YES | devices 16/16; racks 10/10; prefixes 30/30 |
| 12 | Which Fabric? | YES | devices fabric_domain + tags; underlay prefixes 33/33 |
| 13 | Which ASN? | YES | bgp_asn relational field on 16 devices |
| 14 | Which lifecycle state? | YES | devices with lifecycle 61/61; prefixes via native status |
| 15 | Which operational owner? | YES | devices 61/61; BRK-B01 racks with owner field |
| 16 | Which automation mechanism? | YES | devices 61/61; prefixes 54/54 |
| 17 | Can conflicts be prevented? | YES | ENFORCE_GLOBAL_UNIQUE + VRF enforce_unique (T04) |
| 18 | Can allocation history be traced? | YES (no per-person actor) | 6469 changes, 1 user; journal 1360; change refs on 54 prefixes |
| 19 | Can release/reallocation be traced? | YES | T08/T09 change-log evidence |
| 20 | Can declared state be reproduced? | YES (IPAM subset) | T10 identical cold rebuilds |

## 3. Gap analysis

| Component | Expected professional capability | Current NetBox state | Status | Evidence | Risk | Recommended action | Priority | Stage |
|---|---|---|---|---|---|---|---|---|
| **Address-space root (RIR / aggregates)** (IPAM) | RFC 1918 aggregate(s) under an RIR so all space is accounted from a root | RIRs: ['RFC 1918', 'RFC 6996 Private ASN']; aggregates: ['10.0.0.0/8'] | IMPLEMENTED | ipam/aggregates count=1; ipam/rirs count=2 | Space outside 10/8 or across VRFs is not accountable from one root | Create RFC1918 RIR + 10.0.0.0/8 aggregate; keep 10.0.0.0/8 container | P0 | done |
| **Prefix hierarchy & status semantics** (IPAM) | containers=container, leaves=active, future=reserved, hierarchy consistent per VRF | status {'container': 10, 'active': 39, 'reserved': 5}; containers marked active: []; pools: 1 | IMPLEMENTED | ipam/prefixes status / is_pool / children | Active /16 and /27 containers count as allocations and distort utilisation/available space | Set 10.60.0.0/16, 10.70.0.0/16, 10.60.1.64/27, 10.70.1.64/27, 10.60.254.0/23 to container (or mark pool) after canary | P0 | done |
| **Underlay space vs corporate root** (IPAM) | Every block accounted once; cross-VRF reuse explicit | underlay /16 without a global reservation: [] | IMPLEMENTED | global reserved prefixes vs VRF DUB-FABRIC-UNDERLAY /16 | 10.60/16 and 10.70/16 exist only in DUB-FABRIC-UNDERLAY; the global 10.0.0.0/8 container does not show them as consumed -> could be re-allocated globally | Add global 'reserved' placeholders (or aggregate-level accounting) for 10.60.0.0/16 and 10.70.0.0/16 | P0 | done |
| **Prefix role / purpose** (IPAM) | Every prefix has a role (mgmt, compute, storage, underlay-p2p, loopback, ...) | roles defined 10; prefixes with role 53/54 (root 10.0.0.0/8 intentionally role-less); VLANs with role 10/10 | IMPLEMENTED | ipam/roles count=10; prefix.role / vlan.role | Purpose only in free-text description; not queryable or enforceable | Create IPAM roles and assign to all 51 prefixes | P0 | done |
| **Prefix ownership / tenant / environment** (IPAM) | Owner (tenant/contact) and environment per prefix | owner 54/54; administrative_domain (owner group) 54/54; environment 54/54; lifecycle (native status) 54/54; change reference 54/54; role 53/54 (root intentionally role-less); environments {'simulated_lab': 54}; tenants 0 (tenancy NOT REQUIRED: single administrative domain = native owner group) | IMPLEMENTED | prefix.owner + owner.group; prefix custom field environment; prefix.status; change_ticket; 07-testing/raw/stage18d/18d0-* | Single environment (simulated_lab): the field is ready for production/non-production when they exist | - | P0 | done |
| **Prefix scope (site / location)** (IPAM) | Prefixes scoped to site/location | prefixes with scope 54/54 | IMPLEMENTED | prefix.scope_type / scope_id | Site/location association of address space not answerable | Scope prefixes to Dublin site | P0 | done |
| **Brick / Fabric tagging of address space** (IPAM) | brick_id / fabric_domain on underlay prefixes | underlay prefixes with fabric_domain 33/33; BRK-B01 prefixes with brick_id 30/30 | IMPLEMENTED | prefix custom_fields fabric_domain / brick_id | BRK/fabric of a prefix not queryable | Populate brick_id and fabric_domain on the 33 underlay prefixes | P0 | done |
| **Utilisation** (IPAM) | Native, correct utilisation per prefix | native utilisation captured: True; e.g. 10.20.30.0/24 = ['active', 47.2441] | IMPLEMENTED | Prefix.get_utilization() via nbshell; T07 validated 47.2441 % | Container status errors distort parent figures | Fix container status (above) | P0 | done |
| **Available-address answer** (IPAM) | available-ips / available-prefixes endpoints | available IPs per global /24: {'10.10.10.0/24': 221, '10.10.20.0/24': 242, '10.10.30.0/24': 243, '10.20.10.0/24': 245, '10.20.20.0/24': 245, '10.20.30.0/24': 125, '10.30.10.0/24': 245, '10.30.20.0/24': 245, '10.40.10.0/24': 245, '10.50.10.0/24': 245} | IMPLEMENTED | GET available-ips limit=0 (T07 pagination pitfall documented) | Default page of 50 misleads clients | Always use limit=0 in automation | P0 | done |
| **Reservation semantics** (IPAM) | Reserved prefixes AND reserved IP ranges / IPs (gateways, VIPs, DHCP) | reserved prefixes ['10.60.0.0/16', '10.70.0.0/16', '10.100.0.0/16', '10.100.0.0/20', '10.110.0.0/16']; reserved IP ranges 10 (gateway/infra .1-.9, not utilised) | IMPLEMENTED | ipam/ip-ranges count=10; reserved prefixes | Gateway/infra addresses can be handed out by next-available | Create reserved IP ranges (.1-.9 gateway/infra) on each /24; mark gateways | P0 | done |
| **Duplicate / conflict prevention** (IPAM) | Duplicates rejected at write time | duplicates in same VRF now: 0 | IMPLEMENTED | ENFORCE_GLOBAL_UNIQUE=True; VRF enforce_unique; T04 HTTP 400 | - | - | P0 | done |
| **Config context scope** (Configuration) | Context scoped to the devices it describes | 'BRK-B01 Routing Intent': criteria ['tags'] tags=['canary'] (scope present since context creation; 18A reported it unscoped because the audit ignored string-valued tags) | IMPLEMENTED | extras/config-contexts assignment criteria | BRK-B01 routing intent is inherited by brownfield hypervisors/storage/core | Scope context to tag 'brick' or platform Cisco NX-OS (canary first) | P1 | done |
| **Contacts / ownership** (DCIM) | Contacts and contact assignments to sites, racks, devices, prefixes | owners ['DCO Operations', 'Network Deployment (GND)', 'Network Engineering']; functional contacts 3; assignments {'dcim.site': 1, 'dcim.device': 121, 'dcim.rack': 10}; devices with owner 61/61 and contact 61/61; racks with owner 200/200 | IMPLEMENTED | users/owners=3; tenancy/contacts=3; tenancy/contact-assignments | No escalation path; ownership is only a select value on 16 devices | Create contact roles/contacts (Network, DCO, DCEO) and assign | P1 | done |
| **Rack metadata** (DCIM) | brick_id / owner / commissioning on racks | BRK-B01 racks with brick_id 10/10; racks with owner 200/200 | IMPLEMENTED | rack custom_fields + rack.owner | Rack-level Brick/ownership not queryable | Populate brick_id/operational_owner/commissioning_state on DUB-B01 racks | P1 | done |
| **Brownfield device metadata** (DCIM) | Every device has lifecycle/owner/criticality | brownfield missing lifecycle/owner []; devices missing criticality (business input pending) ['dc-core-01', 'dc-core-02', 'dub-b01-r01-cs-a', 'dub-b01-r01-oob-sw-a', 'dub-b01-r01-pdu-a', 'dub-b01-r01-pdu-b', 'dub-b01-r02-cs-b', 'dub-b01-r02-oob-sw-b', 'dub-b01-r02-pdu-a', 'dub-b01-r02-pdu-b', 'dub-b01-r03-pdu-a', 'dub-b01-r03-pdu-b', 'dub-b01-r04-pdu-a', 'dub-b01-r04-pdu-b', 'dub-b01-r05-pdu-a', 'dub-b01-r05-pdu-b', 'dub-b01-r06-pdu-a', 'dub-b01-r06-pdu-b', 'dub-b01-r07-pdu-a', 'dub-b01-r07-pdu-b', 'dub-b01-r08-pdu-a', 'dub-b01-r08-pdu-b', 'dub-b01-r09-pdu-a', 'dub-b01-r09-pdu-b', 'hypervisor-01', 'hypervisor-02', 'hypervisor-03', 'storage-01', 'storage-02'] | PARTIAL | device custom_fields (brownfield tag) | 7 of 23 devices cannot answer owner / lifecycle / criticality | Populate the 7 brownfield devices (no overwrite of existing values) | P1 | 18B |
| **Asset identity** (DCIM) | Serial / asset tag for replacement workflows | operational scope (20 BRK-B01 operational + 2 simulated test assets): native asset_tag synthetic SIM-AT-* 22/22, asset_identity_source=simulated 22/22; real serials 0/61 (never faked); all devices with asset tag 36/61 (brownfield + PDUs without identity) | PARTIAL | 07-testing/raw/stage18d/ (18d0-*, 18d-*, 18d5-*), 07-testing/raw/stage18e/ (18e-*, 18de-final-validation-*); 07-testing/processed/stage18d-operational-validation.json, stage18e-failure-validation.json | Identity is synthetic: RMA cannot reference a real unit; brownfield/PDUs have none | Real vendor serials when hardware exists; asset identity for brownfield and PDUs | P1 | 18D |
| **BRK-B01 build** (DCIM) | 2 spines + 14 ToRs, Fabric A/B, platform, metadata | spines 2, ToRs 14, fabric {'fabric_a': 8, 'fabric_b': 8}, platform 16/16, metadata complete 16/16 | IMPLEMENTED | dcim/devices brick_id=BRK-B01 | Primary IP not set | Set Loopback0 as primary_ip4 on 16 BRK devices | P1 | done |
| **Change log** (Governance) | Immutable change history with actor | 6469 changes, 1 user(s), 3762 requests | PARTIAL | core/object-changes | One shared API identity: who changed what is not attributable to a person | Per-operator tokens / service accounts | P1 | 18B |
| **Journal** (Governance) | Operational notes on objects (incidents, maintenance) | journal entries 1360 (written by governed automation applies) | IMPLEMENTED | extras/journal-entries=1360 | No operational narrative attached to assets | Write journal entries from workflows | P1 | done |
| **Custom-field schema** (Governance) | Governance fields defined and enforced | 34 fields, required 0, 21 choice sets | PARTIAL | extras/custom-fields | All optional -> incomplete records accepted | Make core fields required after backfill; add validation | P1 | 18B |
| **Change references on governed objects** (Governance) | Each governed change carries a change reference | prefixes with change_ticket 54/54; change_ticket object types ['dcim.device', 'circuits.circuit', 'ipam.asn', 'ipam.aggregate', 'ipam.prefix', 'ipam.iprange', 'dcim.rack', 'ipam.vlan', 'dcim.cable', 'ipam.ipaddress', 'dcim.powerpanel', 'dcim.powerfeed', 'dcim.coolingsource', 'dcim.coolingfeed'] | IMPLEMENTED | extras/custom-fields change_ticket; object custom_fields | Changes cannot be tied to an approved change | change_ticket on prefix/IP/rack/ASN objects, set by each governed apply | P1 | done |
| **IP address ownership / DNS** (IPAM) | IP has owner/tenant and DNS name | IPs with tenant 0/221, with dns_name 0 | MISSING | ip.tenant / dns_name empty | Owner of an individual address only via device assignment | Populate dns_name for infrastructure IPs; tenant where unassigned | P1 | 18B |
| **Allocation / release / reuse history** (IPAM) | Every allocation and release traceable | object changes 6469; IP deletes logged 250 | IMPLEMENTED | core/object-changes; T08/T09 10/10 traced | Single API user -> no per-person attribution; no change ticket on IPAM objects | Per-person tokens; change_ticket field on prefix/IP | P1 | done |
| **Operational health state** (Operations) | Executable workflow with evidence of state transitions | health_state on 22/22 operational-scope assets (healthy 22/22); transitions driven by the 18E workflows; separate from lifecycle_state and commissioning_state; brownfield not in scope. SIMULATED: synthetic monitoring fixture, simulated J5-style TT in the SoT (no ITSM), SIMULATED_REMEDIATION. | IMPLEMENTED | 07-testing/raw/stage18d/ (18d0-*, 18d-*, 18d5-*), 07-testing/raw/stage18e/ (18e-*, 18de-final-validation-*); 07-testing/processed/stage18d-operational-validation.json, stage18e-failure-validation.json | Simulation: inputs and tickets are synthetic | - | P1 | done |
| **Console Server** (Operations) | Executable workflow with evidence of state transitions | 2 BRK-B01 console servers (commissioning deployment -> complete) (gated plan/canary/apply/verify with state-transition evidence) | IMPLEMENTED | 07-testing/raw/stage18c/ (18c2-*, 18c3-*, 18c4-*, 18c5-*); 07-testing/processed/stage18c-physical-connectivity.json | - | - | P1 | done |
| **Console Server Ports** (Operations) | Executable workflow with evidence of state transitions | 32 console server ports (gated plan/canary/apply/verify with state-transition evidence) | IMPLEMENTED | 07-testing/raw/stage18c/ (18c2-*, 18c3-*, 18c4-*, 18c5-*); 07-testing/processed/stage18c-physical-connectivity.json | - | - | P1 | done |
| **Console cabling** (Operations) | Executable workflow with evidence of state transitions | BRK-B01 network console ports cabled 16/16, traced 16/16 (gated plan/canary/apply/verify with state-transition evidence) | IMPLEMENTED | 07-testing/raw/stage18c/ (18c2-*, 18c3-*, 18c4-*, 18c5-*); 07-testing/processed/stage18c-physical-connectivity.json | - | - | P1 | done |
| **Redundant Power A/B** (Operations) | Executable workflow with evidence of state transitions | PSUs cabled 40/40; traced PSU1->A 20/20, PSU2->B 20/20; PDU commissioning complete (gated plan/canary/apply/verify with state-transition evidence) | IMPLEMENTED | 07-testing/raw/stage18c/ (18c2-*, 18c3-*, 18c4-*, 18c5-*); 07-testing/processed/stage18c-physical-connectivity.json | - | - | P1 | done |
| **Break-Fix TT** (Operations) | Executable workflow with evidence of state transitions | Break-Fix opened/diagnosed/remediated/validated in 4 scenarios; tickets ['TT-18E-0001', 'TT-18E-0002', 'TT-18E-0003', 'TT-18E-0004', 'TT-18F-0001']; open []. SIMULATED: synthetic monitoring fixture, simulated J5-style TT in the SoT (no ITSM), SIMULATED_REMEDIATION. | IMPLEMENTED | 07-testing/raw/stage18d/ (18d0-*, 18d-*, 18d5-*), 07-testing/raw/stage18e/ (18e-*, 18de-final-validation-*); 07-testing/processed/stage18d-operational-validation.json, stage18e-failure-validation.json | Simulation: inputs and tickets are synthetic | - | P1 | done |
| **J5-style priority TT** (Operations) | Executable workflow with evidence of state transitions | project-defined priority TT (severity x criticality matrix, states OPEN..CLOSED), one journal entry per transition. SIMULATED: synthetic monitoring fixture, simulated J5-style TT in the SoT (no ITSM), SIMULATED_REMEDIATION. | IMPLEMENTED | 07-testing/raw/stage18d/ (18d0-*, 18d-*, 18d5-*), 07-testing/raw/stage18e/ (18e-*, 18de-final-validation-*); 07-testing/processed/stage18d-operational-validation.json, stage18e-failure-validation.json | Simulation: inputs and tickets are synthetic | - | P1 | done |
| **Morpheus-style readiness gate** (Operations) | Executable workflow with evidence of state transitions | generic readiness gate (10 applicability-aware checks); READY 22/22; gate blocked READY while TT open/health not healthy. SIMULATED: synthetic monitoring fixture, simulated J5-style TT in the SoT (no ITSM), SIMULATED_REMEDIATION. | IMPLEMENTED | 07-testing/raw/stage18d/ (18d0-*, 18d-*, 18d5-*), 07-testing/raw/stage18e/ (18e-*, 18de-final-validation-*); 07-testing/processed/stage18d-operational-validation.json, stage18e-failure-validation.json | Simulation: inputs and tickets are synthetic | - | P1 | done |
| **DIMM failure workflow** (Operations) | Executable workflow with evidence of state transitions | SIMULATED DIMM ECC on simulated compute asset: failure -> TT -> authorised replacement -> RTS -> closed. SIMULATED: synthetic monitoring fixture, simulated J5-style TT in the SoT (no ITSM), SIMULATED_REMEDIATION. | IMPLEMENTED | 07-testing/raw/stage18d/ (18d0-*, 18d-*, 18d5-*), 07-testing/raw/stage18e/ (18e-*, 18de-final-validation-*); 07-testing/processed/stage18d-operational-validation.json, stage18e-failure-validation.json | Simulation: inputs and tickets are synthetic | - | P1 | done |
| **Media failure workflow** (Operations) | Executable workflow with evidence of state transitions | SIMULATED media failure on simulated storage asset: degraded -> TT -> authorised replacement -> RTS -> closed. SIMULATED: synthetic monitoring fixture, simulated J5-style TT in the SoT (no ITSM), SIMULATED_REMEDIATION. | IMPLEMENTED | 07-testing/raw/stage18d/ (18d0-*, 18d-*, 18d5-*), 07-testing/raw/stage18e/ (18e-*, 18de-final-validation-*); 07-testing/processed/stage18d-operational-validation.json, stage18e-failure-validation.json | Simulation: inputs and tickets are synthetic | - | P1 | done |
| **Network failure workflow** (Operations) | Executable workflow with evidence of state transitions | SIMULATED uplink failure signal on one BRK-B01 ToR: SoT correlation interface->cable->peer->ASN->/31; no cabling/routing/config change. SIMULATED: synthetic monitoring fixture, simulated J5-style TT in the SoT (no ITSM), SIMULATED_REMEDIATION. | IMPLEMENTED | 07-testing/raw/stage18d/ (18d0-*, 18d-*, 18d5-*), 07-testing/raw/stage18e/ (18e-*, 18de-final-validation-*); 07-testing/processed/stage18d-operational-validation.json, stage18e-failure-validation.json | Simulation: inputs and tickets are synthetic | - | P1 | done |
| **Replacement lifecycle** (Operations) | Executable workflow with evidence of state transitions | REQUESTED -> AUTHORIZED -> REPAIR_OR_REPLACEMENT -> VALIDATING -> RETURN_TO_SERVICE; unauthorised attempt BLOCKED_BY_POLICY with 0 HTTP calls; originals retained (decommissioning), never deleted. SIMULATED: synthetic monitoring fixture, simulated J5-style TT in the SoT (no ITSM), SIMULATED_REMEDIATION. | IMPLEMENTED | 07-testing/raw/stage18d/ (18d0-*, 18d-*, 18d5-*), 07-testing/raw/stage18e/ (18e-*, 18de-final-validation-*); 07-testing/processed/stage18d-operational-validation.json, stage18e-failure-validation.json | Simulation: inputs and tickets are synthetic | - | P1 | done |
| **Service ownership** (Operations) | Executable workflow with evidence of state transitions | native owners + functional contacts on devices/prefixes/racks; no service objects or service catalogue | PARTIAL | users/owners; tenancy/contact-assignments | Operational claims cannot be demonstrated | Implement as Stage 18C+ workflow (after physical model) | P1 | 18B |
| **Monitoring integration** (Operations) | Executable workflow with evidence of state transitions | deterministic SIMULATED_MONITORING event model (event_id, timestamp, device, component, event_type, severity, observed_state, source, correlation_key) ingested into SoT health/TT with de-duplication by correlation key; no live monitoring system or telemetry | PARTIAL | 05-automation/config/stage18e-monitoring-events.json; 07-testing/raw/stage18d/ (18d0-*, 18d-*, 18d5-*), 07-testing/raw/stage18e/ (18e-*, 18de-final-validation-*); 07-testing/processed/stage18d-operational-validation.json, stage18e-failure-validation.json | No live signal: health reflects fixtures only | Connect a real monitoring source (alerts -> event model) | P1 | 18D |
| **Return-to-service validation** (Operations) | Executable workflow with evidence of state transitions | health checks + readiness gate PASS required before RETURN_TO_SERVICE, TT RESOLVED, TT CLOSED. SIMULATED: synthetic monitoring fixture, simulated J5-style TT in the SoT (no ITSM), SIMULATED_REMEDIATION. | IMPLEMENTED | 07-testing/raw/stage18d/ (18d0-*, 18d-*, 18d5-*), 07-testing/raw/stage18e/ (18e-*, 18de-final-validation-*); 07-testing/processed/stage18d-operational-validation.json, stage18e-failure-validation.json | Simulation: inputs and tickets are synthetic | - | P1 | done |
| **PSU / power-redundancy failure workflow** (Operations) | Single-PSU failure handled with failure-domain awareness | SIMULATED PSU-A input loss on a dual A/B device: serviceable via PSU-B, health degraded, readiness not_ready until A/B redundancy restored and validated; Power A/B topology unchanged. SIMULATED: synthetic monitoring fixture, simulated J5-style TT in the SoT (no ITSM), SIMULATED_REMEDIATION. | IMPLEMENTED | 07-testing/raw/stage18d/ (18d0-*, 18d-*, 18d5-*), 07-testing/raw/stage18e/ (18e-*, 18de-final-validation-*); 07-testing/processed/stage18d-operational-validation.json, stage18e-failure-validation.json | Simulation only | - | P1 | done |
| **Console server & console cabling** (Physical) | Console server device, console server ports, console cables | BRK-B01: console servers 2; network console ports cabled 16/16; console server ports 32; 18C-4 traced console paths 16/16 (validation PASS); brownfield not in scope | IMPLEMENTED | 07-testing/raw/stage18c/ (18c2-*, 18c3-*, 18c4-*, 18c5-*); 07-testing/processed/stage18c-physical-connectivity.json | - | Brownfield console model (future brownfield phase) | P1 | done |
| **Power A/B** (Physical) | Power panels, feeds A/B, PDU outlets, PSU1->A / PSU2->B | panels 2, feeds 18, outlets 216; BRK-B01 operational PSUs cabled 40/40; power_redundancy_class dual_a_b 20/20; 18C-4 PSU1->A 20/20, PSU2->B 20/20; electrical values SIMULATED; brownfield power ports 0 (not modelled) | IMPLEMENTED | 07-testing/raw/stage18c/ (18c2-*, 18c3-*, 18c4-*, 18c5-*); 07-testing/processed/stage18c-physical-connectivity.json | Simulated ratings: utilisation/budget cannot be computed (no PSU draw) | Real ratings + PSU draw when known; brownfield power model | P1 | done |
| **ASN model** (Routing) | ASN range, unique ASNs, relational binding to devices | range [{'name': 'DUB Private Fabric ASN Range', 'start': 65000, 'end': 65199}]; 16 ASNs; devices with bgp_asn 16/16; ASNs linked to site 16/16; non-uniform descriptions [] | IMPLEMENTED | ipam/asns sites/description; device custom_field bgp_asn (object -> ipam.asn) | ASN<->device binding only in JSON; ASN 65111 description non-uniform; no site link | Add device 'bgp_asn' (object custom field -> ipam.asn) and link ASNs to site; align 65111 description | P1 | done |
| **Config template** (Configuration) | Template bound to platform | [{'name': 'Cisco NX-OS BRK Fabric', 'chars': 1327, 'data_source': None}] via platform ['Cisco NX-OS'] | IMPLEMENTED | extras/config-templates; platform.config_template | Template stored inline (no data source / Git) | Move template to a Git data source | P2 | done |
| **Config rendering** (Configuration) | Render candidate configs from SoT | 16 rendered configs frozen; validation evidence present | IMPLEMENTED | 08-evidence/rendered-configs/brk-b01-full/brick-b01-full-render-validation.json | Not re-run in 18A (POST) | - | P2 | done |
| **Organisation hierarchy** (DCIM) | Region / site group / site / locations | ['Ireland'] / ['DUB-SOUTH'] / ['Dublin Private Data Centre', 'SIM Remote Data Centre'] / ['Data Hall A', 'Data Hall B'] | IMPLEMENTED | dcim/regions,site-groups,sites,locations | Site facility/physical address empty | Fill site facility and address | P2 | done |
| **Racks** (DCIM) | All racks modelled with role, group, location, type | 200 racks; roles {'Network': 40, 'Compute': 100, 'Storage': 40, 'Reserved': 20}; 20 groups | IMPLEMENTED | dcim/racks | - | - | P2 | done |
| **Rack occupancy** (DCIM) | Device placement with U positions | 13 racks used; 42/8400 U (0.5 %); duplicate positions [] | IMPLEMENTED | device.rack/position | - | - | P2 | done |
| **Tags** (Governance) | Tags used consistently | {'brick': 38, 'brownfield': 7, 'canary': 16, 'critical': 2, 'fabric-a': 8, 'fabric-b': 8, 'managed-ansible': 0, 'managed-python': 38, 'managed-terraform': 0, 'oob': 4, 'replacement-controlled': 16, 'research': 16, 'sim-dci': 53, 'simulated-test-asset': 2} | PARTIAL | extras/tags | managed-terraform/ansible, oob, brownfield unused | Use or retire unused tags | P2 | 18B |
| **Event-driven automation** (Governance) | Webhooks / event rules / scripts | event rules 0, webhooks 0, scripts 0 | MISSING | extras/event-rules=0 | SoT changes trigger nothing | Event rule -> webhook for ticket/monitoring sync | P2 | 18D |
| **Prefix <-> VLAN** (IPAM) | Each L2 subnet bound to its VLAN | prefixes with VLAN: 10 (all 10 global /24 leaves) | IMPLEMENTED | prefix.vlan populated on 10/10 /24 leaves | - | Add VLAN roles (none defined) | P2 | done |
| **Prefix <-> VRF** (IPAM) | Routed domains in VRFs with uniqueness enforced | VRFs: [{'name': 'DUB-FABRIC-UNDERLAY', 'rd': None, 'enforce_unique': True}]; route-targets: 0 | IMPLEMENTED | ipam/vrfs enforce_unique=True; 33 underlay prefixes in VRF | No RD (acceptable for a single underlay VRF) | Optional RD / route targets when overlay VRFs are added | P2 | done |
| **Declared-state reproducibility** (IPAM) | SoT export rebuildable deterministically | T10: two cold rebuilds identical, re-apply created 0 | IMPLEMENTED | 07-testing/raw/t10-rebuild-result.json | Scope: controlled IPAM subset only | Extend export to DCIM/routing objects | P2 | done |
| **High-speed optic failure workflow** (Operations) | Optic failure -> TT -> authorised replacement -> validation -> RTS | SIMULATED optic degradation on DCI path A: SoT correlation (interface/optic/patch/circuit/remote end), serviceable via path B, unauthorised replacement BLOCKED (0 HTTP calls), authorised replacement, TX/RX fixture + expected neighbour + path traces validated, READY, RTS, CLOSED (18E state machine reused) SIMULATED / CONCEPTUAL academic model (fictitious provider, synthetic channels, fixture measurements). | IMPLEMENTED | 07-testing/raw/stage18f/ (18f-*, 18f-final-validation-*); 07-testing/processed/stage18f-physical-media-dci-validation.json; 03-architecture/stage18f-physical-media-optical-dci.md | Simulation only | - | P2 | done |
| **DCI provider circuits / cross-connect** (Optical/DCI) | Provider, circuits, A/Z terminations, demarcation and cross-connect | provider SIM-CARRIER-A, circuits SIM-DCI-PRIMARY / SIM-DCI-SECONDARY, site-terminated A/Z with native xconnect_id / pp_info, cabled to DWDM line ports SIMULATED / CONCEPTUAL academic model (fictitious provider, synthetic channels, fixture measurements). | IMPLEMENTED | 07-testing/raw/stage18f/ (18f-*, 18f-final-validation-*); 07-testing/processed/stage18f-physical-media-dci-validation.json; 03-architecture/stage18f-physical-media-optical-dci.md | Simulation: no real carrier data | - | P2 | done |
| **Dual-path DCI traceability** (Optical/DCI) | Two independently traceable DCI paths | paths A/B traced natively (router -> patching -> muxponder -> DWDM channel -> circuit -> remote end), no shared device/circuit/channel; route diversity is a simulated assumption SIMULATED / CONCEPTUAL academic model (fictitious provider, synthetic channels, fixture measurements). | IMPLEMENTED | 07-testing/raw/stage18f/ (18f-*, 18f-final-validation-*); 07-testing/processed/stage18f-physical-media-dci-validation.json; 03-architecture/stage18f-physical-media-optical-dci.md | Diversity assumed, not engineered | - | P2 | done |
| **Optical validation metadata** (Optical/DCI) | TX/RX, range, inspection, polarity, loss, expected vs observed neighbour | one link: SIMULATED fixture values (TX/RX/range/loss/inspection/polarity) + expected neighbour derived from the SoT path vs fixture LLDP observation; never live telemetry | PARTIAL | 07-testing/raw/stage18f/ (18f-*, 18f-final-validation-*); 07-testing/processed/stage18f-physical-media-dci-validation.json; 03-architecture/stage18f-physical-media-optical-dci.md | Fixture values only | Ingest real DOM/LLDP data | P2 | 18B |
| **Interface cabling** (Physical) | All fabric links cabled and traceable | 140 cables {'smf-os2': 42, 'cat6': 36, 'power': 62}; labelled 140; trace {'interface': 'dub-b01-r01-cs-a:mgmt0', 'segments': 1, 'far_end': 'dub-b01-r01-oob-sw-a:GigabitEthernet1/0/9'} | IMPLEMENTED | dcim/cables + interfaces/{id}/trace | Only spine<->ToR links; no server/core cabling | Cable brownfield core/hypervisor/storage NICs | P2 | done |
| **Cooling / environmental** (Physical) | Cooling topology: cooling sources -> feeds associated with racks (native objects, traceable per device) | Stage 18A assumption: 'no native NetBox cooling object' (cooling would need custom fields). Stage 18C-1 live-schema correction: NetBox 4.7.1 exposes native cooling objects and fields. Now: cooling sources 2, cooling feeds 18 (BRK racks served 9), racks with cooling_capability 0, devices with cooling_method 20/20; intakes/outflows 0/0 (liquid only, not required); no capacity or measurement recorded | IMPLEMENTED | dcim/cooling-sources, dcim/cooling-feeds, rack.cooling_capability, device.cooling_method; 07-testing/raw/stage18c/ (18c2-*, 18c3-*, 18c4-*, 18c5-*); 07-testing/processed/stage18c-physical-connectivity.json | Topology/traceability only: thermal capacity is not recorded (no real data) | Record real cooling capacity when known; aisle containment (no native field) | P2 | done |
| **Cooling metadata enrichment** (Physical) | rack.cooling_capability and device.cooling_method set on in-scope racks/devices | device cooling_method 20/20; rack cooling_capability set 0/9, TYPE-CONTROLLED / NOT SET 9/9 (NetBox 4.7.1 Rack.RACKTYPE_FIELDS; shared RackType used by 200 racks - not modified, outside BRK-B01 scope) | PARTIAL | 18c5-K4-canary-20261204T230009Z (HTTP 200, not converged), 18c5-K4-verify (TYPE-CONTROLLED), 18c5-K5-* (cooling_method) | Rack cooling capability not queryable per rack (topology still answers which source/feed serves each rack) | Dedicated BRK RackType or shared-type change only with an explicit cross-brick decision | P2 | 18B |
| **Brownfield physical components** (Physical) | Console/power components and cabling on the 7 brownfield devices | brownfield power ports 0; dc-core-01/02 lack the console/power ports their device type defines (template drift) | MISSING | 03-architecture/stage18c-physical-discovery.md section 9 | Brownfield physical redundancy cannot be answered | Explicit component creation in a dedicated brownfield phase (no shared-type change) | P2 | 18B |
| **OOB upstream** (Physical) | OOB switches uplinked to an OOB router/firewall | OOB switch mgmt0 has an IP but no cable; no OOB upstream device | FUTURE | 03-architecture/stage18c-physical-connectivity.md | OOB reachability beyond the two OOB switches is not modelled | Model OOB router/firewall and uplinks | P2 | 18B |
| **Physical media model** (Physical Media) | Interface / cable / connector media typed natively and coherent | media classes (RJ45 copper, serial console, DAC, AOC, SFP+/SFP28/QSFP+/QSFP28, 400G-class OSFP concept, LC, MPO, SMF, MMF) mapped to native NetBox enumerations; media audit of BRK-B01 + 18F: no RJ45 on production links, no speed/media mismatch, no generic types | IMPLEMENTED | 07-testing/raw/stage18f/ (18f-*, 18f-final-validation-*); 07-testing/processed/stage18f-physical-media-dci-validation.json; 03-architecture/stage18f-physical-media-optical-dci.md | Interface speed and fabric optic/length not recorded (protected objects not touched) | - | P2 | done |
| **Pluggable optics inventory** (Physical Media) | Optics recorded per interface with class/connector/media | generic-class optics (100G-LR4-CLASS, 400G-COHERENT-DWDM-CLASS) as inventory items linked natively to the 12 DCI path interfaces; no SKU/serial | PARTIAL | 07-testing/raw/stage18f/ (18f-*, 18f-final-validation-*); 07-testing/processed/stage18f-physical-media-dci-validation.json; 03-architecture/stage18f-physical-media-optical-dci.md | Simulated classes only; BRK-B01 fabric optics not modelled | Real optic inventory from vendor data; fabric optics | P2 | 18B |
| **Loopbacks** (Routing) | One /32 Loopback0 per fabric device from a pool | Loopback0 16, with /32 16; pool 10.60.254.0/23 | IMPLEMENTED | dcim/interfaces Loopback0 + ipam role=loopback | - | - | P2 | done |
| **Routed /31 links** (Routing) | /31 per fabric link, both ends assigned, consistent with cabling | 28 /31 prefixes, 56 IPs; cables with matching /31 28/33 | IMPLEMENTED | cable <-> IPAM cross-check | - | - | P2 | done |
| **Underlay VRF** (Routing) | Underlay in dedicated VRF | DUB-FABRIC-UNDERLAY enforce_unique | IMPLEMENTED | ipam/vrfs | - | - | P2 | done |
| **BFC** (Routing) | Architectural meaning defined and represented in the SoT | Defined at an abstract level as a brick-based Clos core/fabric architecture; represented by the BRK-B01 spine/ToR brick (loopbacks, /31 links, private ASNs, underlay VRF, traced cabling). Single brick; inter-brick core tier not modelled; proprietary implementation details intentionally excluded; not a reproduction of any provider's internal architecture | PARTIAL | BRK-B01 fabric objects + 03-architecture documentation | Overclaiming risk if presented as a provider standard; public text uses the generic abstraction only | Keep the generic abstraction; model a second brick / inter-brick core tier only if the research scope requires it | P2 | abstraction (18A term; generic Clos model) |
| **Operational wireless (Ops WLAN)** (Wireless) | Operational wireless domain separate from the wired production fabric: WLAN group, Operations SSID, dedicated VLAN + prefix, AP device(s), site/location, owner. Never attached to the Spine/ToR fabric. | {'wireless-lan-groups': 0, 'wireless-lans': 0, 'wireless-links': 0, 'wireless_interfaces': 0} | FUTURE | wireless/* = 0; no wireless interfaces | No staff/operations connectivity modelled (low risk to IPAM integrity) | DEFERRED (Stage 18C decision) - not required for authoritative private data-centre IPAM/DCIM core; must not delay submission. Optional later demonstrator: WLAN group 'DUB-OPS', SSID, VLAN + /24 in the management domain, AP in Data Hall A, owner DCO | P2 | 18C (optional) |
| **Cloud sync fields** (Cloud) | aws_sync_state / terraform_managed reflect reality | aws_sync_state 1/54 (AWS child 10.100.0.0/20 = synced, terraform_managed true after verified 18H-B provisioning); terraform_managed on devices 16/61 | PARTIAL | 07-testing/processed/stage18i-hybrid-reconciliation-validation.json | - | Schedule the 18I reconciliation and let it set aws_sync_state=drift/error; today the lifecycle is verified on demand, not maintained automatically | P3 | Cloud (Terraform -> AWS VPC IPAM) |
| **Config deployment** (Configuration) | No push in this project (by design) | push modules in repo: [] | NOT REQUIRED | no netmiko/napalm/scrapli import | - | Keep render-only | P3 | - |
| **Optical transport (DWDM concept)** (Optical/DCI) | Muxponder / mux-demux / channel representation | passive mux/demux with 4 synthetic channel front ports mapped to LINE rear-port positions; muxponder 4x100G client / 400G-class line; client<->line association declared (NetBox trace stops at active devices) | PARTIAL | 07-testing/raw/stage18f/ (18f-*, 18f-final-validation-*); 07-testing/processed/stage18f-physical-media-dci-validation.json; 03-architecture/stage18f-physical-media-optical-dci.md | Conceptual: no optical engineering (power budget, ITU grid) | Only if a real optical design becomes in scope | P3 | 18B |
| **Patch panels** (Physical) | Front/rear ports for structured cabling | one SIMULATED patching canary (SIM-PP-A / SIM-PP-B, 12xLC front -> MPO-12 rear, single-mode backbone); native trace interface -> front -> rear -> rear -> front -> interface; production fabric links not retrofitted. SIMULATED / CONCEPTUAL academic model (fictitious provider, synthetic channels, fixture measurements). | PARTIAL | 07-testing/raw/stage18f/ (18f-*, 18f-final-validation-*); 07-testing/processed/stage18f-physical-media-dci-validation.json; 03-architecture/stage18f-physical-media-optical-dci.md | Only one structured path; fabric cabling records stay point-to-point | Structured patching for production links when real cabling records exist | P3 | 18C |

Status totals: {'IMPLEMENTED': 52, 'MISSING': 3, 'PARTIAL': 14, 'NOT REQUIRED': 1, 'FUTURE': 2}

## 4. Maturity scorecard (0 absent · 1 basic inventory · 2 structured · 3 controlled · 4 automated · 5 operationally mature)

| Domain | Level | Why | Why not higher | Required for next level |
|---|---|---|---|---|
| IPAM | **4** | Automated: all IPAM P0 governance rows implemented and reconciled by idempotent automation. | Not 5: no event-driven integration of IPAM data; IP-level ownership/DNS still MISSING (P1); single (simulated) environment. (Level-4 criterion defined in Stage 18B: all IPAM P0 rows IMPLEMENTED and reconciled by idempotent automation; met after 18D-0 closed the environment dimension.) | IP-level ownership/DNS; event-driven sync; enforce required prefix metadata at write time. |
| DCIM | **3** | Controlled: every device has a native owner and functional contact, brownfield lifecycle/owner filled without overwrite, BRK-B01 racks carry Brick/owner/commissioning metadata; governance validation report in 53. Stage 18C: BRK-B01 OOB/console servers, PDUs, power panels/feeds, cooling sources/feeds placed, owned and traced. | Not 4: asset identity synthetic only (SIM-AT-* on the 22 operational-scope assets, no real serials), brownfield criticality pending, brownfield physical components and identity missing. | Real asset identity + brownfield physical model under automation. |
| Routing Source of Truth | **3** | Controlled for BRK-B01: 16 /32 loopbacks, 28 /31 links consistent with 28 cables, unique ASNs from a range, underlay VRF, rendered configs validated. | Not 4: single Brick only; routing intent (context JSON) is rendered but not validated against running state or pushed by automation. | Generate the routing context from SoT objects (bgp_asn, cables, prefixes) and validate rendered vs running state; a second Brick. |
| Physical Connectivity | **3** | Controlled: BRK-B01 OOB, console and A/B power modelled with native objects and traced end-to-end for 20/20 operational devices (18C-4), plus the 28 fabric cables; created by gated, idempotent automation with change references and journal entries; native cooling trace rack -> feed -> source. | Not 4: brownfield devices not cabled/powered, OOB upstream not modelled, no patch panels, electrical/thermal values simulated, validation runs on demand (not continuous / event-driven). | Brownfield physical model, OOB upstream, continuous trace validation (scheduled or event-driven). |
| Wireless | **0** | Absent (0 objects). Classified FUTURE / P2: not required for IPAM integrity. | No wireless domain modelled. | Operational WLAN demonstrator (WLAN group, SSID, VLAN, prefix, AP, location, owner). |
| Operations | **3** | Controlled: executable failure -> J5-style priority TT -> Break-Fix -> authorised replacement -> validation -> readiness gate -> return-to-service workflow, exercised in 4 scenarios (DIMM, storage media, network link, PSU) with compare-and-set transitions, read-back on every write, one journal entry per transition, replacement blocked without explicit authorisation, duplicate-event suppression and verified idempotency (second apply = 0 writes). SIMULATED: synthetic monitoring fixture, simulated J5-style TT in the SoT (no ITSM), SIMULATED_REMEDIATION. | Not 4: events come from a deterministic fixture (no live monitoring), tickets are simulated in the SoT (no ITSM integration), workflows run on demand (not event-driven), single shared API identity. | Live monitoring source -> event rules/webhooks -> TT; external ITSM; per-operator identity. |
| Automation | **3** | Controlled: idempotent Python precheck/apply/validate scripts, canaries, read-only guards, rendered configs; NetBox as API-driven SoT. | Not 4: no event rules/webhooks/scripts in NetBox, nothing triggered by SoT changes, no CI. | Event rules/webhooks or scheduled reconciliation; CI checks. |
| Governance | **3** | Controlled: native ownership model, journal entries and change references written by every governed apply, gated plan/canary/apply/verify workflow with invariant checks. | Not 4: single shared API identity; custom fields still optional (validated by report, not enforced); no event rules. | Per-operator identities, enforced required fields, event-driven controls. |
| Cloud Integration | **2** | Structured: AWS VPC IPAM (Advanced tier, eu-west-1, private scope, top-level pool = NetBox-reserved child 10.100.0.0/20, regional pool eu-west-1; 0 VPCs) created by Terraform from the validated NetBox intent (18H-B), plus an on-demand READ-ONLY three-way reconciliation NetBox intent <-> Terraform state <-> AWS observed (18I): live MATCH with 0 AWS / 0 NetBox writes, six-class drift detection (MATCH, MISSING_IN_AWS, MISSING_IN_NETBOX, OVERLAP, METADATA_DRIFT, UNAUTHORIZED_ALLOCATION) proven on offline fixtures and boundary tests, post-reconciliation plan no changes. | Not 3: reconciliation runs on demand, not continuously (no scheduled or event-driven run); lifecycle state (aws_sync_state) is set by gated on-demand scripts, not maintained by the reconciliation; single region / single pool hierarchy; no live VPC allocation consumed from the pool (allocation governance proven on fixtures only); detect-only, remediation manual. | Scheduled reconciliation that keeps aws_sync_state truthful (drift / error), live allocation governance for at least one consumer, CI checks. |
| Monitoring/Observability | **1** | Basic: health_state per operational asset and a reproducible SIMULATED_MONITORING event model mapped to SoT objects (device, component, correlation key) and consumed by the 18E workflows. | Not 2: no live monitoring system, telemetry or alert source; health reflects synthetic fixtures only. | Integrate a real monitoring source and map its alerts to the event model. |
| Physical Media | **2** | Structured: media classes mapped to native interface/cable/connector types and audited coherent across BRK-B01 and 18F (no RJ45 on production links, no speed/media mismatch); generic-class optics recorded per DCI interface; one structured patching canary traced natively. | Not 3: optics and lengths only on the 12 simulated DCI interfaces; fabric optics, interface speed and structured patching of production links not recorded; no media lifecycle workflow. | Optic/length records for production links (from real data), structured patching beyond the canary, media checks in CI. |
| Optical/DCI | **2** | Structured: two independently traceable SIMULATED DCI paths with native provider/circuit/termination/cross-connect objects, a conceptual DWDM channel model traced through rear-port positions and the circuit, labelled fixture optical validation with expected-neighbour derivation, and a gated optic failure workflow returning the path to READY. | Not 3: conceptual and fixture-driven (fictitious carrier, synthetic channels, no live DOM/LLDP, no DCI addressing/routing intent, diversity assumed). | Real circuit records, telemetry ingestion and DCI routing intent, if ever in scope. |

## 5. BFC

**Status: PARTIAL** (historical: UNDEFINED (Stage 18A audit; historical evidence unchanged))

- Private research interpretation: BFC is associated with a brick-based data-centre core/fabric architecture.
- Public project abstraction: brick-based Clos core/fabric architecture inspired by hyperscale data-centre design.
- Implemented as: generic brick-based Clos fabric abstraction: brick BRK-B01 (spine/ToR, /32 loopbacks, /31 links, private ASNs, underlay VRF, traced cabling).
- Why PARTIAL: meaning defined at an abstract level only; single brick; no inter-brick core tier modelled; proprietary implementation details intentionally excluded; not intended to reproduce any provider's internal architecture.
- Not claimed: BFC is not presented as a public AWS product or public AWS standard.
- Origin: Introduced in the project owner's Stage 18A operations checklist. Literal `BFC` occurrences — working tree (incl. `_local/`, UTF-16 logs): 11; git history commits: 8.
- Decision: **Public text uses the generic abstraction; the literal acronym is kept only for traceability. Maturity scores are not changed by this classification.**

## 6. Wireless

Live: {'wireless-lan-groups': 0, 'wireless-lans': 0, 'wireless-links': 0, 'wireless_interfaces': 0}. Classification: **FUTURE, P2** (optional demonstrator in 18C). Wireless is never part of the production Spine/ToR fabric. If demonstrated, it is a separate operational domain:

```text
Dublin Private Data Centre
  |-- Wired Production Network
  |     `-- Spine / ToR (BRK-B01)
  `-- Operational Wireless
        |-- WLAN Group
        |-- Operations SSID
        |-- VLAN (management domain)
        |-- Prefix
        |-- AP device
        |-- Site / Location
        `-- Owner (DCO)
```

Nothing was created in 18A.

## 7. Ordered gap backlog

### P0

### P1
- [MISSING] **IP address ownership / DNS** (18B) — Populate dns_name for infrastructure IPs; tenant where unassigned
- [PARTIAL] **Brownfield device metadata** (18B) — Populate the 7 brownfield devices (no overwrite of existing values)
- [PARTIAL] **Asset identity** (18D) — Real vendor serials when hardware exists; asset identity for brownfield and PDUs
- [PARTIAL] **Change log** (18B) — Per-operator tokens / service accounts
- [PARTIAL] **Custom-field schema** (18B) — Make core fields required after backfill; add validation
- [PARTIAL] **Service ownership** (18B) — Implement as Stage 18C+ workflow (after physical model)
- [PARTIAL] **Monitoring integration** (18D) — Connect a real monitoring source (alerts -> event model)

### P2
- [FUTURE] **Operational wireless (Ops WLAN)** (18C (optional)) — DEFERRED (Stage 18C decision) - not required for authoritative private data-centre IPAM/DCIM core; must not delay submission. Optional later demonstrator: WLAN group 'DUB-OPS', SSID, VLAN + /24 in the management domain, AP in Data Hall A, owner DCO
- [PARTIAL] **Tags** (18B) — Use or retire unused tags
- [MISSING] **Event-driven automation** (18D) — Event rule -> webhook for ticket/monitoring sync
- [PARTIAL] **BFC** (abstraction (18A term; generic Clos model)) — Keep the generic abstraction; model a second brick / inter-brick core tier only if the research scope requires it
- [PARTIAL] **Cooling metadata enrichment** (18B) — Dedicated BRK RackType or shared-type change only with an explicit cross-brick decision
- [MISSING] **Brownfield physical components** (18B) — Explicit component creation in a dedicated brownfield phase (no shared-type change)
- [FUTURE] **OOB upstream** (18B) — Model OOB router/firewall and uplinks
- [PARTIAL] **Pluggable optics inventory** (18B) — Real optic inventory from vendor data; fabric optics
- [PARTIAL] **Optical validation metadata** (18B) — Ingest real DOM/LLDP data

### P3
- [PARTIAL] **Patch panels** (18C) — Structured patching for production links when real cabling records exist
- [PARTIAL] **Cloud sync fields** (Cloud (Terraform -> AWS VPC IPAM)) — Schedule the 18I reconciliation and let it set aws_sync_state=drift/error; today the lifecycle is verified on demand, not maintained automatically
- [PARTIAL] **Optical transport (DWDM concept)** (18B) — Only if a real optical design becomes in scope

## 8. Implementation sequence

Every stage follows DISCOVER → PLAN → PRECHECK → DRY-RUN → CANARY → APPLY → VALIDATE → IDEMPOTENCY → EVIDENCE → GIT CHECKPOINT. The frozen T01–T10 controlled range 10.20.30.100–219 and its canonical hash must remain unchanged.

| Stage | Theme | Scope |
|---|---|---|
| 18B | IPAM / ownership governance | Ownership/contacts, prefix roles, IP/VLAN roles, lifecycle, allocation status, reservation model, service ownership, change references, journaling, governance (required fields, per-operator identity), scoped config context, ASN relational binding |
| 18C | Physical model | Console servers, console server ports, console cables, power panels, power feeds A/B, PDUs, PSU cabling, cooling zones, remaining physical connectivity; optional operational WLAN (P2) |
| 18D | Operational detection & ticketing | Operational health state, monitoring signal, asset correlation, J5-style priority TT, break-fix ticket, asset identity (serial/asset tag), event rules |
| 18E | Remediation & return to service | DIMM/media/network failure scenarios, replacement authorisation, Morpheus-style readiness gate, validation, return to service, ticket closure |
| Cloud-1 | Terraform | Validated Terraform project from the NetBox intent contract (18G / 18H-A plan) - done |
| Cloud-2 | AWS VPC IPAM | Top-level pool = NetBox-reserved child 10.100.0.0/20 of the 10.100.0.0/16 hybrid reservation (18H-B apply) - done |
| Cloud-3 | Hybrid reconciliation | Three-way NetBox <-> Terraform <-> AWS VPC IPAM read-only reconciliation and drift classification (18I, script 78) |
| Cloud-4 | AWS hybrid connectivity | VPC / Transit Gateway with Site-to-Site VPN and Direct Connect to the private DC |

Gaps assigned per stage: - 1, 18B 12, 18C 1, 18C (optional) 1, 18D 3, Cloud (Terraform -> AWS VPC IPAM) 1, abstraction (18A term; generic Clos model) 1

### Stage 18B — first implementation (no further analysis)

1. Ownership: tenants + contact roles/contacts (Network, DCO, DCEO, Platform) assigned to site, BRK-B01 racks, devices and prefixes.
2. Prefix roles for all 51 prefixes; VLAN roles for the 10 VLANs; IP roles for gateway/infrastructure addresses.
3. Allocation status: container status for `10.60.0.0/16`, `10.70.0.0/16`, `10.60.1.64/27`, `10.70.1.64/27`; pool semantics for `10.60.254.0/23`.
4. Reservation model: RFC 1918 RIR + `10.0.0.0/8` aggregate; global reserved placeholders for the underlay /16s; reserved IP ranges (.1–.9) on each global /24 (the hybrid reservation 10.100.0.0/16 is kept for AWS VPC IPAM).
5. Lifecycle + service ownership: lifecycle/owner/criticality on the 7 brownfield devices and DUB-B01 racks (no overwrite of existing values); environment/service fields on prefixes; `brick_id`/`fabric_domain`/`automation_owner` on the 33 underlay prefixes.
6. Change references + journaling: change_ticket on prefix/IP objects; journal entry written by each 18B apply.
7. Governance: scope the BRK-B01 config context; relational ASN binding; required custom fields after backfill.
8. Validation: re-run this audit — 18B rows move to IMPLEMENTED; T01–T10 canonical hash unchanged.

### Operational flow targeted by 18D/18E

```text
Event / failure
    ↓
Asset correlation
    ↓
NetBox Source of Truth
    ↓
Device / rack / IP / owner / criticality
    ↓
J5-style priority TT
    ↓
Break-fix workflow
    ↓
Replacement / remediation
    ↓
Validation
    ↓
Return to service
    ↓
Ticket closed
```

### Cloud sequence (after 18E)

```text
Private DC / NetBox (private addressing, routing intent, owners/prefixes, 10.100.0.0/16 hybrid reservation,
                     AWS child 10.100.0.0/20 reserved first)
    ↓
Terraform
    ↓
AWS VPC IPAM
    ↓
Hybrid reconciliation (NetBox <-> Terraform <-> AWS, read-only)
    ↓
AWS VPC / Transit Gateway  --  Site-to-Site VPN + Direct Connect  --  Private DC
```
