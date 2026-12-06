# Stage 18G — Terraform source-of-truth integration foundation

> **NetBox owns address intent. Terraform consumes validated intent. Terraform does not become a competing IPAM source of truth.**

Stage 18G creates **no cloud infrastructure**: no AWS write, no `terraform apply`, no VPC, IPAM, pool, EC2 instance,
subnet, NAT gateway, Transit Gateway, VPN or virtual machine. It also makes **zero NetBox writes** (NetBox is frozen,
see `netbox-implementation-freeze.md`). It establishes the controlled boundary that Stage 18H (AWS VPC IPAM) and
Stage 18I (reconciliation) will build on.

## 1. Why Terraform is included

The research artifact already proves declared-state, idempotent automation for the private data centre (Python
reconcilers, T10 rebuilds). A hybrid extension needs the same property on the cloud side. Terraform is the common
declarative tool for AWS networking, but it keeps its **own** state. Without a boundary it would hold CIDRs that NetBox
does not know about, and so become a second, competing IPAM. Stage 18G defines that boundary before any cloud object exists.

## 2. Boundary and ownership

```
NetBox Source of Truth (authoritative: prefixes, roles, reservations, every VRF)
   |  GET / HEAD / OPTIONS only (session guard)
   v
05-automation/69-stage18g-hybrid-intent-export.py   policy: 05-automation/config/stage18g-hybrid-intent.yaml
   |  15 address-safety checks, fail closed (no file written on any failure)
   v
terraform/intent/hybrid-ipam-intent.json            contract hybrid-ipam-intent/v1 (schema next to it); never hand-edited
   |  jsondecode(file())
   v
terraform/modules/hybrid-ipam-intent                re-validation + typed outputs + SoT tags (provider-less)
   v
terraform/aws-vpc-ipam                              AWS VPC IPAM design: consumes module.intent.aws_allocation_cidr (18H)
```

| Concern | Owner |
|---|---|
| Address plan, reservations, roles, overlap knowledge | NetBox |
| Selection of the AWS child (policy + free space) | exporter, from NetBox state, deterministic |
| Contract shape and Terraform-side input validation | Terraform module |
| AWS objects (18H) | Terraform state, tagged with the NetBox prefix id, parent, change reference and intent hash |
| Drift between NetBox and AWS | Stage 18I reconciliation |

Terraform does **not** read NetBox live during a plan. Live scraping would make plans depend on API availability and
on every NetBox object, and would mix authorisation into Terraform. A deterministic, reviewable file in Git is the
contract instead.

## 3. Input contract (`hybrid-ipam-intent/v1`)

| Field | Value (current export) |
|---|---|
| `source` / `environment` / `purpose` | `netbox` / `simulated_lab` / `hybrid-cloud-ipam` |
| `owner` / `change_reference` | `Network Engineering (simulated owner role)` / `CHG-18G-1-HYBRID-INTENT` |
| `hybrid_parent` | `10.100.0.0/16`, NetBox id 7, status `reserved`, role `hybrid`, global table |
| `aws_allocation` | `10.100.0.0/20`, `/20`, `eu-west-1`, policy `lowest-aligned-free`, `recorded_in_netbox=false` |
| `validation` | `PASS`, 15/15 checks, `overlap_free=true` |
| `source_state_fingerprint` | sha256 of the canonical NetBox address state (prefixes, ranges, IPs in every VRF) |

There is no timestamp in the file, so the same NetBox state and policy always produce the same bytes. Run metadata
goes to the evidence files.

## 4. Child-allocation policy (the whole hybrid reservation is not AWS space)

The `/16` hybrid reservation belongs to the private data centre's hybrid strategy (cloud regions, other clouds, future
links). AWS receives only a **governed child**:

1. Find the parent by governed role (`hybrid`), global table, status `reserved`, inside the `10.0.0.0/8` RFC 1918
   aggregate, with environment `simulated_lab`. It must be unique.
2. Use the size from policy: one region receives a `/20`, which is 1/16 of the reservation and room for 16 × `/24` VPC
   allocations in 18H. Allowed range `/17`–`/24`, strictly longer than the parent.
3. Take the **lowest-addressed aligned `/20`** inside the parent that overlaps **no prefix, IP range or IP address in any
   VRF**. The parent itself and its supernets are excluded from this check.
4. Fail closed if no candidate exists or any check fails.

Result: `10.100.0.0/20`. Nothing else is allocated inside `10.100.0.0/16` in NetBox. The child is **not yet recorded in
NetBox**, because 18G does not write to NetBox. Recording it (or reconciling it after AWS allocation) is an 18H/18I
decision that needs approval.

> **Update (Stage 18H-A, 06 Dec 2026).** The child was reserved in NetBox (id 90, `CHG-18H-A-AWS-IPAM-RESERVATION`)
> before any AWS use, and the exporter now exports that reservation (`netbox_state=reserved`). The 18G results below
> describe the state at commit `eb5e013` and are kept unchanged; see `stage18h-aws-vpc-ipam.md`.

## 5. Validation: two layers

