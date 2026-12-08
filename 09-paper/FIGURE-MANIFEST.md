# Figure manifest and screenshot review gate

*Stage 18J-A working document (not submission text). Capture instructions: `09-paper/SCREENSHOT-CAPTURE-GUIDE.md`.
A figure enters Word only when every check in its row is PASS and APPROVED FOR WORD = YES. Rows start as CAPTURED = NO
and APPROVED FOR WORD = NO; nothing is declared safe before the image has been inspected.*

Check values: `PENDING` (not yet inspected) · `PASS` (inspected, nothing to remove) · `FIXED` (inspected, cropped or
covered, re-inspected) · `FAIL` (do not use). Source types: SCREENSHOT · GENERATED (project data / diagram).

## Planned figures

| FIGURE | SOURCE | CAPTURED? | PRIVACY CHECK | AWS IDENTIFIER CHECK | CONFIDENTIALITY CHECK | CAPTION | TARGET CHAPTER | APPROVED FOR WORD? |
|---|---|---|---|---|---|---|---|---|
| Fig. 1 | GENERATED - project architecture diagram (`fig01-final-architecture.png`) | NO | PENDING | PENDING | PENDING | Final architecture of the private-data-centre IPAM/DCIM source-of-truth prototype and bounded hybrid-cloud extension. | Ch4 Artifact design | NO |
| Fig. 2 | SCREENSHOT - NetBox IPAM → Prefixes, 10.100.0.0/16 hierarchy (`fig02-netbox-hybrid-prefix-hierarchy.png`) | NO | PENDING | PENDING | PENDING | NetBox authoritative hybrid address hierarchy showing the reserved parent and AWS-governed child prefix. | Ch4 Artifact design | NO |
| Fig. 3 | SCREENSHOT - NetBox prefix 10.100.0.0/20 detail and custom fields (`fig03-netbox-hybrid-child-governance.png`) | NO | PENDING | PENDING | PENDING | Governance metadata for the NetBox-authoritative AWS hybrid child reservation. | Ch4 / Ch5 hybrid extension | NO |
| Fig. 4 | SCREENSHOT - NetBox devices BRK-B01 spines and ToRs (`fig04-private-dc-fabric-dcim.png`) | NO | PENDING | PENDING | PENDING | Private-data-centre DCIM representation of the brick-based Clos fabric abstraction. | Ch4 Artifact design | NO |
| Fig. 5 | SCREENSHOT / SVG export - NetBox cable trace sim-dci-rtr-a qsfp28-0/0/0 (`fig05-netbox-physical-path-trace.png`) | NO | PENDING | PENDING | PENDING | Source-of-truth physical path correlation across interfaces, patching and transport components. | Ch4 Artifact design | NO |
| Fig. 6 | GENERATED - Terraform validate / test / plan summary from evidence (`fig06-terraform-validation-idempotency.png`) | NO | PENDING | PENDING | PENDING | Terraform validation and idempotency evidence for the AWS VPC IPAM extension. | Ch5 Implementation / Ch6 Results | NO |
| Fig. 7 | SCREENSHOT - AWS VPC IPAM console, project pools only (`fig07-aws-vpc-ipam-sanitized.png`) | NO | PENDING | PENDING | PENDING | Sanitised AWS VPC IPAM implementation of the NetBox-governed hybrid address space in eu-west-1. | Ch5 Implementation | NO |
| Fig. 8 | GENERATED - pool hierarchy diagram (console view only if ID-free) (`fig08-hybrid-pool-hierarchy.png`) | NO | PENDING | PENDING | PENDING | Governed hierarchy from the NetBox reservation to the regional AWS VPC IPAM pool. | Ch4 Artifact design | NO |
| Fig. 9 | GENERATED - 18I live reconciliation table (`fig09-hybrid-reconciliation-match.png`) | NO | PENDING | PENDING | PENDING | Read-only three-way reconciliation confirming agreement between NetBox intent, Terraform state and AWS VPC IPAM. | Ch6 Results | NO |
| Fig. 10 | GENERATED - 18I fixture classification table (`fig10-reconciliation-classification-tests.png`) | NO | PENDING | PENDING | PENDING | Validation of the six hybrid reconciliation and drift-classification outcomes using deterministic offline fixtures. | Ch6 Results | NO |
| Fig. 11 | GENERATED - 18E workflow diagram; optional NetBox journal screenshot (`fig11-controlled-failure-recovery.png`) | NO | PENDING | PENDING | PENDING | Controlled failure, remediation and return-to-service workflow represented through the source of truth. | Ch5 Implementation / Ch7 Discussion | NO |
| Fig. 12 | GENERATED - audit 52 maturity chart (`fig12-final-maturity-summary.png`) | NO | PENDING | PENDING | PENDING | Final evidence-based capability assessment of the implemented artifact. | Ch7 Discussion | NO |

## Existing T01–T10 result charts (generated 03 Dec 2026 from processed data)

These are the primary result figures for the research question. Final figure numbers are assigned when the paper is
assembled in Stage 18K.

| CHART | SOURCE | CAPTURED? | PRIVACY CHECK | AWS IDENTIFIER CHECK | CONFIDENTIALITY CHECK | CAPTION (draft) | TARGET CHAPTER | APPROVED FOR WORD? |
|---|---|---|---|---|---|---|---|---|
| R1 | GENERATED - `08-evidence/charts/fig1-latency-csv-vs-netbox.png` (data `charts/data/fig1-latency.csv`) | YES | PENDING | PENDING | PENDING | Per-operation latency of the CSV baseline and NetBox API (T01–T09). | Ch6 Results | NO |
| R2 | GENERATED - `08-evidence/charts/fig2-t07-utilisation-sensitivity.png` (data `charts/data/fig2-t07-sensitivity.csv`) | YES | PENDING | PENDING | PENDING | T07 subnet-utilisation results and method sensitivity. | Ch6 Results | NO |
| R3 | GENERATED - `08-evidence/charts/fig3-t10-rebuild-phases.png` (data `charts/data/fig3-t10-phases.csv`) | YES | PENDING | PENDING | PENDING | T10 rebuild phases and reproducibility. | Ch6 Results | NO |

## Earlier lab screenshots (`08-evidence/screenshots/`, 19 files)

Reviewed in Stage 18J-A: 18 files show only NetBox application content. `IPAM (1).png` (NetBox login page) also showed the
browser tab strip and bookmarks bar; that strip was cropped in 18J-A (redaction correction) and the file now shows the
NetBox page only. Re-inspected visually later in Stage 18J-A: `CURRENT_IPAM_SCREENSHOT_PRIVACY = PASS` (record and file
hash in `09-paper/SUBMISSION-PACKAGE-MANIFEST.md` §4); none of the 19 files carries PNG text or EXIF metadata. These
screenshots are setup evidence; none is planned as a paper figure. If one is used later, it gets its own row above and
the same review.
