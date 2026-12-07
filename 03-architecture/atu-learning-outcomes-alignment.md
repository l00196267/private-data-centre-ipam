# ATU programme alignment — architecture to programme areas

*Traceability document, not report text. It maps what the artifact implements to the programme areas of the placement
project, with repository evidence for every row.*

**Source limitation.** The official ATU module descriptors and learning-outcome texts are **not in this repository**
(see `09-paper/00-ALIGNMENT-PLAN.md`, which already asks for the ATU template to be added to `09-paper/`). The rows
below are therefore mapped to the **programme area names** (Networking, Data Centre Operations, Infrastructure as Code,
Hybrid Cloud Technology, Placement / Professional Project), not to numbered learning outcomes. No learning-outcome code or
wording is invented here. When the descriptors are added, a `LO ref` column can be filled in without changing the
evidence. [SUPERVISOR CONFIRMATION REQUIRED]

Virtual Server Administration is deliberately **not** mapped: the artifact uses no virtual machines (NetBox runs in
Docker containers; AWS work is bounded to IPAM pools and empty VPCs).

Status values: IMPLEMENTED · PARTIAL · PLANNED · FUTURE · NOT APPLICABLE · PLAN_VALIDATED / PLANNED (real plan checked, not applied).
Matrix with objectives, experiments and paper sections: `09-paper/academic-traceability-matrix.md`.

## Networking

| Academic concept | Project implementation | Evidence | Status |
|---|---|---|---|
| IP addressing / subnetting (RFC 1918) | hierarchical IPv4 plan under the 10.0.0.0/8 RFC 1918 aggregate (management, compute, storage, backup, DMZ, fabric, hybrid, remote-site) | `03-architecture/addressing-plan.md`; NetBox prefixes; T01–T03, T07 | IMPLEMENTED |
| VLAN / VRF separation | 10 VLANs bound to leaf prefixes; underlay VRF `DUB-FABRIC-UNDERLAY` with enforced uniqueness | 18B evidence `07-testing/raw/stage18b/`; T04 | IMPLEMENTED |
| Routing intent | routed fabric modelled as SoT data; configurations rendered from it (16 configs, 0 failures) | scripts 17–30; `08-evidence/rendered-configs/` | IMPLEMENTED |
| ASN / BGP (RFC 6996, RFC 7938) | unique private ASNs from a governed range per device in BRK-B01 | scripts 17–25; audit 52 Routing SoT 3 | PARTIAL (ASN↔device binding held in config context, not relational) |
| Loopbacks | 16 /32 loopbacks from a dedicated pool | `10.60.254.0/23` pool; 18D-r2 protected baseline | IMPLEMENTED |
| /31 point-to-point links (RFC 3021) | 28 /31 links consistent with 28 traced cables | 18C evidence; `07-testing/processed/stage18c-physical-connectivity.json` | IMPLEMENTED |
| Network topology | spine/ToR fabric, OOB management plane, console plane, DCI paths A/B | 03-architecture stage 18C / 18F documents | IMPLEMENTED |
| Monitoring / troubleshooting | simulated monitoring events mapped to SoT objects; break-fix diagnosis and validation | 18D/18E/18F workflows | PARTIAL (simulated fixtures, no live monitoring) |
| Address-overlap detection (private DC ↔ cloud) | Stage 18I reconciliation classifies OVERLAP / UNAUTHORIZED_ALLOCATION inside governed space and reports unrelated cloud VPCs as out-of-scope observations (live: pre-existing VPC `10.10.0.0/16` overlaps NetBox OOB space, not to be connected without re-addressing) | `03-architecture/hybrid-ipam-comparison.md` §4–§7 | IMPLEMENTED (on demand) |

## Data Centre Operations

| Academic concept | Project implementation | Evidence | Status |
|---|---|---|---|
| DCIM | site, halls, 20 rack groups, 200 racks, placed devices, roles, ownership | scripts 03–07; audit 52 DCIM 3 | IMPLEMENTED |
| Physical infrastructure / cabling | traced fabric, OOB and console cabling | `03-architecture/stage18c-physical-connectivity.md` | IMPLEMENTED |
| OOB / console | dedicated OOB switches and console servers, traced paths, management IPs | Stage 18C-2 (commit 668997c) | IMPLEMENTED |
| Power redundancy | Power A/B panels, feeds, PDUs, traced paths | Stage 18C-3/4 (validator 58, 20/20) | IMPLEMENTED |
| Cooling | native cooling sources and feeds | Stage 18C-5 | IMPLEMENTED |
| Physical media | media classes mapped to native types; media audit; optics per DCI interface | `03-architecture/stage18f-physical-media-optical-dci.md` | IMPLEMENTED (simulated optics) |
| Operational health | health / readiness state per operational asset | `03-architecture/stage18d-operational-workflows.md` | IMPLEMENTED (simulated) |
| Failure / remediation | DIMM, media, network, PSU and optic failure → ticket → authorised replacement → validation → return to service | `03-architecture/stage18e-failure-remediation.md`; 18F optic scenario | IMPLEMENTED (simulated) |
| DCI traceability | dual DCI paths, provider circuits, cross-connects, DWDM concept | 18F final validation 57/57 | IMPLEMENTED (simulated / conceptual) |
| Operational verification before change | read-only reconciliation run before any hybrid change; read-only proof (guards, self-test, before/after fingerprints, change log unchanged) | Stage 18I `07-testing/raw/stage18i/18i-readonly-proof-*.json` | IMPLEMENTED |

