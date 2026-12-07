# Stage 18H — AWS VPC IPAM (hybrid extension)

**Current state: Stage 18H-B — Deployment and validation.** The bounded AWS VPC IPAM was applied from the exact saved,
policy-checked plan. It was then read back live, matched against NetBox, and re-planned with no changes (§14).
Stage 18I (reconciliation) has not started.

**Stage 18H-A — Preflight and Plan** (§1–§13) closed at commit `a98b57c` with final validation PASS 34/34 and zero AWS writes.
Its sections are kept as the record of that checkpoint.

No application workloads or virtual machines are part of this artifact.

> NetBox owns address intent. Terraform consumes validated intent. Terraform does not become a competing IPAM source of truth.

## 1. NetBox-authoritative lifecycle

```
NetBox parent 10.100.0.0/16 (reserved, role hybrid, id 7)
  -> candidate 10.100.0.0/20 (lowest aligned free /20, 18G policy)
  -> validation (18G safety checks, every VRF)                       72 precheck / dry-run
  -> NetBox child reservation 10.100.0.0/20 (id 90)                  72 apply: 1 write
  -> read-back + invariants                                          72 apply / verify
  -> second apply                                                    72 idempotency: 0 writes
  -> intent export (netbox_state=reserved, aws_state=not_provisioned)  69 (write, then --check twice)
  -> Terraform (require_netbox_reservation = true)                   real saved plan, analysed by 73
  -> AWS                                                             18H-B only, after review
```

AWS is never first. Terraform refuses an intent whose child is not an approved NetBox reservation
(`recorded_in_netbox`, `netbox_state = reserved`, `netbox_id`).

## 2. Hybrid parent and reserved AWS child

| Item | Value |
|---|---|
| Parent | `10.100.0.0/16`, NetBox id 7, status reserved, role Hybrid Cloud (`hybrid`), global table, inside the RFC 1918 aggregate `10.0.0.0/8` |
| AWS child | `10.100.0.0/20`, NetBox id 90, status reserved, role `hybrid`, global table, scope Dublin Private Data Centre site, owner Network Engineering |
| Governance fields (existing schema only) | `environment = simulated_lab`, `change_ticket = CHG-18H-A-AWS-IPAM-RESERVATION`, `aws_sync_state = pending` (exported as `aws_state = not_provisioned`), `automation_owner = python`, `terraform_managed = false` |
| Description | "AWS hybrid IPAM allocation (eu-west-1) - reserved in NetBox; AWS not yet provisioned" |
| Region | `eu-west-1` |

The rest of the reservation (15 × /20) stays with NetBox for other regions, clouds or remote sites. The whole `/16` is
never delegated: the plan check `hybrid_parent_never_delegated` and the Terraform module validation both enforce it.

## 3. NetBox reservation (the only NetBox write in 18H-A)

Script `05-automation/72-stage18h-netbox-reservation.py` follows the existing gate. In read-only modes the HTTP session refuses
everything except GET/HEAD/OPTIONS; in apply it also allows one POST, to `ipam/prefixes/`. DELETE is refused by the engine.

| Gate | Evidence (`07-testing/raw/stage18h/`) | Result |
|---|---|---|
| discover / plan / precheck / dry-run | `18h-a-reservation-{discover,plan,precheck,dry-run}-*.json` | PASS; expected writes 1 |
| apply | `18h-a-reservation-apply-20261206T084527Z.json` | 1 POST, HTTP 201, `HTTP_SUCCESS_AND_CONVERGED`, id 90; all post-checks PASS |
| verify | `18h-a-reservation-verify-20261206T084749Z.json` | read-back equals desired; safety checks PASS in reservation mode |
| idempotency (second apply) | `18h-a-reservation-idempotency-20261206T084642Z.json`, re-confirmed `…090745Z` | 0 writes |

Change-log delta of the apply = 1 (equal to the writes). The delete count is unchanged at 291.

## 4. Baseline evolution (authorised, not silent)

Adding the child legitimately changes the NetBox prefix set, so NetBox is **not** byte-identical to the 18F/18G state.

```
pre-18H authorised state     (18D-r2 baseline artifact, immutable, not rewritten)
  -> approved change CHG-18H-A-AWS-IPAM-RESERVATION   (05-automation/config/authorised-baseline-changes.json)
  -> post-reservation baseline (07-testing/raw/stage18h/18h-a-post-reservation-baseline-20261206T084749Z.json)
```

