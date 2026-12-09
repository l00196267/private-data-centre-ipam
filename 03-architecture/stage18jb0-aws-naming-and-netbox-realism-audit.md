# Stage 18J-B0 - AWS naming polish and NetBox realism audit

**Date:** 08-09 Dec 2026 · **Type:** authorised metadata-only presentation correction · no architecture change · no new
infrastructure (see `03-architecture/FINAL-IMPLEMENTATION-FREEZE.md` §11).

Stage 18J-B0 prepares a clean state for the final figure capture. It gives the AWS resources owned by this project
professional, generic Name tags, and audits every visible NetBox domain for realism, NetBox 4.7 cooling semantics and
naming consistency. NetBox was only read (0 writes; change log 6469 before and after). No VPC, subnet, route table,
gateway, VPN, VM, cluster, wireless object, vendor device, MAC address, rack reservation or provider object was added.

## 1. AWS ownership boundary (read-only discovery)

Evidence: `07-testing/raw/stage18j/18jb0-discover-20261208T064753Z.json` (PASS 5/5). Out-of-scope and default objects
are recorded as counts, CIDRs and a SHA256 fingerprint only: no names, no identifiers.

| Class | Objects | CIDRs |
|---|---|---|
| PROJECT_OWNED (Terraform-managed Stage 18H-B objects) | 1 VPC IPAM, 2 IPAM pools, 2 IPAM scopes created by AWS with that IPAM (not renamed) | 10.100.0.0/20 (pools) |
| OUT_OF_SCOPE_EXISTING (pre-existing, unrelated to this project) | 1 VPC, 2 subnets, 3 route tables, 1 internet gateway, 1 virtual private gateway, 1 customer gateway, 1 VPN connection | 10.10.0.0/16; 10.10.1.0/24, 10.10.2.0/24 |
| AWS_DEFAULT | default VPC, 3 default subnets, 1 route table, 1 internet gateway | 172.31.0.0/16; 172.31.0.0/20, 172.31.16.0/20, 172.31.32.0/20 |

Out-of-scope and default resources were not renamed or modified; their fingerprints are identical before and after the
change (`18jb0-verify-20261208T235335Z.json`).

## 2. Project naming standard (Terraform only)

| Terraform address | Name tag | Description |
|---|---|---|
| `aws_vpc_ipam.hybrid` | `pdc-ipam-euw1` | Private data-centre hybrid IPAM research environment governed by NetBox. |
| `aws_vpc_ipam_pool.top_level` | `pdc-ipam-top-private` | Top-level private hybrid address pool governed by NetBox intent. |
| `aws_vpc_ipam_pool.regional` | `pdc-ipam-euw1-private` | Regional private address pool for eu-west-1 governed by NetBox intent. |

Names carry no personal data, account or resource identifier. The generic governance tags stay in the provider
`default_tags` (Project = Private-Data-Centre-IPAM, Environment = simulated-lab, ManagedBy = Terraform, SourceOfTruth =
NetBox, Purpose = hybrid-ipam-research, Stage = 18H). The mocked-provider Terraform tests assert the three Names and that
resource tags hold only `Name` (`terraform/aws-vpc-ipam/tests/root_contract.tftest.hcl`, 5/5 PASS).

| Step | Result | Evidence |
|---|---|---|
| saved plan + 18J-B0 plan policy | PASS 14/14: 0 add, 3 in-place change, 0 destroy, 0 replace; only `description`, `tags`, `tags_all` change; both `aws_vpc_ipam_pool_cidr` no-op; governance tags unchanged; drift limited to the known empty-map provider normalisation | `18jb0-plan-check-20261208T064947Z.json` |
| apply of the exact reviewed plan (SHA256 `59bf15b4…3dbf0`) | `0 added, 3 changed, 0 destroyed`; 15/16 checks PASS (see §4) | `18jb0-apply-20261208T065207Z.json` |
| post-apply re-verification (read-only) | PASS 14/14: plan 0 / 0 / 0, live reconciliation MATCH, authorised Names and descriptions live, AWS project counts unchanged since 18I, only Name changed against the 18I fixture, out-of-scope and default unchanged, NetBox 0 writes | `18jb0-verify-20261208T235335Z.json` |

Script: `05-automation/81-stage18jb0-aws-naming-polish.py` (modes discover / plan-check / apply / verify). Every AWS call
outside the single Terraform apply passes the Stage 18I read-only guard (describe / get / list only).

