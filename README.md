# Private Data Centre IPAM - source-of-truth prototype

ATU Donegal Computing placement project - Willian Lopes do Amaral.

A reproducible IPAM / DCIM source-of-truth prototype for a simulated private data centre, built on NetBox, Docker and
Python REST API automation, evaluated against a spreadsheet (CSV) baseline in ten controlled experiments (T01–T10), and
extended by a bounded hybrid-cloud stage: NetBox-governed address intent consumed by Terraform to create AWS VPC IPAM, with
read-only three-way reconciliation. The implementation phase ended at Stage 18I
(`03-architecture/FINAL-IMPLEMENTATION-FREEZE.md`).

## Problem

Spreadsheet-based IP address management is common in data-centre operations. It is fast to edit but has no write-time
validation, no relationship between addresses, prefixes, devices and cabling, no reliable change history and no
repeatable way to rebuild or verify the managed state. Conflicts and drift are found after the fact, if at all.

## Research question

> How does a centralised IPAM source of truth with API-driven automation compare with spreadsheet-based IP management in
> terms of allocation accuracy, conflict prevention, operational efficiency, traceability and reproducibility in a
> simulated private data centre?

This is the revised, neutral wording proposed in `09-paper/00-ALIGNMENT-PLAN.md` §2. The original wording is kept in
`01-planning/research-question.md`; the revision is explained in the methodology chapter.

## Research artifact

The artifact is a reproducible private data centre IPAM and network deployment prototype built on NetBox, Docker and
Python REST API automation. It provides a centralised source of truth for IP addressing, infrastructure metadata,
validation and repeatable deployment workflows, and it is evaluated against a CSV baseline in ten controlled experiments
(T01–T10). A bounded extension shows how the same source of truth governs cloud address space (Terraform → AWS VPC IPAM)
and detects drift between intent, declared state and observed state.

## Architecture

```text
Simulated private data centre (site, halls, racks, BRK-B01 fabric, OOB, power A/B, cooling, simulated optical DCI)
        |
NetBox 4.7.1 - authoritative source of truth (IPAM + DCIM)
        |  REST API (read-back, idempotent, gated)
Python automation - discover -> plan -> precheck -> dry-run -> canary -> apply -> read-back -> validate -> idempotency -> evidence
        |  validated hybrid intent (JSON contract, schema-checked)
Terraform 1.17.2 - declared infrastructure (AWS provider 5.100.0)
        |
AWS VPC IPAM - Advanced tier, eu-west-1, private scope, pools for 10.100.0.0/20, 0 VPCs
        ^
        '-- read-only reconciliation: NetBox intent <-> Terraform state <-> AWS observed (six classes)
```

Design records: `03-architecture/` (addressing plan, stage design documents, hybrid comparison, freeze).

## NetBox authority

NetBox is the only source of address intent. Terraform consumes a validated export and never becomes a competing IPAM;
AWS is the observed state. The private hybrid parent `10.100.0.0/16` is reserved in NetBox and never delegated; only the
NetBox-reserved child `10.100.0.0/20` is provisioned in AWS, and its lifecycle (`aws_sync_state`) is recorded back in
NetBox.

## Python automation

`05-automation/` holds the numbered scripts (00–80) and shared engines. Every write path follows the same gate: precheck,
plan, canary, apply, read-back, verify and an idempotent second run (0 writes), with change references and journal
entries on governed objects, protected sets (T01–T10 range, brownfield devices) and no DELETE. Read-only tools use guards
that block every non-read method before it is sent.

## Private data centre implementation

- Organisation and DCIM: 1 site (plus 1 simulated remote site for DCI), 2 data halls, 20 rack groups, 200 racks, 61 devices,
  1009 interfaces, 140 cables.
- IPAM: RFC 1918 aggregate `10.0.0.0/8`, 54 prefixes with role, owner, environment, scope and change reference, 221 IP
  addresses, VLANs bound to prefixes, reserved IP ranges, global and VRF uniqueness enforced.