`stage18d_engine.split_authorised_prefixes()` takes out of the protected `prefixes_semantic` hash only a prefix that
**exactly** matches the declared addition (CIDR, VRF, status, role, scope, is_pool, mark_utilized, tenant), and reports it as
an authorised addition. Any other new prefix, or the same CIDR with different semantics, still fails the invariant (offline
tests in `test_stage18h.py`). Protected infrastructure is unchanged: T01–T10 canonical addresses, 18C topology, ASNs, BGP
intent, loopbacks, /31 links, config context, OOB/console, Power A/B, cooling, 18D/18E/18F state and the delete count.
The 18G validator (70) compared NetBox with the 18F change-log total. After this approved write it is a historical check,
and 74 replaces it for 18H-A.

## 5. Intent contract

The exporter `69-stage18g-hybrid-intent-export.py` has a reservation mode. When NetBox holds a hybrid child inside the
parent with `change_ticket = CHG-18H-A-AWS-IPAM-RESERVATION`, it exports that reservation. It then re-validates it: status
reserved, aligned, policy length, environment, overlap-free in every VRF, and equal to what the selection policy chooses
(21/21 checks).

The contract stays `hybrid-ipam-intent/v1`. The only additions are optional fields in `aws_allocation`: `netbox_id`,
`netbox_state` and `aws_state`. This is backward compatible, so the schema version was not bumped. Current intent:

| Field | Value |
|---|---|
| hybrid_parent | `10.100.0.0/16` (id 7) |
| aws_reserved_child (= `aws_allocation.cidr`) | `10.100.0.0/20` (id 90) |
| netbox_state / aws_state | `reserved` / `not_provisioned` |
| region | `eu-west-1` |
| sha256 | `a3a55ebd9a93fad2ec85f11fc31ddca73f2aaad9e6638febe24d6af738e53541`; identical bytes on every `--check` run |

## 6. AWS read-only preflight (eu-west-1)

Script `71-stage18h-aws-preflight.py` is restricted to `get-*` / `describe-*` calls and is redacted: no account ID, ARN, owner ID,
resource ID or profile detail is written.

| | First (`…083328Z`) | Pre-plan (`…090615Z`) | Post-plan (`…091054Z`) |
|---|---|---|---|
| Identity valid | yes | yes (process profile) | yes (process profile) |
| Existing IPAMs / IPAM pools | 0 / 0 | 0 / 0 | 0 / 0 |
| VPCs / subnets | 2 / 5 | 2 / 5 | 2 / 5 |
| ENIs (attached) | 1 (1) | 1 (1) | 1 (1) |
| Active private IPv4 | 1 | 1 | 1 |
| Elastic IPs | 0 | 0 | 0 |
| Existing VPC CIDRs | `10.10.0.0/16`, `172.31.0.0/16` | same | same |
| Overlap with `10.100.0.0/20` | none (PASS) | none (PASS) | none (PASS) |

NETBOX_OVERLAP_CHECK = PASS (exporter, every VRF). AWS_OVERLAP_CHECK = PASS (VPC, subnet and pool CIDRs).

Existing finding, outside 18H-A scope: the separate lab VPC `10.10.0.0/16` overlaps the private-DC management block. It is
left unchanged and is input for 18I reconciliation.

## 7. Tier and cost (ESTIMATE)

- **Tier: IPAM Advanced.** On the official VPC pricing page (IPAM tab), private IPv4 management is listed as "Not Available"
  in the Free Tier and "Available" in the Advanced Tier. The design therefore sets `tier = "advanced"`, which the plan check
  confirms.
- **Pricing source:** AWS Price List API at execution time (service `AmazonVPC`, operation `IPAM-Active-IP`, EU (Ireland)),
  cross-checked with https://aws.amazon.com/vpc/pricing/.
  - Rate: **USD 0.00027 per active IP address per hour**.
  - An *active* IP is an address or prefix on an ENI that is attached to a resource.
  - Unattached ENIs, empty pools and an empty VPC are not billed.
  - IPAM counts active IPs in every VPC of its operating region, not only those allocated from pools.
