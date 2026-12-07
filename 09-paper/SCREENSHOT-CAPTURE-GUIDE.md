# Screenshot and figure capture guide

*Stage 18J-A working document (not submission text). It defines 12 figures for the final paper: what to open, what must
be visible, what MUST NOT be visible, how to crop, the file name, the caption and the target chapter. Chapters follow
`09-paper/00-ALIGNMENT-PLAN.md` §4. Status of every figure is tracked in `09-paper/FIGURE-MANIFEST.md`; nothing enters
Word before it is marked APPROVED FOR WORD = YES there.*

Prefer an exported diagram or table over a screenshot when the screenshot adds no evidential value. Six figures are
project-generated (1, 6, 8, 9, 10, 12; 11 is a diagram with an optional screenshot); their source data is in the
appendix of this guide. Five are screenshots (2, 3, 4, 5, 7). The three T01–T10 result charts already in
`08-evidence/charts/` are listed separately in the manifest (R1–R3).

Save all files under `09-paper/figures/` (create the folder when the first figure is captured). Do not commit a
screenshot until it has passed the review in §2 and the manifest row is approved.

## 1. Capture set-up (once)

- Browser: a separate clean window or profile with **no other tabs, no bookmarks bar** (Ctrl+Shift+B toggles it in
  Edge/Chrome), no extensions visible, notifications off (Windows Focus / Do not disturb).
- Zoom 100 %, window about 1600 × 1000 px, light theme where the application offers one (NetBox: user menu → Preferences
  → Color mode Light, or the theme toggle in the top bar). Use the same theme for all NetBox figures.
- Capture tool: Windows Snipping Tool (Win+Shift+S) → **Rectangle** → select only the application panel that holds the
  evidence. Never capture the full screen, the taskbar, the browser tab strip or the address bar.
- NetBox base URL: `http://localhost:8000` (local lab). Sign in normally; the account name must not be visible in the crop.
- Redaction: crop first. If something that must not be visible sits inside the needed area, cover it with a **solid
  opaque rectangle** in an image editor (no blur, no pixelation), then re-check at 200 % zoom.

## 2. Safety rules (apply to every screenshot before Word)

MUST NOT be visible (crop or remove):

- AWS account number, account alias, ARN, any resource ID (IPAM, scope, pool, VPC, subnet, ENI, route table, security group)
- e-mail address, AWS user / role / session name, browser profile picture or name
- bookmarks, browser tabs (they reveal private systems and tools), notifications, desktop clock
- Windows user name, local paths, synchronised-folder paths, terminal prompts that contain a user name
- tokens, credentials, secrets, internal company URLs, private host names
- unrelated AWS resources (for example pre-existing VPCs that are not part of the project) and other accounts' data
- the NetBox user menu (account name) and any API token page

Keep:

- project-safe CIDRs (10.100.0.0/16, 10.100.0.0/20 and the documented lab ranges), region eu-west-1, tier Advanced
- generic tags, generic device names (`dub-b01-*`, `sim-*`), NetBox roles and statuses
- test results and classification results, generic architecture

Review gate (record the result in the manifest row): privacy check, AWS identifier check, confidentiality check, then
APPROVED FOR WORD. A screenshot is not safe until it has been inspected; nothing is assumed safe in advance.

## 3. Word figure quality

- Use Insert → Pictures (not copy/paste) so the PNG is embedded at full resolution.
- Keep screenshots as PNG; crop before inserting; never stretch the aspect ratio (resize from a corner only).
- Use one consistent width, for example the full text width for wide figures and 75 % for narrow ones.
- Captions: References → Insert Caption → label "Figure" → numbering 1, 2, 3 … (Figure 1., Figure 2., …). Put the caption
  below the figure.
- Cross-reference every figure from the body text: References → Cross-reference → Figure → "Only label and number".
- File → Options → Advanced → Image Size and Quality: tick **Do not compress images in file** and set the default
  resolution to High fidelity, where available.
- Add alt text (right-click → View Alt Text) that states what the figure shows.
- Every figure needs: figure number, caption, source / origin, section placement, privacy status (manifest).

## 4. Figures

### Figure 1 — Final architecture overview (project-generated)