- BRK-B01 routed fabric (brick-based Clos abstraction): 2 spines, 14 ToRs, 28 /31 links, 16 loopbacks, 16 unique private
  ASNs, underlay VRF, 16 rendered configurations from the source of truth (0 failures).
- Physical: OOB and console paths, power A/B to PSU level, cooling feeds, physical media classes, one structured patching
  canary and two simulated DCI paths, all traced with native NetBox objects.
- Operations: simulated monitoring events, priority trouble tickets, break-fix, authorised replacement, readiness gate and
  return-to-service workflows (Stages 18D / 18E).

## Controlled validation

Each stage closes with a fail-closed validator and timestamped evidence (`07-testing/raw/`, `08-evidence/logs/`,
`07-testing/processed/`). The current final-state validator is `05-automation/80-stage18j-final-implementation-validation.py`;
earlier stage validators are historical and valid for their own checkpoints. The strongest evidence is listed with SHA256
values in `08-evidence/FINAL-EVIDENCE-MANIFEST.md`.

## Experiments (T01–T10)

| Test | Operation | Test | Operation |
|---|---|---|---|
| T01 | find next available IP | T06 | identify owner / asset |
| T02 | allocate one IP | T07 | subnet utilisation |
| T03 | allocate 50 IPs | T08 | release an IP |
| T04 | duplicate IP attempt | T09 | re-allocate a released IP |
| T05 | invalid-subnet allocation | T10 | rebuild / reproducibility |

Both methods use equivalent datasets (canonical SHA256). The baseline is a flat-file CSV operated by an automated script,
so times are machine operation latencies, not human task times. Raw results are immutable and hash-frozen
(`07-testing/evidence-freeze-manifest.json`). Method and statistics: `09-paper/results-t01-t10.md`.

## Results

- Allocation accuracy: both methods were correct in every run (for example T01 20/20, T03 50/50, T09 10/10).
- Operational efficiency: the CSV operation was faster in every pair; ratio of medians from 13.9× to 317.3× (T01–T09).
- Conflict prevention: NetBox rejected the duplicate allocation before commit (T04); the CSV accepted it and found it only
  after the write. The invalid subnet in T05 was blocked by the workflow check before the API call, not by NetBox itself.
- Reproducibility: two cold rebuilds from the source of truth were identical and a re-apply created nothing (T10).
- Hybrid extension: live reconciliation NetBox ↔ Terraform ↔ AWS = MATCH with 0 AWS and 0 NetBox writes; Terraform plan
  0 add / 0 change / 0 destroy; six drift classes proven on deterministic fixtures.
- Capability audit (audit 52): IPAM 4, DCIM 3, Routing source of truth 3, Operations 3, Automation 3, Governance 3, Cloud
  integration 2 (scale 0–5); P0 open 0.

## Terraform foundation

`terraform/intent/` holds the deterministic NetBox export and its schema; `terraform/modules/hybrid-ipam-intent/`
re-validates it without a provider; `terraform/aws-vpc-ipam/` is the root module. Credential-free checks: `terraform fmt`,
`terraform validate`, `terraform test` (mocked provider). State, saved plans and `.terraform/` are git-ignored.

## AWS VPC IPAM

Stage 18H-A produced and validated a saved plan; Stage 18H-B applied exactly that plan (1 IPAM, 2 pools, 2 pool CIDRs,
0 VPCs) and verified it by live read-back and a post-apply plan with no changes. Credentials are a short-lived local login
bridged by a local `credential_process` profile outside the repository; no access keys. The resources are kept only until
the final screenshots are captured (`AWS_LIFECYCLE_DECISION = KEEP_TEMPORARILY_FOR_FINAL_EVIDENCE_CAPTURE`); teardown
follows `terraform/aws-vpc-ipam/TEARDOWN-CHECKLIST.md`.

## Hybrid reconciliation

