# AWS VPC IPAM proof of concept (bounded extension)

**Purpose.** Show hybrid address governance between the private data centre source
of truth (NetBox) and the cloud. **Stage 18G** rewired this configuration to the validated intent
contract (`../intent/hybrid-ipam-intent.json`, see `../README.md`): NetBox keeps the hybrid
reservation `10.100.0.0/16`; only a validated, overlap-free **child** (`10.100.0.0/20`, **reserved in NetBox
in Stage 18H-A** under `CHG-18H-A-AWS-IPAM-RESERVATION`, NetBox id 90, then exported) is handed to AWS VPC IPAM, which then hands out VPC CIDRs by API
(the cloud-side equivalent of NetBox next-available allocation, T01/T02). It is an *extension* of the
artifact, not part of the T01-T10 controlled experiment. **Stage 18H-A produced and validated a real saved
plan; Stage 18H-B applied exactly that resource set (5 resources, 0 VPCs) from a fresh saved plan, read it back
live from AWS and confirmed a post-apply plan with no changes** (`03-architecture/stage18h-aws-vpc-ipam.md` §14). No application workloads or virtual
machines are part of this artifact.

```
NetBox (private DC)                     AWS VPC IPAM (intent region)
10.0.0.0/8 corporate
 └─ 10.100.0.0/16 reserved (stays)
     └─ 10.100.0.0/20 reserved (18H-A) ──►  private scope -> top-level pool = child
                                             └─ regional pool /20 (locale = eu-west-1)
                                                 └─ 0 VPCs by default; 1 empty /24 maximum
```

**Scope / cost.** 1 IPAM (Advanced tier - required for private IPv4 management), 2 pools,
2 pool CIDRs, 0 VPCs by default (`test_vpc_count` 0 or 1; the former two-VPC design is withdrawn).
Advanced tier bills per active IP address per hour (IP on an ENI attached to a resource); pools and
an empty VPC add none, but IPAM also counts active IPs of existing VPCs in the region. The 18H-A
estimate is in `03-architecture/stage18h-aws-vpc-ipam.md` (labelled ESTIMATE).

**Governance finding (pre-apply, 03 Dec 2026, read-only).** The account already holds
`hybrid-vpn-dissertation-lab-vpc` = `10.10.0.0/16`, which overlaps the private DC
Management block `10.10.0.0/16`. It is not project-governed (no project tag, not allocated from the project
pools), so the Stage 18I reconciler (`05-automation/78-stage18i-hybrid-reconcile.py`) reports it as an
**out-of-scope observation**, not as a project classification. It is deliberately left unchanged (separate
dissertation lab) and used as a real example of why a shared source of truth is needed before hybrid connectivity.

## Credential-free checks (Stage 18G / 18H-A)

```powershell
terraform fmt -check -recursive ..
terraform init -input=false
terraform validate
terraform test          # mocked AWS provider: no credentials, no API calls, no state
```

## Credentials for a real plan (18H-A)

The normal local AWS credential chain is used; nothing is stored in this repository. The pinned provider
(5.100.0) does not read the newer `aws login` session directly, so a local **`credential_process`** profile
(the AWS compatibility mechanism for tools/SDKs that do not consume `aws login` credentials) bridges it. It
lives only in the user's own `%USERPROFILE%\.aws\config`, never in Git:

```ini
[profile ipam-terraform-process]
credential_process = aws configure export-credentials --profile <login-profile> --format process
region = eu-west-1
```

```powershell
aws login
terraform plan -input=false -var-file=example.tfvars -var=aws_profile=ipam-terraform-process -out=18h-a.tfplan
python ..\..-automation;-stage18h-plan-analysis.py     # offline, fail-closed policy analysis of the saved plan
```

`*.tfplan`, state and `.terraform/` are git-ignored; no access keys are created or used.

## Run against AWS (applied in Stage 18H-B; destroy only on an explicit decision)

```powershell
cd "C:\Users\willy\OneDrive\Área de Trabalho\Private-Data-Centre-IPAM\terraform\aws-vpc-ipam"
.\RUN-TERRAFORM.ps1 -Stage plan       # no changes; saves plan + logs
.\RUN-TERRAFORM.ps1 -Stage apply      # asks YES
.\RUN-TERRAFORM.ps1 -Stage evidence   # outputs + reconciliation (read-only)
.\RUN-TERRAFORM.ps1 -Stage destroy    # asks YES; only this state's resources
```

Logs: `08-evidence/logs/terraform-*.txt`. State stays local and is git-ignored
(`terraform.tfstate`), never committed.

**State protection (Stage 18I-0A).** The local state is the management record of real AWS resources. A private
byte-copy backup is kept outside the repository (its location is never published); `python
05-automation/78-stage18i-hybrid-reconcile.py state-protection`, with `IPAM_STATE_BACKUP_DIR` pointing to that private
directory, verifies that the backup hash equals the live state hash and that no state file is tracked by Git
(`terraform state pull` re-serialises the JSON, so a byte copy is used for the hash comparison). The state body is never
printed or stored as evidence. *Production recommendation:* a secured remote backend with state locking, encryption,
versioning and controlled access. It is deliberately not added for this bounded single-user PoC, which keeps the
protected local state until the experiment is destroyed or archived.

**Read-only reconciliation (Stage 18I).** `.\RUN-TERRAFORM.ps1 -Stage evidence` (or `python
05-automation/78-stage18i-hybrid-reconcile.py live --profile <local profile>`) compares NetBox intent, this Terraform
state and live AWS VPC IPAM, and classifies the result; it never writes and never remediates. See
`03-architecture/hybrid-ipam-comparison.md`.