- **Source:** project architecture only (no screenshot, no third-party or employer diagram). Draw it in draw.io /
  diagrams.net or render the Mermaid source in Appendix A.1, then export PNG at 300 dpi on a white background.
- **Must show:** Private data centre → NetBox source of truth → Python API automation → Terraform → AWS VPC IPAM, plus the
  private-DC domains modelled in NetBox: DCIM, routed fabric (BRK-B01), OOB, power, optical DCI.
- **Must not show:** any vendor or employer logo set, real host names, account data.
- **Filename:** `fig01-final-architecture.png`
- **Caption:** Figure 1. Final architecture of the private-data-centre IPAM/DCIM source-of-truth prototype and bounded
  hybrid-cloud extension.
- **Paper section:** Ch4 Artifact design (architecture overview); referenced from Ch1 artifact statement.

### Figure 2 — NetBox hierarchical IPAM

- **Open:** NetBox → IPAM → Prefixes, filtered to the hybrid block:
  `http://localhost:8000/ipam/prefixes/?within_include=10.100.0.0/16`
  (or type `10.100.0.0` in Quick search).
- **Visible:** the two rows `10.100.0.0/16` and `10.100.0.0/20`, with the depth indicator (child indented), Status
  (Reserved), Role (Hybrid Cloud), utilisation and description.
- **Must not be visible:** browser chrome, NetBox user menu, sidebar entries beyond the IPAM section, unrelated prefixes.
- **Crop:** the results table only (header row + the two rows + "Showing 1-2 of 2").
- **Filename:** `fig02-netbox-hybrid-prefix-hierarchy.png`
- **Caption:** Figure 2. NetBox authoritative hybrid address hierarchy showing the reserved parent and AWS-governed child
  prefix.
- **Paper section:** Ch4 Artifact design (addressing hierarchy / hybrid extension).

### Figure 3 — NetBox governed AWS child

- **Open:** click `10.100.0.0/20` in Figure 2's list (prefix detail page).
- **Visible:** Prefix panel (Status Reserved, Role Hybrid Cloud, VRF Global, scope) and the Custom Fields panel:
  Environment = Simulated lab, AWS Sync State = Synced, Terraform Managed = True, Change Ticket =
  `CHG-18H-B-AWS-IPAM-PROVISIONED`; owner Network Engineering.
- **Must not be visible:** the address bar (it shows the object ID), user menu, API token, journal author names.
- **Crop:** the two panels side by side or stacked; nothing else.
- **Filename:** `fig03-netbox-hybrid-child-governance.png`
- **Caption:** Figure 3. Governance metadata for the NetBox-authoritative AWS hybrid child reservation.
- **Paper section:** Ch4 / Ch5 hybrid extension (governance before provisioning).

### Figure 4 — Private DC DCIM / fabric

- **Open:** NetBox → Devices, filtered to the BRK-B01 fabric:
  `http://localhost:8000/dcim/devices/?cf_brick_id=BRK-B01&role=spine-switch&role=tor-switch`
  (or Filters tab → Role: Spine Switch, ToR Switch; Brick ID: BRK-B01). Expected: 16 rows (2 spines, 14 ToRs).
- **Visible:** Name, Status, Role, Rack (`DUB-B01-R01` … `DUB-B01-R10`), Location (Data Hall B), Type.
- **Alternative (one rack, more physical):** Racks → `DUB-B01-R03` → front elevation (ToR pair, PDUs); use only if
  clearer than the list.
- **Must not be visible:** user menu, sidebar, IP address column if it is not needed.
- **Crop:** table only. If 16 rows are too tall, use Configure Table to hide unneeded columns rather than shrinking text.
- **Filename:** `fig04-private-dc-fabric-dcim.png`
- **Caption:** Figure 4. Private-data-centre DCIM representation of the brick-based Clos fabric abstraction.
- **Paper section:** Ch4 Artifact design (physical model / brick fabric).

### Figure 5 — Physical path trace

- **Open:** Devices → `sim-dci-rtr-a` → Interfaces → `qsfp28-0/0/0` → **Trace** button.
- **Visible:** the native trace: `sim-dci-rtr-a` qsfp28-0/0/0 → LC patch lead → `SIM-PP-A` (front LC-01 → rear MPO-1)
  → MPO backbone → `SIM-PP-B` (rear MPO-1 → front LC-01) → LC patch lead → `sim-otn-a` client-1.