## 3. Reconciliation naming policy

The Stage 18I engine already compared the generic governance tags without `Name`. Stage 18J-B0 adds a separate naming
check (`resource_name`, class METADATA_DRIFT) that applies only when the snapshot declares a naming policy
(`policy.expected_names`, set by the live collector). The Stage 18I fixture has no naming policy, so R01-R06 and B01-B14
are unaffected. Before the apply the live reconciliation showed METADATA_DRIFT with `resource_name` only; after it,
MATCH. New offline tests (`05-automation/test_stage18i.py`, 38/38 PASS):

| Test | Expected | Result |
|---|---|---|
| correct Name tags | MATCH | PASS |
| previous Names under the naming policy | METADATA_DRIFT (`resource_name` only) | PASS |
| wrong Name in Terraform and AWS | METADATA_DRIFT (`resource_name`, not `project_tags`) | PASS |
| missing generic Project tag | METADATA_DRIFT (`project_tags`, missing Project) | PASS |
| wrong Environment | METADATA_DRIFT (`project_tags`, changed Environment) | PASS |
| wrong SourceOfTruth | METADATA_DRIFT (`project_tags`, changed SourceOfTruth) | PASS |
| different AWS identity | consistent re-identification = MATCH; an inconsistent one = `terraform_identity_mismatch`, never `resource_name`; no identifier in the output | PASS |

## 4. State handling

Before the apply the live state was byte-copied to the private backup directory (outside the repository and outside
synchronised folders; owner-only ACL), and again after it; the private copy matches the live state. The apply evidence
records one failed housekeeping check: Terraform's own `terraform.tfstate.backup` was not byte-identical to the private
pre-apply copy, because Terraform re-serialises the prior state (same serial, same resources; only the order of
`check_results` differs). That evidence stays as recorded. An interrupted verification run afterwards moved that file,
unchanged (SHA256 `189c4517…076a03`), into the private backup directory before it was stopped; it was not deleted. The
read-only verification then confirmed the repository holds no saved plan and the Terraform folder holds only the
git-ignored live state. The applied plan binary is archived privately (freeze document §11).

## 5. NetBox realism audit (read-only)

Evidence: `07-testing/raw/stage18j/18jb0-netbox-realism-audit-20261209T000312Z.json` (PASS 8/8; 57 GET requests, 0
writes, guard self-test 22/22 blocked). Script: `05-automation/82-stage18jb0-netbox-realism-audit.py`.

