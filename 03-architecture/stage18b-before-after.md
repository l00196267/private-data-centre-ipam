# Stage 18B-8 - Professional SoT re-assessment: before (18A) vs after (18B)

Baseline: `07-testing/processed/professional-ipam-audit-18a-baseline.json` (byte-exact from commit 7788ac2, audit 2026-12-03T21:48:54.119470+00:00).
After: `07-testing/processed/professional-ipam-audit.json` (audit 2026-12-03T22:47:22.012169+00:00, read-only, change log unchanged during audit).
Report source: `05-automation/54-sot-before-after.py`.

> Historical Stage 18B snapshot (03 Dec 2026), kept as recorded. "BFC undefined" below was accurate at that checkpoint.
> Current project interpretation (`professional-ipam-gap-analysis.md`): BFC = **PARTIAL**, public abstraction = brick-based
> Clos fabric abstraction.

## Status summary

| Status | 18A | 18B |
|---|---|---|
| IMPLEMENTED | 17 | 30 |
| PARTIAL | 13 | 7 |
| MISSING | 25 | 19 |
| NOT REQUIRED | 1 | 1 |
| FUTURE | 3 | 3 |
| UNDEFINED | 1 | 1 |

## Maturity (0-5, rule-based)

| Domain | 18A | 18B | Why not higher (18B) |
|---|---|---|---|
| IPAM | 3 | 3 | Not 4: P0 rows still open: Prefix ownership / tenant / environment |
| DCIM | 2 | 3 | Not 4: no serial/asset identity, criticality pending for brownfield, no physical power/console model. |
| Routing Source of Truth | 3 | 3 | Not 4: single Brick only; routing intent (context JSON) is rendered but not validated against running state or pushed by automation. |
| Physical Connectivity | 2 | 2 | Not 3: 0 console cabling, 0 console server ports, 0 power cabling/feeds/panels; brownfield not cabled. |
| Wireless | 0 | 0 | No wireless domain modelled. |
| Operations | 1 | 1 | Not 2: no executable operational workflow, 0 tickets, no health state, BFC undefined (journal entries 795 record governance changes, not operational events). |
| Automation | 3 | 3 | Not 4: no event rules/webhooks/scripts in NetBox, nothing triggered by SoT changes, no CI. |
| Governance | 2 | 3 | Not 4: single shared API identity; custom fields still optional (validated by report, not enforced); no event rules. |
| Cloud Integration | 1 | 1 | Not 2: no populated sync state, no validated Terraform plan/apply. |
| Monitoring/Observability | 0 | 0 | Fields alone are not capability. |

## Gap rows that changed