- **Prefer:** the page's SVG download where offered (convert to PNG at 300 dpi); otherwise a screenshot of the trace
  drawing only.
- **Must not be visible:** user menu, address bar. Everything in this path is SIMULATED; say so in the caption text of the
  paper.
- **Filename:** `fig05-netbox-physical-path-trace.png`
- **Caption:** Figure 5. Source-of-truth physical path correlation across interfaces, patching and transport components.
- **Paper section:** Ch4 Artifact design (physical media / DCI).

### Figure 6 — Terraform validation and idempotency (project-generated preferred)

- **Preferred:** a clean table built from the evidence (Appendix A.4): `terraform validate` success in both modules,
  `terraform test` 19/19 and 5/5 passed, post-reconciliation plan 0 add / 0 change / 0 destroy.
- **Terminal alternative (credential-free commands only):** in a new PowerShell window run `function prompt { "PS> " }`
  and `Clear-Host`, then from the repository root `cd .\terraform\modules\hybrid-ipam-intent`, `terraform validate`,
  `terraform test`. Capture the terminal text area only.
- **Never capture** the console output of `terraform plan` or `apply` against AWS: its refresh lines print AWS resource IDs.
  Use the plan summary from the evidence instead.
- **Must not be visible:** user name or path in prompt or title bar, prompt history, AWS details, any other application.
- **Filename:** `fig06-terraform-validation-idempotency.png`
- **Caption:** Figure 6. Terraform validation and idempotency evidence for the AWS VPC IPAM extension.
- **Paper section:** Ch5 Implementation (Infrastructure as Code) / Ch6 Results.

### Figure 7 — AWS VPC IPAM (sanitised screenshot)

- **Open:** AWS Management Console → region **Europe (Ireland) eu-west-1** → VPC IP Address Manager
  (`https://console.aws.amazon.com/ipam/home?region=eu-west-1`) → **Pools**; optionally **IPAMs** for the tier.
- **Visible (only the project resources):** tier Advanced, region / locale eu-west-1, private scope, provisioned CIDR
  `10.100.0.0/20` for the top-level and the regional pool, generic project tags.
- **Before capturing:** use the table preferences (gear icon) to hide ID columns where the console offers it; select only
  the project pools; do not open the Resources view that lists the pre-existing VPCs.
- **Must not be visible:** account ID, account alias, ARN, IPAM ID, pool ID, scope ID, VPC IDs, the top navigation bar
  (account menu, user / role / session name), e-mail, billing data, unrelated VPCs or resources, other accounts.
- **Crop aggressively:** the pool table (or the pool detail "Details" panel) only. If an ID cannot be hidden or covered
  without losing the evidence, do not use this screenshot; use Figure 8's diagram and the Figure 9 table instead.
- **Filename:** `fig07-aws-vpc-ipam-sanitized.png`
- **Caption:** Figure 7. Sanitised AWS VPC IPAM implementation of the NetBox-governed hybrid address space in eu-west-1.
- **Paper section:** Ch5 Implementation (hybrid extension).

### Figure 8 — Hybrid pool hierarchy (diagram unless a clean console view exists)

- **Console option:** only if the console shows the top-level → regional relationship **without any ID** (for example the
  regional pool details naming its source pool by name). Same rules as Figure 7.
- **Default:** project-generated diagram from Appendix A.2: NetBox `10.100.0.0/16` (reserved parent, never delegated) →
  NetBox child `10.100.0.0/20` (reserved, governed) → AWS private scope → top-level pool `10.100.0.0/20` → regional pool
  `10.100.0.0/20` (locale eu-west-1, allocation /24 default, /28 maximum) → 0 VPCs.
- **Filename:** `fig08-hybrid-pool-hierarchy.png`
- **Caption:** Figure 8. Governed hierarchy from the NetBox reservation to the regional AWS VPC IPAM pool.
- **Paper section:** Ch4 Artifact design (hybrid extension design).

### Figure 9 — Three-way reconciliation (project-generated)