| Layer | What it proves | Where |
|---|---|---|
| Python / NetBox (complete DC state) | parent exists, unique, reserved, hybrid role, environment, inside aggregate; child inside parent, not equal, length in policy; no overlap with any allocation in any VRF; explicit class evidence: management, OOB, compute, storage, backup, DMZ, routing underlay, loopbacks, remote-site and other reserved blocks, 18F DCI (no addressing) | `69-…export.py`, `test_stage18g.py` (9 offline tests) |
| Terraform (contract) | contract/schema version, `source=netbox` + fingerprint, environment allow-list, owner, purpose, change reference, canonical parent and child CIDRs, child strictly inside parent, prefix length bounds and consistency, region allow-list, validation result PASS with `overlap_free` | `modules/hybrid-ipam-intent/variables.tf`, `tests/intent_contract.tftest.hcl` (16 runs) |
| Terraform root (mocked AWS provider) | the top-level pool would receive `10.100.0.0/20`, never the parent; regional and VPC sizes must fit; VPC count bounded | `aws-vpc-ipam/tests/root_contract.tftest.hcl` (4 runs) |

Terraform alone cannot know the private DC state, so overlap is proven by the exporter. Terraform refuses any intent that
does not carry that proof.

## 6. Reproducibility

NetBox unchanged → exporter run twice → identical sha256, equal to the committed file → `terraform fmt -check` →
`validate` → `terraform test` twice with the same result. Recorded by `70-stage18g-final-validation.py`, which also proves
zero NetBox writes since the 18F checkpoint (change-log total and delete count) and re-runs the 18D, 18E and 18F final
validations.

## 7. Security

Credentials never appear in `.tf`, tfvars, JSON, YAML, Markdown, logs or evidence. The 18H AWS stage will use the normal
AWS credential chain (CLI profile or SSO session) and nothing else. Stage 18G needs no credentials: the root tests use
`mock_provider "aws"`. State, plans, tfvars and `.terraform/` are git-ignored at `terraform/` and module level. The
provider lock file is committed. The final validator scans the commit list for AWS key patterns, credential keywords,
NetBox token assignments and the live token value, bearer tokens, passwords and private keys. It records locations only,
never values. It also runs the confidentiality and attribution scans.

## 8. Existing Terraform (discovered, reused, not recreated)

`terraform/aws-vpc-ipam/` (written on 03 Dec 2026, never committed, never initialised: no state, no lock file, no
provider cache) was kept and rewired. Its original `hybrid_cloud_cidr` variable delegated the **whole**
`10.100.0.0/16` to AWS, and its free `region` variable was independent of NetBox. Both are replaced by the intent contract
(`intent.tf`, `module.intent`). AWS resources (`aws_vpc_ipam`, pools, pool CIDRs, two empty VPCs at 18G; reduced in 18H-A to 0 VPCs by default, 1 maximum) remain as the 18H design
and were **not applied**. `RUN-TERRAFORM.ps1` is kept: its plan and apply stages contact AWS and belong to 18H.

## 9. Toolchain

Terraform CLI 1.17.2 (windows_amd64); AWS provider constraint `~> 5.60` (kept, not upgraded), resolved **5.100.0** and
pinned in `.terraform.lock.hcl`. The installed provider schema contains `aws_vpc_ipam`, `aws_vpc_ipam_scope`,
`aws_vpc_ipam_pool`, `aws_vpc_ipam_pool_cidr`, `aws_vpc_ipam_pool_cidr_allocation` and `aws_vpc_ipam_preview_next_cidr`.
The module needs Terraform `>= 1.9` (cross-variable validation). Git 2.56.1, Python 3.10.11.

## 10. Relationship to 18H

18H will review the plan with real credentials and then (only after approval) create: one IPAM (private scope), a
top-level pool with the validated child, a regional pool for the intent region, and optionally bounded empty VPC
allocations. Every object carries the SoT tags from `module.intent.tags`. No EC2 instance or VM is needed.

## 11. Limitations

- The child is selected by policy but not yet recorded in NetBox (no NetBox writes after the freeze without approval). *Resolved in 18H-A: reserved in NetBox, id 90.*
- Single region, single environment (`simulated_lab`), one contract version.
- Overlap is proven at export time. A NetBox change after export makes the committed intent stale; `--check` and the
  fingerprint detect this, but only when they are run.
- Terraform `expect_failures` proves that the intent variable is rejected, not which rule rejected it. Rule-specific
  assertions are in the Python tests.
- AWS-side behaviour (IPAM tier cost, pool provisioning time, allocation rules) is not demonstrated until 18H.

## 12. Results

| Check | Result |
|---|---|
| Export (write, then `--check`) | PASS 16/16, child `10.100.0.0/20`, intent sha256 `70755838…4d11`, byte-identical on every re-export |
| Python offline tests | 9/9 PASS |
| `terraform fmt -check -recursive` | PASS |
| `terraform validate` | module PASS, root PASS |
| `terraform test` | module 16/16, root 4/4 (mocked provider), identical on repeat |
| NetBox | change log 6467 = 18F checkpoint, deletes 291: **zero writes in 18G** |
| Regressions | 18D 35/35, 18E 53/53, 18F 57/57 |
| Scans | secrets 0, live token value 0, confidentiality 0, attribution 0 |

Two earlier final-validation runs are kept as evidence (FAIL 28/29 each, `18g-final-validation-20261206T030028Z` and
`…030615Z`). The first failed because `professional-ipam-gap-analysis.md` still had the old footer until audit 52 was
re-run with the neutral "Report source:" wording. The second failed because the attribution scan read the first run's
own scan report, which quotes that old footer line. The scan now records locations only and does not content-scan its
own 18G scan reports; they are still secret-scanned. No source file contained attribution.

Evidence: `07-testing/raw/stage18g/` (exports, final validation), `07-testing/processed/stage18g-terraform-foundation-validation.json`.
