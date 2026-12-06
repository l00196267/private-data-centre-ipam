# AWS VPC IPAM proof of concept (bounded extension)

**Purpose.** Show hybrid address governance between the private data centre source
of truth (NetBox) and the cloud. **Stage 18G** rewired this configuration to the validated intent
contract (`../intent/hybrid-ipam-intent.json`, see `../README.md`): NetBox keeps the hybrid
reservation `10.100.0.0/16`; only a validated, overlap-free **child** (currently `10.100.0.0/20`,
chosen by the read-only exporter) is handed to AWS VPC IPAM, which then hands out VPC CIDRs by API
(the cloud-side equivalent of NetBox next-available allocation, T01/T02). It is an *extension* of the
artifact, not part of the T01-T10 controlled experiment. **Nothing here has been applied; apply is
Stage 18H and requires review.**

```
NetBox (private DC)                     AWS VPC IPAM (intent region)
10.0.0.0/8 corporate
 └─ 10.100.0.0/16 reserved (stays)
     └─ AWS child /20 (validated) ──►  top-level pool = child
                                        └─ regional pool /20 (locale = region)
                                            ├─ ipam-poc-vpc-1  /24 (allocated by IPAM)
                                            └─ ipam-poc-vpc-2  /24 (allocated by IPAM)
```

**Scope / cost.** 1 IPAM (Advanced tier - required for private IPv4 pools), 2 pools,
2 *empty* VPCs (no subnets, NAT, gateways or instances). Advanced tier bills per
active IP per hour; empty VPCs have no active IPs, but IPAM discovery also counts
active IPs of other VPCs in the region. Expected cost: cents to low single-digit USD
per month. Destroy after evidence capture unless kept for the demo.

**Governance finding (pre-apply, 03 Dec 2026, read-only).** The account already holds
`hybrid-vpn-dissertation-lab-vpc` = `10.10.0.0/16`, which overlaps the private DC
Management block `10.10.0.0/16`. `45-hybrid-ipam-reconcile.py` reports it as
`CONFLICT`. It is deliberately left unchanged (separate dissertation lab) and used as
a real example of why a shared source of truth is needed before hybrid connectivity.

## Credential-free checks (Stage 18G)

```powershell
terraform fmt -check -recursive ..
terraform init -input=false
terraform validate
terraform test          # mocked AWS provider: no credentials, no API calls, no state
```

## Run against AWS (Stage 18H only, after review)

```powershell
cd "C:\Users\willy\OneDrive\Área de Trabalho\Private-Data-Centre-IPAM\terraform\aws-vpc-ipam"
.\RUN-TERRAFORM.ps1 -Stage plan       # no changes; saves plan + logs
.\RUN-TERRAFORM.ps1 -Stage apply      # asks YES
.\RUN-TERRAFORM.ps1 -Stage evidence   # outputs + reconciliation (read-only)
.\RUN-TERRAFORM.ps1 -Stage destroy    # asks YES; only this state's resources
```

Logs: `08-evidence/logs/terraform-*.txt`. State stays local and is git-ignored
(`terraform.tfstate`), never committed.