| P | Component | 18A | 18B | Current (18B) | Note |
|---|---|---|---|---|---|
| P0 | Address-space root (RIR / aggregates) | PARTIAL | IMPLEMENTED | RIRs: ['RFC 1918', 'RFC 6996 Private ASN']; aggregates: ['10.0.0.0/8'] |  |
| P0 | Prefix hierarchy & status semantics | PARTIAL | IMPLEMENTED | status {'container': 10, 'active': 39, 'reserved': 4}; containers marked active: []; pools: 1 |  |
| P0 | Underlay space vs corporate root | PARTIAL | IMPLEMENTED | underlay /16 without a global reservation: [] |  |
| P0 | Prefix role / purpose | MISSING | IMPLEMENTED | roles defined 10; prefixes with role 52/53 (root 10.0.0.0/8 intentionally role-less); VLANs with role 10/10 |  |
| P0 | Prefix ownership / tenant / environment | MISSING | PARTIAL | prefixes with native owner 53/53; environment only via role / VLAN name; tenants 0 |  |
| P0 | Prefix scope (site / location) | MISSING | IMPLEMENTED | prefixes with scope 53/53 |  |
| P0 | Brick / Fabric tagging of address space | PARTIAL | IMPLEMENTED | underlay prefixes with fabric_domain 33/33; BRK-B01 prefixes with brick_id 30/30 |  |
| P0 | Reservation semantics | PARTIAL | IMPLEMENTED | reserved prefixes ['10.60.0.0/16', '10.70.0.0/16', '10.100.0.0/16', '10.110.0.0/16']; reserved IP ranges 10 (gateway/infra .1-.9, not utilised) |  |
| P1 | Contacts / ownership | MISSING | IMPLEMENTED | owners ['DCO Operations', 'Network Deployment (GND)', 'Network Engineering']; functional contacts 3; assignments {'dcim.site': 1, 'dcim.device': 39, 'dcim.rack': 10}; devices with owner 23/23 and contact 23/23; racks with owner 200/200 |  |
| P1 | Rack metadata | MISSING | IMPLEMENTED | BRK-B01 racks with brick_id 10/10; racks with owner 200/200 |  |
| P1 | ASN model | PARTIAL | IMPLEMENTED | range [{'name': 'DUB Private Fabric ASN Range', 'start': 65000, 'end': 65199}]; 16 ASNs; devices with bgp_asn 16/16; ASNs linked to site 16/16; non-uniform descriptions [] |  |
| P1 | Config context scope | PARTIAL | IMPLEMENTED | 'BRK-B01 Routing Intent': criteria ['tags'] tags=['canary'] (scope present since context creation; 18A reported it unscoped because the audit ignored string-valued tags) | 18A finding was a false positive: the context has been tag-scoped (tag `canary`) since creation; the 18A audit ignored string-valued tags. Fixed in the audit, no NetBox change made. |
| P1 | Journal | MISSING | IMPLEMENTED | journal entries 795 (written by governed automation applies) |  |
| P1 | Change references on governed objects | new row | IMPLEMENTED | prefixes with change_ticket 53/53; change_ticket object types ['dcim.device', 'circuits.circuit', 'ipam.asn', 'ipam.aggregate', 'ipam.prefix', 'ipam.iprange', 'dcim.rack', 'ipam.vlan'] |  |

## SoT questions that changed

| Question | 18A | 18B |
|---|---|---|
| What is reserved? | PARTIAL | YES |
| What is utilisation? | YES (distorted parents) | YES |
| Who owns it? | PARTIAL | YES |
| Which site/location/rack/device? | PARTIAL | YES |
| Which Brick? | PARTIAL | YES |
| Which Fabric? | PARTIAL | YES |
| Which ASN? | PARTIAL | YES |
| Which lifecycle state? | PARTIAL | YES |
| Which operational owner? | PARTIAL | YES |
| Which automation mechanism? | PARTIAL | YES |

## Remaining open P0 / P1

| P | Area | Component | Status | Stage |
|---|---|---|---|---|
| P0 | IPAM | Prefix ownership / tenant / environment | PARTIAL | 18B |
| P1 | DCIM | Asset identity | MISSING | 18D |
| P1 | DCIM | Brownfield device metadata | PARTIAL | 18B |
| P1 | Governance | Change log | PARTIAL | 18B |
| P1 | Governance | Custom-field schema | PARTIAL | 18B |
| P1 | IPAM | IP address ownership / DNS | MISSING | 18B |
| P1 | Operations | Break-Fix TT | MISSING | 18D |
| P1 | Operations | Console Server | MISSING | 18C |
| P1 | Operations | Console Server Ports | MISSING | 18C |
| P1 | Operations | Console cabling | MISSING | 18C |
| P1 | Operations | DIMM failure workflow | MISSING | 18E |
| P1 | Operations | J5-style priority TT | MISSING | 18D |
| P1 | Operations | Media failure workflow | MISSING | 18E |
| P1 | Operations | Monitoring integration | MISSING | 18D |
| P1 | Operations | Morpheus-style readiness gate | MISSING | 18E |
| P1 | Operations | Network failure workflow | MISSING | 18E |
| P1 | Operations | Operational health state | MISSING | 18D |
| P1 | Operations | Redundant Power A/B | MISSING | 18C |
| P1 | Operations | Replacement lifecycle | PARTIAL | 18E |
| P1 | Operations | Return-to-service validation | MISSING | 18E |
| P1 | Operations | Service ownership | PARTIAL | 18B |
| P1 | Physical | Console server & console cabling | MISSING | 18C |
| P1 | Physical | Power A/B | MISSING | 18C |