- **Basis:** 1 active private IPv4 found by the fresh preflight. The planned design adds 0. The 4096 addresses of the `/20`
  are **not** the billing basis.

| ESTIMATE | USD |
|---|---|
| hourly | 0.00027 |
| daily | 0.0065 |
| 30-day | 0.1944 |

The materiality threshold in the preflight is USD 10 per 30 days, and the estimate is far below it. This is an estimate,
not an invoice. Taxes and other services are not included.

## 8. Authentication

- The operator's local `aws login` (short-lived credentials) is the source.
- The pinned provider `hashicorp/aws` 5.100.0 cannot read the `aws login` session directly; it was not upgraded for this
  reason. Terraform therefore uses a local **`credential_process`** profile (`ipam-terraform-process`, calling
  `aws configure export-credentials --format process`). This is the AWS compatibility mechanism for tools and SDKs that do
  not consume `aws login` credentials.
- The profile exists only in the operator's own `~/.aws/config` and is passed through the existing `aws_profile` variable.
- No access key was created. No credential is stored in the repository, in tfvars, in logs or in evidence. Only
  `AWS_IDENTITY_VALID` and `PROCESS_PROFILE_VALID` booleans are recorded.
- One earlier plan attempt failed before the plan was produced (the session had expired and the provider could not use the
  login cache). That partial binary was deleted and is not evidence.

## 9. IPAM pool hierarchy and Terraform resources

```
aws_vpc_ipam.hybrid                    tier advanced, operating region eu-west-1
  private default scope
    aws_vpc_ipam_pool.top_level        locale none
      aws_vpc_ipam_pool_cidr.top_level 10.100.0.0/20  (= NetBox id 90; never 10.100.0.0/16)
      aws_vpc_ipam_pool.regional       locale eu-west-1, allocation /24 default (/24-/28)
        aws_vpc_ipam_pool_cidr.regional netmask /20 from the top-level pool
        aws_vpc.test                   count 0 by default (1 maximum; the earlier two-VPC design is withdrawn)
```

- All resource types were checked against the installed provider schema (5.100.0).
- Only the generic academic tags are applied (provider `default_tags`): `Project = Private-Data-Centre-IPAM`,
  `Environment = simulated-lab`, `ManagedBy = Terraform`, `SourceOfTruth = NetBox`, `Purpose = hybrid-ipam-research`,
  `Stage = 18H`. Pools also carry a descriptive `Name`.
- Credential-free checks (Terraform 1.17.2): `terraform init` (lockfile readonly), `fmt -check` and `validate` all PASS.
  `terraform test` passes 19/19 in the module (including the reservation gate) and 5/5 in the root (mocked provider,
  0 VPC default, 1 allowed, 2 rejected, academic tags, Advanced tier).

## 10. Real saved plan

| Item | Result |
|---|---|
| Command | `terraform plan -var-file=example.tfvars -var=aws_profile=ipam-terraform-process -out=18h-a.tfplan` (binary git-ignored, never committed) |
| Summary | **5 to add, 0 to change, 0 to destroy, 0 to replace** |
| Resource types | `aws_vpc_ipam` (1), `aws_vpc_ipam_pool` (2), `aws_vpc_ipam_pool_cidr` (2) |
| Planned VPCs | 0 |
| Unexpected resources | 0. No EC2, subnet, NAT, internet gateway, Transit Gateway, VPN, Elastic IP, load balancer, RDS, EKS, ECS, IAM user or access key |
| Top-level pool CIDR | `10.100.0.0/20`, which is not `10.100.0.0/16` |
| Drift on existing objects | none |
| Policy analysis | `73-stage18h-plan-analysis.py`: 12/12 PASS (`18h-a-plan-analysis-20261206T091053Z.json`) |
| State | no `terraform.tfstate` created |

AWS discovery immediately before and after the plan is identical (§6), so **AWS writes = 0**. A plan is not an authorisation
to write.

## 11. Risk