| Group | Domain | Count | Purpose in the artifact | Naming quality | Decision |
|---|---|---|---|---|---|
| IPAM | Prefixes | 54 | private-DC address hierarchy, T01-T10 target prefix, hybrid reservation | good (DEV is a deliberate environment label) | IN_SCOPE |
| IPAM | IP ranges | 10 | reserved ranges inside governed prefixes | good | IN_SCOPE |
| IPAM | IP addresses | 221 | canonical T01-T10 set, OOB management, fabric addressing | good | IN_SCOPE |
| IPAM | VLANs | 10 | layer-2 segments (management, PROD / DEV / TEST, storage, backup, DMZ) | good (DEV deliberate) | IN_SCOPE |
| IPAM | VLAN groups | 1 | VLAN scoping | good | IN_SCOPE |
| IPAM | VRFs | 1 | fabric underlay routing (DUB-FABRIC-UNDERLAY) | good | IN_SCOPE |
| IPAM | ASNs | 16 | BGP ASNs of the brick-based Clos fabric | good | IN_SCOPE |
| IPAM | Aggregates / RIRs | 1 / 2 | RFC 1918 allocation authority | good | IN_SCOPE |
| IPAM | Prefix / VLAN roles | 10 | functional roles (management, compute, storage, fabric underlay / loopback, hybrid cloud, remote site ...) | good | IN_SCOPE |
| DCIM | Sites | 2 | Dublin Private Data Centre; SIM Remote Data Centre (DCI far end) | good | IN_SCOPE |
| DCIM | Locations | 2 | Data Hall A, Data Hall B | good (legacy site code in one description) | IN_SCOPE |
| DCIM | Rack groups | 20 | rack rows | recommendations R1, R2 | IN_SCOPE |
| DCIM | Racks | 200 | cabinets; BRK-B01 fabric racks DUB-B01-R01..R09 | consistent names (one shape); recommendation R1 | IN_SCOPE |
| DCIM | Rack types / roles | 1 / 5 | shared 42U cabinet model; rack roles | good | IN_SCOPE |
| DCIM | Rack reservations | 0 | planned installations | n/a | INTENTIONALLY_EMPTY |
| DCIM | Devices | 61 | fabric, OOB / console, PDUs, patch panels, simulated DCI and optical transport, brownfield hosts | good; conventions note R3 | IN_SCOPE |
| DCIM | Device roles / types / manufacturers | 14 / 13 / 3 | Cisco, Dell Technologies, Simulated Infrastructure | good | IN_SCOPE |
| DCIM | Platforms | 1 | Cisco NX-OS (network operating system) | good | IN_SCOPE |
| DCIM | Interfaces / front ports / rear ports / cables | 1009 / 40 / 6 / 140 | physical connectivity and Stage 18F media | good | IN_SCOPE |
| DCIM | Inventory items | 23 | 13 optical transceivers (18F), 5 memory modules and 5 storage media (18E) | good | IN_SCOPE |
| DCIM | Modules / module bays / module types | 0 / 0 / 0 | field-replaceable modules | n/a | INTENTIONALLY_EMPTY |
| DCIM | MAC addresses | 0 | explicit layer-2 identity | n/a | OPTIONAL_FUTURE_DETAIL |
| Power | Panels / feeds / ports / outlets | 2 / 18 / 62 / 216 | A/B power distribution (Stage 18C-3) | good | IN_SCOPE |
| Cooling | Sources / feeds | 2 / 18 | air-handling units and per-rack cooling paths (Stage 18C-5) | good | IN_SCOPE |
| Cooling | Intakes / outflows | 0 / 0 | liquid / hybrid coolant distribution | n/a | INTENTIONALLY_EMPTY |
| Wireless | WLANs / WLAN groups / wireless links | 0 / 0 / 0 | enterprise or technician wireless | n/a | INTENTIONALLY_NOT_MODELLED |
| Virtualisation | Clusters / cluster types / cluster groups / VMs / VDCs | 0 / 0 / 0 / 0 / 0 | virtual workloads | n/a | INTENTIONALLY_EMPTY |
| Circuits | Circuits / circuit types / terminations | 2 / 1 / 4 | simulated DCI dark-fibre circuits (Stage 18F) | good | IN_SCOPE |
| Circuits | Providers | 1 | SIM-CARRIER-A, labelled as a fictitious simulated carrier | good | IN_SCOPE |
| Circuits | Provider accounts / provider networks | 0 / 0 | carrier billing accounts and carrier networks | n/a | INTENTIONALLY_EMPTY |

### Domain decisions

- **Platforms:** Cisco NX-OS platform only = VALID. All 16 BRK-B01 fabric switches are simulated Cisco Nexus devices
  (2 × Nexus 9364C spine, 14 × Nexus 93180YC-FX3 ToR) on Cisco NX-OS. The other 45 devices are passive (18 PDUs, 2 patch
  panels), simulated-infrastructure models (DCI routers, optical transport, OOB, console) or brownfield hosts. No
  manufacturer or platform is added for vendor diversity.
- **Modules:** Modules = 0 is VALID. The fabric device types are fixed form factor (0 module bay templates, no sub-device
  role). Stage 18F optics are inventory items and are not duplicated as modules; no line card is invented.
- **Clusters / virtualisation:** INTENTIONALLY_EMPTY. The artifact has no VM-based component. Four devices with the
  Hypervisor role are physical DCIM hosts (brownfield inventory and the Stage 18E simulated compute node); the virtual
  layer is deliberately not modelled.
- **Wireless:** INTENTIONALLY_NOT_MODELLED; no wireless interface exists. Console / OOB access is wired. Future work
  could add a segregated technician operations WLAN (WPA Enterprise, dedicated access VLAN, site-scoped AP inventory).
- **Provider Network / Provider Account:** intentionally empty. The two simulated DCI circuits (SIM-DCI-PRIMARY /
  SECONDARY, dark fibre, active) have a provider and A and Z terminations on the two sites; no carrier network or billing
  account is modelled. No provider object represents an AWS account.
