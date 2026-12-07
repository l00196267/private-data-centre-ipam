# Hybrid IPAM reconciliation: NetBox intent, Terraform declared state, AWS VPC IPAM live state (Stage 18I)

Stage 18I adds a deterministic, **read-only** three-way reconciliation between the private-DC source of truth (NetBox),
the Terraform management record and the live AWS VPC IPAM objects created in Stage 18H-B. It detects and classifies
differences; it never writes and never remediates.

| Item | Location |
|---|---|
| Classification engine (pure logic, no I/O) | `05-automation/stage18i_reconcile.py` |
| Live collector / CLI (guarded clients) | `05-automation/78-stage18i-hybrid-reconcile.py` |
| Drift-normalisation allowlist | `05-automation/hybrid_drift_policy.py` |
| Offline tests | `05-automation/test_stage18i.py` |
| Sanitised live fixture | `05-automation/config/stage18i-reconciliation-fixture.json` |
| Final validation | `05-automation/79-stage18i-hybrid-reconciliation-validation.py` → `07-testing/processed/stage18i-hybrid-reconciliation-validation.json` |
| Live evidence | `07-testing/raw/stage18i/18i-live-reconciliation-20261207T071844Z.json`, `18i-readonly-proof-20261207T071844Z.json` |
| Fixture evidence | `07-testing/raw/stage18i/18i-fixture-reconciliation-20261207T072043Z.json` |

## 1. Authority model

| System | Role | Rule |
|---|---|---|
| NetBox | authoritative **intent** | hybrid parent `10.100.0.0/16` (reserved, never delegated as a whole) and the governed AWS child `10.100.0.0/20` with its lifecycle metadata (`aws_sync_state`, `terraform_managed`, change lineage, environment, ownership) |
| Terraform | **declared** management state | which AWS objects are managed and with which attributes; never a competing IPAM |
| AWS VPC IPAM | **observed** live state | what exists in the account and region; never the authority for private-DC intent |

Address authority is always decided against NetBox. A difference between Terraform and AWS is a management-record
difference (METADATA_DRIFT or MISSING_IN_AWS), not a change of intent.

## 2. Read-only guarantee

Every external call goes through one guarded client per system; a forbidden operation raises `BLOCKED_BY_POLICY` before
anything is sent.

| System | Allowed | Blocked (self-tested on every live run) |
|---|---|---|
| NetBox | GET, HEAD, OPTIONS | POST, PATCH, PUT, DELETE |
| AWS (ec2, sts) | `describe-*`, `get-*`, `list-*` | create / modify / delete / allocate / provision / release / tag verbs, any other service |
| Terraform | `show`, `state list`, `state show`, `plan`, `output`, `version`, `validate` | `apply`, `destroy`, `import`, `state rm/mv/push`, `refresh`, `taint`, `-destroy`, `-auto-approve`, `-replace`, `-target` |

Live run 20261207T071844Z: NetBox 3 GET and 0 writes (change log 6469 → 6469); AWS 18 read calls and 0 writes (two
complete read passes, observed fingerprint identical before and after:
`8b60b94c2c4c…`); Terraform `show` + `state list` only, state SHA-256 unchanged; guard self-test 22/22
`BLOCKED_BY_POLICY`. Evidence stores fingerprints (SHA-256 prefixes) instead of account IDs, ARNs or resource IDs.

## 3. Three-way result (live, 20261207T071844Z)

| Attribute | NetBox intent | Terraform declared | AWS live | Result |
|---|---|---|---|---|
| Hybrid parent | `10.100.0.0/16` reserved, role Hybrid Cloud | `10.100.0.0/16` (intent contract parent; no Terraform resource) | never delegated | MATCH |
| AWS child | `10.100.0.0/20` reserved | top-level pool CIDR `10.100.0.0/20` | top-level pool CIDR `10.100.0.0/20` | MATCH |
| Region | eu-west-1 | regional pool locale eu-west-1 | IPAM home region eu-west-1; regional pool locale eu-west-1 | MATCH |
| Tier | policy: Advanced | advanced | advanced | MATCH |
| Scope | private | private default scope | private default scope | MATCH |
| Top pool | `10.100.0.0/20`, no locale | `10.100.0.0/20` | `10.100.0.0/20`, no locale | MATCH |
| Regional pool | `10.100.0.0/20` in eu-west-1, sourced from the top pool | `10.100.0.0/20` | `10.100.0.0/20`, eu-west-1, source = top pool | MATCH |
| Allocation policy | /24 per VPC | default /24, min /24, max /28 | default /24, min /24, max /28 | MATCH |
| Lifecycle / sync state | `aws_sync_state` synced, `terraform_managed` true | 5 managed resources | provisioned | MATCH |
| Unexpected allocation | none approved | none declared | none (only the structural top → regional pool allocation; 0 VPCs) | MATCH |