## Infrastructure as Code

| Academic concept | Project implementation | Evidence | Status |
|---|---|---|---|
| Declared-state infrastructure | gated Python reconcilers (plan → canary → apply → verify → idempotency) | `05-automation/` stages 18B–18F | IMPLEMENTED |
| Reproducibility | T10 cold rebuilds identical; idempotent re-runs with 0 writes | `07-testing/processed/t10-rebuild-summary.json` | IMPLEMENTED |
| Terraform | NetBox → Terraform intent contract (read-only export, fail-closed overlap validation), provider-less validation module, root module consuming the validated child, `terraform test` (mocked AWS provider) | `03-architecture/stage18g-terraform-foundation.md`; `07-testing/processed/stage18g-terraform-foundation-validation.json` | IMPLEMENTED (18G foundation; AWS VPC IPAM applied in 18H-B) |
| Drift detection (declared vs observed) | Stage 18I: Terraform state compared with NetBox intent and live AWS; strict drift-normalisation allowlist (only `tags` / `allocation_resource_tags` `null` ↔ `{}` with no planned action); post-reconciliation plan 0 / 0 / 0 | `05-automation/hybrid_drift_policy.py`; `07-testing/processed/stage18i-hybrid-reconciliation-validation.json` | IMPLEMENTED |
| State management | local state protected by a private byte-copy backup outside the repository, hash-verified, never tracked; secured remote backend with locking documented as the production recommendation | `terraform/aws-vpc-ipam/README.md` | PARTIAL (no remote backend by design) |

## Hybrid Cloud Technology

| Academic concept | Project implementation | Evidence | Status |
|---|---|---|---|
| Private DC IP governance | NetBox as authoritative IPAM with write-time conflict prevention | T04; audit 52 IPAM 4 | IMPLEMENTED |
| Reserved hybrid address space | `10.100.0.0/16` reserved with role Hybrid Cloud; AWS child `10.100.0.0/20` reserved in NetBox (18H-A) before any AWS use | NetBox prefix ids 7 and 90 | IMPLEMENTED |
| AWS VPC IPAM | delegation of the NetBox-reserved child (`10.100.0.0/20`) to AWS IPAM pools (Advanced tier, private scope, top-level and regional pool, 0 VPCs) | Stage 18H-B applied and verified: live read-back, NetBox ↔ AWS MATCH, post-apply plan no changes (`03-architecture/stage18h-aws-vpc-ipam.md` §14) | IMPLEMENTED |
| Reconciliation | Stage 18I read-only three-way reconciliation (NetBox intent ↔ Terraform declared ↔ AWS live) with drift classification into six classes; live MATCH with 0 AWS / 0 NetBox writes; R01–R06 and 14 boundary tests on fixtures derived from the live snapshot | `03-architecture/hybrid-ipam-comparison.md`; `07-testing/processed/stage18i-hybrid-reconciliation-validation.json` | IMPLEMENTED (on demand) |
| Continuous reconciliation | scheduled / event-driven reconciliation maintaining `aws_sync_state` | not implemented (audit 52 Cloud Integration stays level 2) | FUTURE |

## Placement / Professional Project

| Academic concept | Project implementation | Evidence | Status |
|---|---|---|---|
| Source of Truth | NetBox 4.7.1 as IPAM/DCIM source of truth | audit 52 (`07-testing/processed/professional-ipam-audit.json`) | IMPLEMENTED |
| API automation (Python / REST) | read-back-verified writes, read-only validators, DELETE refused | `05-automation/stage18c_engine.py` and stage scripts | IMPLEMENTED |
| Professional operational workflows | change references, journals, tickets, authorisation gates | 18B–18F evidence | IMPLEMENTED (simulated) |
| Governance of cloud drift | detect-only reconciliation with a recommended action per class and no automatic remediation (DETECT → REVIEW → AUTHORISE → REMEDIATE SEPARATELY) | Stage 18I; `03-architecture/hybrid-ipam-comparison.md` §4 | IMPLEMENTED |
| Reproducible evidence | immutable raw evidence, processed summaries, SHA256 freeze of T01–T10 | `07-testing/EVIDENCE-INDEX.md`; `07-testing/evidence-freeze-manifest.json` | IMPLEMENTED |
| Controlled evaluation | T01–T10 against a CSV baseline | `09-paper/results-t01-t10.md` | IMPLEMENTED |