- **Rack reservations:** 0 is valid. BRK-B01 rack utilisation is 4.8-9.5 %; no planned installation is modelled.
- **MAC addresses:** 0 (and 0 interfaces with a primary MAC) = OPTIONAL_FUTURE_DETAIL. No experiment, workflow or
  reconciliation uses MAC identity; only the coverage audits 16 and 52 count the endpoint.

## 6. Cooling (NetBox 4.7 semantics)

| Item | Value |
|---|---|
| Cooling sources | 2 (DUB-DHB-CRAH-A, DUB-DHB-CRAH-B; type CRAH; active; no fluid type; no capacity recorded) |
| Cooling feeds | 18 (9 per source; 9 BRK-B01 racks × 2 paths A / B) |
| Cooling intakes / outflows | 0 / 0 |
| Rack cooling capability | not set on the 200 racks: NetBox copies it from the shared rack type, which is not modified (Stage 18C-5 K4, owner decision Option A) |
| Rack cooling capacity | not recorded (no measured value exists for the lab) |
| Device cooling method | air 22 (16 fabric, 2 OOB, 2 console, 1 simulated compute, 1 simulated storage); not set 39 (18 PDUs and 2 patch panels are passive; 19 active devices outside the BRK-B01 cooling scope, recommendation R5) |
| Device type cooling method | not set on the 13 types (device-level values are used; fabric types declare front-to-rear airflow) |
| Air / liquid / hybrid devices | 22 / 0 / 0 |

Assessment: the modelled cooling is air-only. Source → feed is complete for the in-scope racks; there is no CDU,
manifold, rear-door heat exchanger, liquid-cooled or hybrid device, so cooling intakes and outflows are correctly absent
and were not used to imitate air intake or exhaust.

```text
COOLING_MODEL_INCONSISTENT = false
```

## 7. Naming audit - recommendations only (nothing renamed)

The scan looked for blank names where a name is expected, case and site-prefix consistency, rack and fabric names,
identical catalogue descriptions, and temporary, debug or development-only wording. Deliberate SIMULATED / LAB / TEST /
DEV environment labels are not findings. No temporary or debug wording and no operationally blank name was found.
Result: PASS with non-destructive recommendations for a possible later, separately authorised description correction:

| # | Finding | Recommendation |
|---|---|---|
| R1 | the legacy site code "DUB-SOUTH" appears in descriptions (198 racks, 17 rack groups, 1 location, 1 rack type) while the site is named "Dublin Private Data Centre" | align the descriptions with the site name |
| R2 | rack rows A03-A10 and B03-B10 share two identical descriptions | give each row a row-specific description |
| R3 | three device naming conventions coexist: BRK-B01 `dub-b01-…` names; brownfield role-number names (`dc-core-01/02`, `hypervisor-01..03`, `storage-01/02`); Stage 18F `sim-` / `sim-remote-` names and upper-case patch panels `SIM-PP-A/B` | document the conventions in the paper; do not rename (canonical experiment objects and hash-referenced Stage 18F evidence) |
| R4 | `dc-core-01/02` are Cisco Nexus 93180YC-FX3 without a platform | optional: assign Cisco NX-OS for completeness (no workflow requires it) |
| R5 | 19 active devices outside the BRK-B01 racks have no cooling method | optional: record `air` for them |
| - | "AWS-inspired" appears in 197 rack descriptions, 1 rack-group comment and 1 device-type description | deliberate project framing (see `09-paper/00-ALIGNMENT-PLAN.md`); no change; keep description columns out of the final screenshots |

## 8. Intentionally empty NetBox domains

Rack reservations, modules, module bays, module types, MAC addresses (optional future detail), cooling intakes, cooling
outflows, wireless LANs, wireless LAN groups, wireless links (not modelled), clusters, cluster types, cluster groups,
virtual machines, virtual device contexts, provider accounts and provider networks. None of them is needed by the research
question, and none was populated to fill a menu.

## 9. Not part of this checkpoint

The Stage 18J-B figure-preparation work (generated figures, figure manifest and screenshot guide changes) is not part of
Stage 18J-B0 and stays uncommitted for Stage 18J-B. The live AWS resources stay active until the final screenshots are
captured and privacy-approved (`AWS_LIFECYCLE_DECISION = KEEP_TEMPORARILY_FOR_FINAL_EVIDENCE_CAPTURE`).