**Overall: MATCH**, `safe_to_continue` true, `auto_remediation` false. Fingerprints: NetBox intent `20bc05d1f52e…`,
Terraform managed state `f84b971fc706…`, AWS observed `8b60b94c2c4c…`.

## 4. Classifications (exactly six)

| Class | Definition | Recommended action (never executed automatically) |
|---|---|---|
| MATCH | NetBox child, Terraform structure and AWS structure agree (CIDR, region, tier, scope, pool relationship, metadata) and no unexpected allocation exists | none |
| MISSING_IN_AWS | NetBox (lifecycle provisioned) or Terraform expects an AWS object that is absent | confirm NetBox lifecycle and Terraform declaration, re-plan; apply only a reviewed saved plan |
| MISSING_IN_NETBOX | project-governed AWS address space or structure has no authoritative NetBox reservation | stop cloud allocation from that space; decide through change control; NetBox is never back-filled from AWS automatically |
| OVERLAP | project AWS space overlaps NetBox space not delegated to it, another governed allocation, or an AWS resource that wraps governed space | treat as an address conflict; no routing or connectivity until resolved through NetBox-governed change control |
| METADATA_DRIFT | identity and CIDR topology are right but governed metadata differs (region, tier, scope, tags, allocation netmask rules, pool relationship, lifecycle, environment, ownership, change lineage, Terraform management record) | review Terraform declaration and approved NetBox intent before any write |
| UNAUTHORIZED_ALLOCATION | a consumer (VPC / allocation) took governed address space without NetBox + Terraform approval, e.g. an unexpected `10.100.0.0/24` inside the project regional pool | identify the owner; approve (NetBox reservation + Terraform declaration) or remove through change control; no automatic deletion |

**MISSING_IN_NETBOX vs UNAUTHORIZED_ALLOCATION.** The first is about governed *structure* that NetBox never reserved (for
example an extra pool CIDR); the second is about a *consumer* inside governed space. AWS VPCs outside project scope are
never classified (see §6).

**Precedence** (overall result when several classes are present; every difference is still listed):
`OVERLAP > UNAUTHORIZED_ALLOCATION > MISSING_IN_NETBOX > MISSING_IN_AWS > METADATA_DRIFT > MATCH`. Address conflicts
come first because they block connectivity; unapproved consumption next; an authority gap in NetBox ranks above a
missing cloud object because it means cloud space exists without governance; metadata differences last.

**Process.** DETECT → REVIEW → AUTHORISE → REMEDIATE SEPARATELY. The reconciler only performs the first step.

## 5. AWS-native status mapping

AWS IPAM reports `ManagementState`, `ComplianceStatus` and `OverlapStatus` per resource CIDR. They are context, mapped
to the project vocabulary only when the resource intersects governed space:

| AWS-native | Project meaning |
|---|---|
| Overlapping | OVERLAP |
| Noncompliant | METADATA_DRIFT (governed structure) or UNAUTHORIZED_ALLOCATION (unapproved consumer) |
| Unmanaged | UNAUTHORIZED_ALLOCATION only if it intersects governed scope; otherwise context only |
| Compliant | supporting evidence only, never sufficient for MATCH (fixture R06: AWS reports *compliant* for an allocation NetBox never approved) |

## 6. Out-of-scope observations (live)

| AWS VPC | Classified | Observation |
|---|---|---|
| `10.10.0.0/16` (pre-existing, separate dissertation lab, not project-tagged) | no | Overlaps the NetBox OOB management container `10.10.0.0/16` and its `/24` children. It must not be connected to the private DC (VPN / Direct Connect) without re-addressing. Left unchanged. |
| `172.31.0.0/16` (default VPC) | no | No overlap with NetBox space. |

Neither is MISSING_IN_NETBOX: they are not project-governed and NetBox is not expected to model unrelated cloud
estates (boundary tests B01, B02).

## 7. Offline fixtures and boundary tests

The base fixture is the live snapshot captured with result MATCH (sanitised, fingerprints only, SHA-256 recorded in its
provenance). Every negative case is an offline mutation of that fixture: no AWS or NetBox object was changed to
manufacture drift.