`05-automation/78-stage18i-hybrid-reconcile.py` compares NetBox intent, Terraform state and live AWS read-only and
classifies the result as MATCH, MISSING_IN_AWS, MISSING_IN_NETBOX, OVERLAP, METADATA_DRIFT or UNAUTHORIZED_ALLOCATION
(precedence in that order of severity, OVERLAP first). It detects only: DETECT → REVIEW → AUTHORISE → REMEDIATE
SEPARATELY. Details: `03-architecture/hybrid-ipam-comparison.md`.

## Limitations

- Simulated environment on one host; synthetic asset identities and monitoring events are labelled as simulated.
- The CSV baseline is scripted, so human effort and human error rates were not measured.
- One shared API identity: change history is complete but not attributable per person.
- No IP-level ownership or DNS records; no service catalogue; no live monitoring integration (audit 52 P1 items).
- Reconciliation runs on demand, not continuously; single AWS region and pool hierarchy; no live VPC consuming the pool.
- Local Terraform state (private backup) instead of an encrypted, locked, versioned remote backend.

## Security and confidentiality

- No secrets in the repository: `.env` (NetBox URL and token), AWS configuration, Terraform state and plans are ignored and
  never committed; no AWS access keys exist for this project.
- No AWS account ID, ARN or resource ID is recorded. The caller identity is checked for validity and discarded; observed
  AWS state is recorded only as sanitised values (CIDRs, region, tier, counts) and SHA256 snapshot fingerprints.
- The environment is a generic, simulated model. It does not reproduce or describe any employer's internal topology,
  tools, procedures or data. The design reflects professional data-centre and network-deployment engineering principles
  such as controlled change, pre-checks, source-of-truth governance, read-back validation, idempotency, evidence capture
  and return-to-service validation.

## How to reproduce safely

1. Lab: Docker Desktop and NetBox Docker 4.7.1 (`04-lab/README.md`); Python virtual environment with
   `pip install -r 05-automation/requirements.txt`; a local `.env` with `NETBOX_URL` and `NETBOX_TOKEN` (never commit it).
2. Read-only first: offline tests (`python 05-automation/test_stage18i.py`, `test_stage18h.py`, `test_stage18g.py`) need
   no network; the audit `05-automation/52-professional-sot-audit.py` only reads NetBox.
3. Writes to NetBox only through the gated scripts, in stage order, starting with precheck and canary; the T01–T10 scripts
   refuse to run when their raw output already exists.
4. Terraform without AWS: `terraform fmt -check -recursive`, then `terraform init`, `terraform validate` and
   `terraform test` in `terraform/modules/hybrid-ipam-intent` and `terraform/aws-vpc-ipam`.
5. AWS (optional, creates billable resources in your own account): sign in with a short-lived login, define the local
   `credential_process` profile outside the repository, then follow `terraform/aws-vpc-ipam/README.md` (plan → review →
   apply the saved plan → evidence → teardown). Never commit state, plans or AWS configuration.

## Repository structure

| Path | Content |
|---|---|
| `01-planning/` | research question, aim, objectives, scope |
| `02-literature-review/` | references |
| `03-architecture/` | addressing plan, stage designs, hybrid comparison, gap analysis, freeze documents |
| `04-lab/` | NetBox / Docker lab and initial imports |
| `05-automation/` | Python automation, engines, validators, offline tests, configuration |
| `06-baseline/` | CSV baseline used by T01–T10 |
| `07-testing/` | test plan, raw and processed results, evidence index and freeze manifest |
| `08-evidence/` | logs, charts, rendered configurations, screenshots, final evidence manifest |
| `09-paper/` | alignment plan, results synthesis, traceability matrix, figure guide and manifest, submission checklist |
| `terraform/` | hybrid intent contract, validation module, AWS VPC IPAM root module, teardown checklist |
| `PROJECT-CURRENT-STATE-AUDIT.md` | historical baseline audit (checkpoint 13) |