- **Source:** `08-evidence/logs/stage18i/18i-live-reconciliation-20261207T073451Z.txt` and
  `03-architecture/hybrid-ipam-comparison.md` §3. Build the table in Appendix A.3 (10 attribute rows, all MATCH) with the
  footer "classification = MATCH · AWS writes = 0 · NetBox writes = 0 · NetBox change log 6469 → 6469".
- **Exclude:** the out-of-scope observation rows (pre-existing VPC CIDRs) and fingerprints.
- **Filename:** `fig09-hybrid-reconciliation-match.png` (or insert as a Word table with a Figure caption)
- **Caption:** Figure 9. Read-only three-way reconciliation confirming agreement between NetBox intent, Terraform state
  and AWS VPC IPAM.
- **Paper section:** Ch6 Results (hybrid extension).

### Figure 10 — Reconciliation classification tests (project-generated)

- **Source:** `07-testing/raw/stage18i/18i-fixture-reconciliation-20261207T073618Z.json` (Appendix A.5).
- **Show:** the six classes MATCH, MISSING_IN_AWS, MISSING_IN_NETBOX, OVERLAP, METADATA_DRIFT, UNAUTHORIZED_ALLOCATION
  with scenario, expected, actual and PASS; footer "6/6 PASS; 14/14 boundary tests PASS; auto-remediation false".
- **Filename:** `fig10-reconciliation-classification-tests.png` (or a Word table with a Figure caption)
- **Caption:** Figure 10. Validation of the six hybrid reconciliation and drift-classification outcomes using
  deterministic offline fixtures.
- **Paper section:** Ch6 Results (hybrid extension).

### Figure 11 — Controlled failure and recovery (diagram; optional supporting screenshot)

- **Source:** Stage 18E DIMM scenario (`03-architecture/stage18e-failure-remediation.md` §1–§2; ticket TT-18E-0001 on the
  SIMULATED asset `dub-b01-r03-sim-cmp-01`). Render the state diagram in Appendix A.6: incident (event ingested) →
  diagnosis (TT open, triaged) → remediation (authorised replacement; unauthorised attempt blocked) → validation (health
  checks, readiness gate) → READY → RETURN_TO_SERVICE → CLOSED.
- **Optional screenshot:** Devices → `dub-b01-r03-sim-cmp-01` → Journal tab, showing the `[TT-18E-0001] step NN` entries;
  crop the entry list only, hide author names.
- **Must not use:** employer workflow names or terminology; use the generic labels above.
- **Filename:** `fig11-controlled-failure-recovery.png`
- **Caption:** Figure 11. Controlled failure, remediation and return-to-service workflow represented through the source of
  truth.
- **Paper section:** Ch5 Implementation (operational workflows) / Ch7 Discussion.

### Figure 12 — Final maturity / evidence summary (project-generated)

- **Source:** `07-testing/processed/professional-ipam-audit.json` → `maturity_scorecard` (Appendix A.7). Horizontal bar
  chart on a fixed 0–5 axis, one bar per domain, values labelled; no colour other than one neutral bar colour.
- **Show only:** IPAM, DCIM, Routing Source of Truth, Operations, Automation, Governance, Cloud Integration. Scores exactly
  as in the audit; do not round, re-scale or recolour to suggest a different level.
- **Filename:** `fig12-final-maturity-summary.png`
- **Caption:** Figure 12. Final evidence-based capability assessment of the implemented artifact.
- **Paper section:** Ch7 Discussion (capability assessment) or Ch6 Results.

## Appendix A — source data for project-generated figures

### A.1 Figure 1 (Mermaid)

```mermaid
flowchart TB
  subgraph DC["Simulated private data centre"]
    DCIM["DCIM: site, halls, 200 racks"] --- FAB["BRK-B01 routed fabric: 2 spines, 14 ToRs, /31 links, private ASNs"]
    OOB["OOB / console"] --- PWR["Power A/B, cooling"] --- DCI["Optical DCI (simulated)"]
  end
  DC --> NB["NetBox 4.7.1 - source of truth (IPAM + DCIM)"]
  NB --> PY["Python REST automation: precheck, apply, read-back, idempotency"]
  PY --> EXP["Validated hybrid intent (JSON contract)"]
  EXP --> TFM["Terraform 1.17.2"]
  TFM --> AWS["AWS VPC IPAM - Advanced tier, eu-west-1"]
  AWS -. "read-only reconciliation" .-> PY
```