| Id | Expected | Result | Case |
|---|---|---|---|
| R01 | MATCH | PASS | live baseline unchanged |
| R02 | MISSING_IN_AWS | PASS | regional pool absent in AWS |
| R03 | MISSING_IN_NETBOX | PASS | governed child absent in NetBox |
| R04 | OVERLAP | PASS | unmanaged VPC `10.100.0.0/16` wraps the governed child |
| R05 | METADATA_DRIFT | PASS | regional pool tags and netmask policy changed |
| R06 | UNAUTHORIZED_ALLOCATION | PASS | unknown /24 VPC allocated from the governed pool (AWS reports it compliant) |
| B01 / B02 | MATCH | PASS | unrelated `10.10.0.0/16` and default `172.31.0.0/16` VPCs are not MISSING_IN_NETBOX |
| B03 | MATCH | PASS | allowlisted `null` ↔ `{}` is not METADATA_DRIFT |
| B04 | METADATA_DRIFT | PASS | same CIDR, wrong region |
| B13 | METADATA_DRIFT | PASS | same CIDR, wrong IPAM tier |
| B05 | UNAUTHORIZED_ALLOCATION | PASS | unexpected /24 inside governed space, not allocated through IPAM |
| B06 / B07 | OVERLAP | PASS | NetBox compute prefix inside the child; extra pool CIDR on NetBox OOB space |
| B08 / B09 | MATCH | PASS | reservation-only lifecycle; AWS-native overlap between two out-of-scope VPCs |
| B10 / B11 / B12 | METADATA_DRIFT | PASS | regional pool missing from Terraform state; allowlisted attribute with a real value; lifecycle pending while AWS is provisioned |
| B14 | UNAUTHORIZED_ALLOCATION | PASS | precedence: unauthorised /24 and wrong region together |

Scenarios 6/6, boundary 14/14; `test_stage18i.py` 30 tests PASS.

## 8. Normalisation rules (strict)

* **Terraform plan drift (18I-0B).** `null` ↔ `{}` is benign only for `tags` and `allocation_resource_tags` (the
  attributes observed in 18H-B), only when both values are empty maps and Terraform plans no action. Any value that
  appears, disappears or changes (e.g. `{"Environment":"simulated-lab"}` → `{}`, `{}` → `{"Unexpected":"value"}`), any
  CIDR, region, tier, source-pool or tag-value change, and any other attribute (including `tags_all`) is material. The
  initial 18H-B STOP was correct fail-closed behaviour (`03-architecture/stage18h-aws-vpc-ipam.md` §14).
* **Pool locale sentinel.** The EC2 IPAM API reports a pool without a locale as the literal string `"None"`, and the
  Terraform provider stores that API value in the state. The first 18I live capture therefore stopped on
  METADATA_DRIFT (`top_level_pool.locale`: Terraform `"None"` vs AWS `null`), because only the AWS collector normalised
  the sentinel. The fix is one shared normaliser (`norm_locale`) used by both collectors for that sentinel only; a real
  locale such as `eu-west-2` remains drift (`test_real_top_pool_locale_in_terraform_is_still_drift`). The fixture was
  captured only after the re-run returned MATCH.

## 9. Terraform state protection (18I-0A)

A private byte-copy backup of the local state is kept outside the repository and outside the synced folder, with
owner-only access; its location is never published (`backup_location = REDACTED_OUTSIDE_REPOSITORY`). The reconciler
verifies `state_sha256 == backup_sha256` and `terraform_state_git_tracked = false`; the state body is never printed or
stored. *Production recommendation:* a secured remote backend with state locking, encryption, versioning and controlled
access. It is deliberately not added for this bounded academic stage.

## 10. Canary decision

**EXTRA_LIVE_VPC_CANARY_RECOMMENDED: NO.** Every classification path, including UNAUTHORIZED_ALLOCATION and OVERLAP for
VPC consumers, is exercised deterministically on fixtures derived from the live MATCH snapshot. A live VPC would add
cost and a second state-changing apply without testing any rule that the fixtures do not already test. Nothing found
in 18I changes that conclusion.

## 11. Scope and limitations

* Implemented: on-demand, deterministic, read-only three-way reconciliation and drift detection with fail-closed
  normalisation and a final validation.
* Not implemented: continuous, scheduled or event-driven reconciliation; automatic update of `aws_sync_state` to
  drift / error; automatic remediation; CI.
* Single account, single region (eu-west-1), single pool hierarchy, IPv4 only, 0 live VPC consumers; allocation
  governance is proven on fixtures, not on live consumers.
* Earlier material superseded: the 03 Dec draft `45-hybrid-ipam-reconcile.py` (two-way, AWS-first, VPC-centric,
  whole-`/16` delegation, raw resource identifiers in output, no Terraform layer, no write guard) is not used; it was
  never committed and was moved to a private archive outside the repository in Stage 18J-A. The
  earlier Azure AVNM feature comparison is withdrawn from this document: it relied on vendor and secondary sources that
  were not re-verified, and Azure is outside the implemented scope (future work only).