| Risk | Control |
|---|---|
| Delegating the whole hybrid reservation | exporter policy, Terraform module validation and plan check (`hybrid_parent_never_delegated`) |
| AWS consuming space NetBox has not reserved | `require_netbox_reservation = true` and the lifecycle gate (§1) |
| Unexpected cost | read-only preflight with the active-IP basis; 0 VPCs; materiality stop at USD 10 per 30 days |
| Plan drifting from NetBox | `--check` and the state fingerprint before any 18H-B apply; re-plan if NetBox changes |
| Credential leakage | `credential_process` outside the repository; secret, ARN and token scans over the commit list |
| Silent baseline rewrite | immutable 18D-r2 baseline; exact-match authorised-change register |

## 12. Limitations

- No AWS object exists yet. AWS-side behaviour is not demonstrated: pool provisioning time, IPAM discovery and actual billing.
- The cost is an estimate based on one active IP at the time of the preflight. Other activity in the region would change it.
- One region, one environment and one child.
- NetBox ↔ AWS synchronisation (`aws_sync_state` → synced/drift) and reconciliation are 18I work.
- The plan is valid only for the NetBox state and AWS account state observed in this run.

## 13. Next step after 18H-A (as planned at the 18H-A checkpoint)

After review: re-run the preflight and the intent `--check`, re-plan, and apply exactly the saved plan (5 resources, 0 VPCs).
Then capture outputs, update `aws_sync_state` through a separately approved, gated NetBox change, and move to 18I read-only
reconciliation. This was carried out in Stage 18H-B (§14).

## 14. Stage 18H-B — Deployment and validation

| Step | Evidence (`07-testing/raw/stage18h/`) | Result |
|---|---|---|
| B0 fresh pre-apply gate | `18h-aws-preflight-20261206T092909Z.json` (`18h-b-pre-apply`); intent `--check` | identity valid (credential_process), eu-west-1, 0 IPAMs, 2 VPCs, 1 active IP, no overlap; intent sha256 `a3a55ebd…` unchanged (id 90, reserved, not_provisioned); fmt / validate PASS; tests 19/19 and 5/5 |
| B1 fresh saved plan | `18h-b-preapply-plan-analysis-20261206T093045Z.json` | `18h-b-preapply.tfplan`: 5 add, 0 change, 0 destroy, 0 replace, 0 VPC, 0 unexpected; identical resource set to the approved 18H-A plan (13/13 PASS) |
| B2 apply | `18h-b-apply-20261206T093219Z.json` | `terraform apply -input=false 18h-b-preapply.tfplan` (the exact saved plan): **5 added, 0 changed, 0 destroyed** |
| B3/B4 live read-back + NetBox ↔ AWS | `18h-b-aws-readback-20261206T093300Z.json` | 21/21 PASS; **MATCH** |
| B5 Terraform idempotency | `18h-b-postapply-plan-analysis-20261206T093353Z.json` | "No changes. Your infrastructure matches the configuration."; 0 add / 0 change / 0 destroy |
| B6 cost re-check | `18h-aws-preflight-20261206T093400Z.json` (`18h-b-post-apply`) | 1 project IPAM, 0 other IPAMs, project pool CIDRs = {`10.100.0.0/20`}, VPCs still 2, active IP basis 1 |
| B7 NetBox lifecycle metadata | `18h-b-netbox-provisioned-{plan,precheck,dry-run,apply,verify,idempotency}-*.json` | first apply 1 PATCH (converged), second apply 0 writes; CIDR, status, role, scope, owner unchanged |
| B8 intent regeneration | `18h-export-write-*` / `18h-export-check-*` (after 093901Z) | sha256 `1f421fd9bd8c782f328a5f4e22754573ba488ff50866f6d5d44cfd88960fa630`, byte-identical on repeat |

**Live AWS state.** Resource IDs are not published; the evidence stores sha256 fingerprints only.

| Object | Value |
|---|---|
| AWS VPC IPAM | tier **advanced**, home region eu-west-1, operating region eu-west-1, state create-complete, generic academic tags |
| Scope | private default scope (private, create-complete) |
| Top-level pool | private scope, no locale, provisioned CIDR **`10.100.0.0/20`** (never `10.100.0.0/16`) |
| Regional pool | locale **eu-west-1**, sourced from the top-level pool, provisioned `10.100.0.0/20`, default allocation /24 |
| VPCs created by the project | **0**; no workload, EC2, subnet, NAT, gateway, VPN or Elastic IP |
| Terraform state (local, git-ignored) | exactly the 5 approved resources plus `data.aws_region.current` |

