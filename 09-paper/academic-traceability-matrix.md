# Academic traceability matrix

*Working traceability document (not submission text). Every row points to repository evidence. Programme areas are the
area names of the placement project; official ATU learning-outcome texts are not in the repository and are not invented
(see `03-architecture/atu-learning-outcomes-alignment.md`). Paper sections follow the chapter map in
`09-paper/00-ALIGNMENT-PLAN.md` §4 (Ch1 Introduction … Ch8 Conclusion); they will be renamed to the exact ATU headings
once the template is added.*

Statuses: IMPLEMENTED · PARTIAL · PLANNED · FUTURE · NOT APPLICABLE (· PLAN_VALIDATED / PLANNED: a real Terraform plan was produced and checked against policy, but nothing was applied). Objectives O1–O8: `01-planning/aim-objectives.md`.

| ATU AREA | ACADEMIC CONCEPT | PROJECT OBJECTIVE | ARTIFACT COMPONENT | IMPLEMENTATION EVIDENCE | EXPERIMENT / VALIDATION | RESULT | PAPER SECTION | STATUS |
|---|---|---|---|---|---|---|---|---|
| Networking | IP addressing / subnetting | O1, O3 centralised IP governance | NetBox hierarchical IPAM under 10.0.0.0/8 | `03-architecture/addressing-plan.md`; scripts 03–16 | T01, T02, T03, T07 | 20/20, 20/20, 50/50, 20/20 correct (CSV equally correct and faster per operation) | Ch4 Artifact / Ch6 Results | IMPLEMENTED |
| Networking | Conflict prevention | O7 conflict detection | uniqueness enforcement (global + VRF) | NetBox `ENFORCE_GLOBAL_UNIQUE`, VRF `enforce_unique` | T04, T05 | T04 duplicate rejected pre-commit (HTTP 400); T05 blocked pre-POST by workflow check, not by NetBox itself | Ch6 / Ch7 Discussion | IMPLEMENTED |
| Networking | VLAN / VRF | O3 model DC networks | VLAN↔prefix binding; underlay VRF | 18B evidence `07-testing/raw/stage18b/` | audit 52 rules | VLAN 10/10 bound; VRF in use | Ch4 | IMPLEMENTED |
| Networking | Routing intent, ASN/BGP, loopbacks, /31 | O3, O4 | BRK-B01 fabric data + rendered configs | scripts 17–30; `08-evidence/rendered-configs/` | 18D-r2 protected baseline; 18D/18E/18F regressions | 16 configs 0 failures; 28 /31 links, 16 loopbacks unchanged | Ch4 / Ch5 | IMPLEMENTED (ASN binding PARTIAL) |
| Networking | Monitoring / troubleshooting | O7 visibility | simulated monitoring events → health → ticket | 18D/18E scripts 61–65 | 18D 35/35, 18E 53/53 | PASS | Ch5 / Ch7 (limitation: simulated) | PARTIAL |
| Data Centre Operations | DCIM | O3 | site / halls / racks / devices / ownership | scripts 03–07, 18B | audit 52 DCIM | level 3 | Ch4 | IMPLEMENTED |
| Data Centre Operations | Redundancy | infrastructure context | Power A/B + redundant DCI paths | Stage 18C / 18F | 58 physical validation 20/20; 68 final validation 57/57 | PASS | Ch4 Artifact | IMPLEMENTED |
| Data Centre Operations | OOB / console | infrastructure context | OOB switches, console servers, traced paths | Stage 18C-2 | 18C final invariants 25/25 | PASS | Ch4 | IMPLEMENTED |
| Data Centre Operations | Cooling | infrastructure context | native cooling sources / feeds | Stage 18C-5 | 58 / audit 52 | PASS | Ch4 | IMPLEMENTED |
| Data Centre Operations | Physical media / DCI | infrastructure context | media model, patching canary, circuits, DWDM concept | `03-architecture/stage18f-physical-media-optical-dci.md` | 68 final validation | 57/57 PASS (simulated / conceptual) | Ch4 | IMPLEMENTED |
| Data Centre Operations | Failure / remediation | operational workflows | break-fix, authorised replacement, readiness gate | `03-architecture/stage18e-failure-remediation.md`; 18F optic | 18E 53/53; optic scenario PASS | PASS (simulated) | Ch5 / Ch7 | IMPLEMENTED |
| Infrastructure as Code | Declared state / idempotency | O4, O8 | gated Python reconcilers | `05-automation/` 18B–18F | verify / idempotency runs | 0 writes on re-run | Ch5 Implementation | IMPLEMENTED |
| Infrastructure as Code | Reproducibility | O7 reproducibility | rebuild from SoT | T10 scripts | T10 | 2 cold builds identical; re-apply created 0 | Ch6 | IMPLEMENTED |
| Infrastructure as Code | Terraform | reproducible hybrid extension | `terraform/` (intent contract, validation module, root) | Stage 18G: `05-automation/69-…export.py`, `terraform/modules/hybrid-ipam-intent/` | 70 final validation: fmt, validate, `terraform test` ×2 (16 + 4 runs), export ×2 byte-identical, 0 NetBox writes | PASS | Ch5 Implementation | IMPLEMENTED (no AWS resources) |
| Hybrid Cloud | Private DC hybrid reservation → governed AWS child | private / cloud address coordination | NetBox `10.100.0.0/16` reserved, role Hybrid Cloud; child `10.100.0.0/20` (lowest aligned free) reserved in NetBox before any AWS use | NetBox prefix id 7 (parent) and id 90 (child; `CHG-18H-A-AWS-IPAM-RESERVATION`, lifecycle `CHG-18H-B-AWS-IPAM-PROVISIONED`); `terraform/intent/hybrid-ipam-intent.json` (netbox_state reserved, aws_state provisioned) | 18G export validation; 18H-A reservation gate (1 write, then 0); 18H-B lifecycle update (1 write, then 0) | PASS, overlap-free in NetBox and in AWS eu-west-1 | Ch4 Hybrid extension | IMPLEMENTED |
| Hybrid Cloud | Central cloud IP governance | private / cloud address coordination | AWS VPC IPAM (Advanced tier: private scope → top-level pool `10.100.0.0/20` → regional pool eu-west-1; 0 VPCs) | `terraform/aws-vpc-ipam/`; `03-architecture/stage18h-aws-vpc-ipam.md` §14 | 18H-A plan validated (74, 34/34); 18H-B: apply of the exact saved plan (5 added), live AWS read-back, bounded NetBox ↔ AWS MATCH, post-apply plan no changes, NetBox lifecycle synced; 77 final validation | applied and verified; cost ESTIMATE USD 0.19 / 30 days (1 active IP) | Hybrid Extension | IMPLEMENTED |
| Hybrid Cloud | Reconciliation | drift / conflict detection | NetBox ↔ AWS read-only reconcile | Stage 18I (script 45 draft) | pending | - | Hybrid Extension | PLANNED |
| Placement | Source of Truth | O2 | NetBox 4.7.1 on Docker | `04-lab/`; audit 52 | audit 52 | IPAM 4, DCIM 3, Operations 3; P0 open 0 | Ch4 / Ch5 | IMPLEMENTED |
| Placement | Python API automation | O4 | `05-automation/` | engine + stage scripts | unit tests (18C–18F) | all PASS | Ch5 | IMPLEMENTED |
| Placement | Reproducible evidence | O8 | raw / processed / logs, SHA256 freeze | `07-testing/EVIDENCE-INDEX.md`, `07-testing/evidence-freeze-manifest.json` | freeze manifest | T01–T10 frozen | Ch3 Methodology / appendix | IMPLEMENTED |
| Placement | Controlled comparison | O5, O6 | CSV baseline vs NetBox | `06-baseline/`; scripts 31–44 | T01–T10 | see `09-paper/results-t01-t10.md` | Ch3 / Ch6 | IMPLEMENTED |
| Placement | IP-level ownership / DNS, service ownership | O7 visibility | - | audit 52 P1 | - | not demonstrated | Ch7 limitations | FUTURE |
| Placement | Live monitoring integration | O7 visibility | - | audit 52 P1 | - | simulated only | Ch7 limitations | FUTURE |
| Virtual Server Administration | Virtual machines | - | not used by the artifact | - | - | - | - | NOT APPLICABLE |
