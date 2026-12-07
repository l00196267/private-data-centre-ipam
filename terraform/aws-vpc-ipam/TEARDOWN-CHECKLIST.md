# AWS VPC IPAM teardown checklist (future, controlled)

**Status: PREPARED - NOT EXECUTED.** Current decision: `AWS_LIFECYCLE_DECISION = KEEP_TEMPORARILY_FOR_FINAL_EVIDENCE_CAPTURE`
(`03-architecture/FINAL-IMPLEMENTATION-FREEZE.md` §7). Run this checklist only as its own authorised stage.

Scope: only the five resources in this Terraform state (`aws_vpc_ipam.hybrid`, `aws_vpc_ipam_pool.top_level`,
`aws_vpc_ipam_pool.regional`, `aws_vpc_ipam_pool_cidr.top_level`, `aws_vpc_ipam_pool_cidr.regional`). Nothing else in
the AWS account is touched. No manual deletion in the console.

## Preconditions (all must be true)

- [ ] Every AWS figure in `09-paper/FIGURE-MANIFEST.md` is captured, privacy-reviewed and marked APPROVED FOR WORD = YES
      (or explicitly replaced by a project-generated diagram).
- [ ] Final AWS evidence is frozen in `08-evidence/FINAL-EVIDENCE-MANIFEST.md`.
- [ ] The paper no longer needs the live AWS console.
- [ ] The owner has recorded the teardown decision (new decision value in the freeze document, with date).

## Procedure

1. Sign in with the local short-lived login (`aws login`); the Terraform profile is the local `credential_process` profile
   described in `README.md`. No access keys.
2. Read-only pre-check from the repository root:
   `python 05-automation/78-stage18i-hybrid-reconcile.py live --profile ipam-terraform-process` → classification MATCH.
3. State protection: `python 05-automation/78-stage18i-hybrid-reconcile.py state-protection` (with
   `IPAM_STATE_BACKUP_DIR` set) → state hash equal to the private backup.
4. Saved destroy plan, from `terraform/aws-vpc-ipam`:
   `terraform plan -destroy -input=false -var-file=example.tfvars -var=aws_profile=ipam-terraform-process -out=teardown.tfplan`
5. Review: `terraform show teardown.tfplan` must list exactly the five resources above as destroy, and nothing to add or
   change. Stop on any difference.
6. Apply the exact reviewed plan: `terraform apply teardown.tfplan`. Pool CIDR deprovisioning and IPAM deletion can take
   several minutes; do not interrupt.
7. Post-checks:
   - `terraform state list` returns nothing;
   - read-only AWS check: no project-tagged IPAM, pool or pool CIDR remains in eu-west-1;
   - billing: no further IPAM charges after the deletion date.
8. NetBox lifecycle: the child `10.100.0.0/20` still records `aws_sync_state = synced`. Changing it is a separate gated
   NetBox change (change reference, precheck → apply → read-back → idempotency). The parent `10.100.0.0/16` reservation
   stays.
9. Evidence: record the plan summary, the apply result and the post-checks (no account ID, ARN or resource ID), then commit.
10. Keep the private state backup until step 7 has passed; dispose of it afterwards according to the owner's decision.

Note: `RUN-TERRAFORM.ps1 -Stage destroy` runs `terraform destroy` after typing YES. For the final teardown the saved,
reviewed destroy plan above is preferred, because it is the same reviewed-plan practice used for the 18H-B apply.