**NetBox ↔ AWS (bounded deployment check, not the 18I engine).** NetBox parent `10.100.0.0/16` is reserved and child
`10.100.0.0/20` (id 90) is reserved. AWS IPAM child space is `10.100.0.0/20` in eu-west-1. Result: **MATCH**.

**Terraform idempotency and drift.** The first analysis of the post-apply plan
(`18h-b-postapply-plan-analysis-20261206T093322Z.json`) stopped on `resource_drift`. Terraform planned no action. The
"drift" was the provider normalising unset maps on read: `tags` on the IPAM and `allocation_resource_tags` on the two pools
went from `null` to `{}`, and no value changed. The analysis now separates this normalisation-only drift, which it records,
from material drift, which fails the check. The re-analysis passes with material drift 0. Both evidence files are kept.

*Stage 18I-0B update.* The first STOP was correct fail-closed behaviour: Terraform reported a difference that the
analysis could not yet classify, so the pipeline stopped until the difference was understood. The 18H-B re-analysis then
treated "both sides empty" as benign for any attribute, which was broader than the evidence. Stage 18I replaced it with
an explicit allowlist (`05-automation/hybrid_drift_policy.py`): `null` ↔ `{}` is benign only for `tags` and
`allocation_resource_tags` (the attributes observed here), only when both values are empty maps, and only when Terraform
plans no action. Everything else, including `tags_all`, stays material. The two 18H-B evidence files above are unchanged;
the re-analysis under the allowlist is `07-testing/raw/stage18i/18i-0b-drift-policy-reanalysis-20261207T060801Z.json`.

**Cost (ESTIMATE).** The pre-apply and post-apply active-IP basis is the same: 1 active IP. That gives USD 0.00027/h,
USD 0.0065/day and USD 0.19 per 30 days. The pools and the IPAM add no active IPs. This is not billing data; actual
charges appear only in AWS billing.

**NetBox lifecycle (existing field model, `CHG-18H-B-AWS-IPAM-PROVISIONED`).**

| | 18H-A | 18H-B |
|---|---|---|
| `status` | reserved | reserved (unchanged) |
| `aws_sync_state` → contract `aws_state` | pending → `not_provisioned` | synced → `provisioned` |
| `terraform_managed` | false | true |
| `change_ticket` | CHG-18H-A-AWS-IPAM-RESERVATION | CHG-18H-B-AWS-IPAM-PROVISIONED |

The metadata update was gated on real evidence: the AWS read-back PASS with MATCH, and the post-apply plan no-op. The
reservation keeps its identity through the policy's `reservation_change_references` lineage. The approved change is
recorded in `05-automation/config/authorised-baseline-changes.json`. The post-provisioning baseline is
`18h-b-post-provisioning-baseline-20261206T093752Z.json`.

**Intent hash lineage.**

```
18H-A intent sha256 a3a55ebd...d41 (netbox_state reserved, aws_state not_provisioned)
  -> authorised AWS apply (18H-B2)
  -> authorised lifecycle metadata update (CHG-18H-B-AWS-IPAM-PROVISIONED)
  -> 18H-B intent sha256 1f421fd9...a630 (netbox_state reserved, aws_state provisioned)
```

The hash changed because the lifecycle state changed. Re-planning with the new intent still gives no changes, because only
metadata changed and the CIDR, region and tags did not.

**Validation.** `77-stage18h-b-final-validation.py` writes `07-testing/processed/stage18h-b-deployment-validation.json`. It
checks: 18H-A closed; fresh read-back and MATCH; fresh post-apply plan with no changes; NetBox lifecycle; intent
determinism; Terraform checks; cost; the 18D/18E/18F regressions; offline tests; and the scans.

**Limitations (18H-B).** No VPC has been allocated from the pool, so pool allocation is designed but not exercised.
Reconciliation and drift detection are not continuous; that is Stage 18I. One region. The cost is an estimate.

**Next: Stage 18I — NetBox ↔ AWS hybrid reconciliation** (read-only first). Not started.

Evidence: `07-testing/raw/stage18h/`, `08-evidence/logs/stage18h/`, and the final validation in
`07-testing/processed/stage18h-a-preflight-plan-validation.json` (`74-stage18h-a-final-validation.py`).