### A.2 Figure 8 (Mermaid)

```mermaid
flowchart TB
  P["NetBox 10.100.0.0/16 - Hybrid Cloud, reserved (never delegated)"] --> C["NetBox 10.100.0.0/20 - reserved, AWS sync state: synced"]
  C --> S["AWS VPC IPAM private scope"]
  S --> T["Top-level pool 10.100.0.0/20"]
  T --> R["Regional pool 10.100.0.0/20 - locale eu-west-1 - allocation /24 (max /28)"]
  R --> V["Project VPCs: 0"]
```

### A.3 Figure 9 (from the 18I live reconciliation)

| Attribute | NetBox intent | Terraform state | AWS live | Result |
|---|---|---|---|---|
| parent space | 10.100.0.0/16 | 10.100.0.0/16 | never delegated | MATCH |
| AWS child | 10.100.0.0/20 | 10.100.0.0/20 | 10.100.0.0/20 | MATCH |
| region | eu-west-1 | eu-west-1 | eu-west-1 | MATCH |
| tier | policy: advanced | advanced | advanced | MATCH |
| scope | private | private default scope | private | MATCH |
| top pool | 10.100.0.0/20 | 10.100.0.0/20 | 10.100.0.0/20 | MATCH |
| regional pool | 10.100.0.0/20 in eu-west-1 | 10.100.0.0/20 | 10.100.0.0/20 | MATCH |
| allocation policy | /24 per VPC | 24 | 24 | MATCH |
| lifecycle / sync state | synced, Terraform-managed | managed | provisioned | MATCH |
| unexpected allocation | none approved | none declared | none | MATCH |

### A.4 Figure 6 (from the 18I final validation)

| Check | Result |
|---|---|
| `terraform validate` - modules/hybrid-ipam-intent | Success! The configuration is valid. |
| `terraform test` - modules/hybrid-ipam-intent | 19 passed, 0 failed |
| `terraform validate` - aws-vpc-ipam | Success! The configuration is valid. |
| `terraform test` - aws-vpc-ipam (mocked provider) | 5 passed, 0 failed |
| post-reconciliation `terraform plan` (live, read-only refresh) | 0 add, 0 change, 0 destroy; material drift 0 |

The Stage 18J-A final validation repeats these checks; use its numbers if they differ.

### A.5 Figure 10 (from the 18I fixtures)

| Scenario | Fixture mutation | Expected | Actual | Result |
|---|---|---|---|---|
| R01 | live sanitised baseline, unchanged | MATCH | MATCH | PASS |
| R02 | expected regional pool removed from AWS | MISSING_IN_AWS | MISSING_IN_AWS | PASS |
| R03 | NetBox governed child removed (fixture only) | MISSING_IN_NETBOX | MISSING_IN_NETBOX | PASS |
| R04 | unmanaged AWS VPC 10.100.0.0/16 wraps the governed child | OVERLAP | OVERLAP | PASS |
| R05 | regional pool tags and netmask policy changed | METADATA_DRIFT | METADATA_DRIFT | PASS |
| R06 | unknown /24 VPC allocated from the governed regional pool | UNAUTHORIZED_ALLOCATION | UNAUTHORIZED_ALLOCATION | PASS |

### A.6 Figure 11 (Mermaid)

```mermaid
flowchart LR
  E["Incident: health event ingested (duplicates suppressed)"] --> D["Diagnosis: trouble ticket OPEN -> TRIAGED -> ASSIGNED"]
  D --> X["Remediation: replacement REQUESTED -> unauthorised attempt BLOCKED -> AUTHORIZED -> replaced"]
  X --> V["Validation: health checks HEALTHY, readiness gate PASS"]
  V --> Rd["READY -> RETURN_TO_SERVICE"]
  Rd --> Cl["Ticket RESOLVED -> CLOSED"]
```

### A.7 Figure 12 (audit 52 maturity, 0-5)

| Domain | Level |
|---|---|
| IPAM | 4 |
| DCIM | 3 |
| Routing Source of Truth | 3 |
| Operations | 3 |
| Automation | 3 |
| Governance | 3 |
| Cloud Integration | 2 |
