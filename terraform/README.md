# Terraform - hybrid IPAM foundation (Stage 18G)

NetBox owns address intent. Terraform consumes validated intent. Terraform does not become a competing IPAM source of truth.

```
NetBox (SoT) --GET only--> 05-automation/69-stage18g-hybrid-intent-export.py --fail closed-->
    intent/hybrid-ipam-intent.json (contract hybrid-ipam-intent/v1, schema intent/hybrid-ipam-intent.schema.json)
        --> modules/hybrid-ipam-intent (provider-less re-validation, typed outputs, SoT tags)
            --> aws-vpc-ipam (AWS VPC IPAM design; real plan in 18H-A, NOT applied - apply is 18H-B)
```

| Path | Role |
|---|---|
| `intent/hybrid-ipam-intent.json` | deterministic export of the validated AWS child of the NetBox hybrid reservation (never hand-edited) |
| `intent/hybrid-ipam-intent.schema.json` | contract schema |
| `modules/hybrid-ipam-intent/` | Terraform-side validation (CIDR, parent/child containment, environment, region, owner, purpose, SoT metadata, validation result) + `tests/` |
| `aws-vpc-ipam/` | root module consuming the intent; `tests/` use a mocked AWS provider |

Credential-free verification: `terraform fmt -check -recursive`, `terraform init`, `terraform validate`, `terraform test`
in both module directories. No `terraform apply` in Stage 18G. State, plans and tfvars are git-ignored; the provider lock
file is committed. Design and evidence: `03-architecture/stage18g-terraform-foundation.md`.
