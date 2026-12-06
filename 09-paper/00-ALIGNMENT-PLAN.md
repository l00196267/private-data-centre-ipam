# Report Alignment Plan — responding to supervisor feedback

*Prepared 03 Dec 2026. Working document for restructuring the report; not submission text.*

The feedback identified four problems: chapters not following the guidelines, an unclear
artifact, research questions that do not align, and chapter content that does not match
what is expected. This plan fixes each with an explicit, traceable structure. Everything
here must be checked against the official ATU placement report template/guidelines
(**drop a copy into `09-paper/` so chapter names and word counts can be matched exactly**).

---

## 1. One-sentence artifact statement (use verbatim in Abstract, Ch1 and Ch4)

> **The artifact is a reproducible private data centre IPAM and network deployment prototype
> built on NetBox, Docker and Python REST API automation. It provides a centralised source of
> truth for IP addressing, infrastructure metadata, validation and repeatable deployment
> workflows, and it is evaluated against a spreadsheet (CSV) baseline in ten controlled
> experiments (T01–T10).**

What the artifact physically consists of (list it in a table in Ch4, with repo paths):

| Component | Evidence in repo |
|---|---|
| NetBox 4.7 on Docker (5 healthy services) | `04-lab/`, `08-evidence/logs/docker-startup-*.txt` |
| Hierarchical addressing plan (10.0.0.0/8) | `03-architecture/addressing-plan.md` |
| Physical DC model: 1 site, 2 halls, 20 rack groups, 200 racks | scripts 03–07, audit logs |
| Brownfield-protected devices and management IPs | script 15, `brick-b01-operational-metadata-*` |
| BRK-B01 routed fabric: 28 /31 links, 16 loopbacks, unique private ASNs | scripts 17–25 |
| Source-of-truth config rendering (16 NX-OS configs, 0 failures) | scripts 26–30, `08-evidence/rendered-configs/` |
| Python/REST automation with precheck → apply → idempotency pattern | `05-automation/` 00–45 |
| Controlled evaluation harness T01–T10 | scripts 31–44, `07-testing/` |
| Extension: Terraform + AWS VPC IPAM delegation, hybrid reconciliation | `terraform/aws-vpc-ipam/`, script 45 |

## 2. Research question (proposed neutral revision)

Current wording ("To what extent can centralised IPAM **improve** ...") presupposes the
answer, and the data already shows the CSV is faster on raw latency.

**Proposed RQ:**
> How does a centralised IPAM source of truth with API-driven automation compare with
> spreadsheet-based IP management in terms of allocation accuracy, conflict prevention,
> operational efficiency, traceability and reproducibility in a simulated private data centre?

**Sub-questions, each answered by named tests (this is what makes the RQ "align"):**

| SQ | Sub-question | Tests | Metric |
|---|---|---|---|
| SQ1 | Do both methods allocate addresses correctly and keep equivalent state? | T01, T02, T03, T08, T09 | correct answers, state hash equality |
| SQ2 | Which method prevents invalid or conflicting allocations, and when (at write time vs after the fact)? | T04, T05 | prevented at write / detected post-hoc |
| SQ3 | What is the per-operation latency cost of centralisation? | T01–T09 | median ms, ratio, 95% CI, Mann-Whitney |
| SQ4 | Which method provides ownership, utilisation and context visibility? | T06, T07 | correctness, context fields returned |
| SQ5 | Can the managed state be rebuilt deterministically from the source of truth? | T10 | hash match, idempotent re-apply, hierarchy rebuilt |

Update `01-planning/research-question.md` only when the report is restructured, and note the
change and its reason in the methodology chapter (a transparent revision, not a silent edit).

## 3. Objectives → evidence traceability (put this table in Ch1 or an appendix)

| Objective (01-planning/aim-objectives.md) | Delivered by | Chapter |
|---|---|---|
| O1 Hierarchical IPv4 plan | addressing plan, NetBox prefixes | Ch4 |
| O2 Deploy NetBox as source of truth | Docker lab, health evidence | Ch5 |
| O3 Model DC networks | physical model, mgmt/compute/storage/backup/DMZ prefixes, BRK-B01 | Ch4–5 |
| O4 Python/REST automation | scripts 00–45, idempotency logs | Ch5 |
| O5 Manual baseline | `06-baseline/manual-ipam.csv`, identical datasets (SHA256) | Ch3 |
| O6 Controlled experiments | T01–T10 | Ch3, Ch6 |
| O7 Measure efficiency, accuracy, conflicts, visibility, reproducibility | Tables A/B, figures | Ch6 |
| O8 Publish reproducible code | GitHub repo, README, runbooks | Ch5, appendix |

**Scope change to record:** `01-planning/scope.md` lists AWS/Azure IPAM as *related work only*
and multi-region as out of scope. The Terraform + AWS VPC IPAM delegation is now a **bounded
extension** (single region, empty VPCs). State this explicitly in Ch1 scope and Ch4, and
keep it outside the T01–T10 evidence so the experiment design is unchanged. Azure stays
comparison-only (`03-architecture/hybrid-ipam-comparison.md`).

## 4. Chapter map: what each chapter must contain

*(Rename to the exact ATU headings once the template is in `09-paper/`.)*

1. **Introduction**: problem (spreadsheet IPAM drift, conflicts, no validation, no
   reproducibility in DC operations); motivation (DCO to GND professional context, described
   as relevance only); RQ and sub-questions; aim and objectives; **artifact statement**;
   contribution; scope and limitations; chapter outline.
2. **Literature / background**: IPAM and DDI; spreadsheet limitations; source of truth and
   network automation; NetBox data model; REST APIs and idempotency; DC fabrics (Clos/leaf-spine,
   eBGP underlay: RFC 7938; private ASNs: RFC 6996; /31 links: RFC 3021; private space: RFC 1918);
   IaC; hybrid/cloud IPAM (AWS VPC IPAM, Azure AVNM IPAM). **End with a gap statement that
   leads to the RQ.**
3. **Methodology**: design-science / experimental approach; controlled comparison; equivalent
   datasets proven by canonical SHA256; manual baseline definition (automated CSV operations,
   **not** human timing: state this as a validity limit); metrics per SQ; T01–T10 table;
   paired, order-alternated runs, warm-ups; immutable raw-evidence policy; statistical
   treatment; threats to validity.
4. **Artifact design**: architecture diagram; addressing hierarchy; physical model;
   NetBox object model; Brick/fabric design, ASN plan and its 16-bit scaling limit
   (RFC 6996 4-byte migration path); config-rendering pipeline; hybrid extension design.
5. **Implementation**: Docker/NetBox; script pattern (precheck → apply → idempotency);
   canary strategy (BRK-B01); brownfield protection; evidence logging; reproduction steps.
6. **Results**: Table A (latency), Table B (correctness/control), three figures, produced by
   `44-process-t01-t10-results.py`. Report facts only; no interpretation here.
7. **Discussion**: answer each SQ. Where the CSV wins (raw latency, often 1–2 orders of
   magnitude). Where NetBox wins (write-time conflict prevention, context, hierarchy,
   rebuild/idempotency). What NetBox did **not** prevent (report T05 honestly). Overhead
   vs control trade-off. DCO/GND relevance. Limitations and threats to validity.
8. **Conclusion**: direct answer to the RQ from the measured evidence; future work (full
   20-brick scale with 4-byte ASNs, CI pipeline, IPv6, multi-account IPAM).

## 5. Threats to validity (draft list for Ch3/Ch7)

- **Construct:** the "manual" baseline is scripted CSV manipulation, so it measures file-based
  state management, not human effort. Human error rates and timing were not measured.
- **Internal:** NetBox runs locally on Docker Desktop, so latencies include container/HTTP
  overhead on one laptop. Runs were order-alternated to limit cache/order bias.
- **External:** a single NetBox version (4.7, frozen during the study), a single /24 test prefix,
  and a simulated DC. Results may differ with remote, HA or loaded deployments.
- **Statistical:** T05 (n = 6 deterministic cases) and T10 (n = 2 runs) are descriptive only.
- **Scope of T10:** rebuild covers prefixes and controlled IPs. DCIM and fabric reproducibility
  is evidenced by the idempotency logs of scripts 06–30, not by T10 itself.

## 6. Language guard (professional context)

Use: "AWS-inspired hyperscale private data centre model", "Brick-inspired architecture",
"network deployment workflow". Never state or imply that the lab reproduces internal AWS
topology, tooling or procedures.

## 7. Update 06 Dec 2026: traceability files and NetBox freeze

The plan above is kept as written on 03 Dec 2026. Since then:

- **Traceability:** `03-architecture/atu-learning-outcomes-alignment.md` (architecture → programme areas) and
  `09-paper/academic-traceability-matrix.md` (area → concept → objective → component → evidence → experiment → result →
  chapter → status) implement §3 at programme level. The official ATU descriptors are still not in the repository; the
  template request in the header above is still open.
- **Artifact scope:** NetBox functional expansion ended at Stage 18F (`03-architecture/netbox-implementation-freeze.md`).
  The hybrid extension in §1 and §3 now runs as Stage 18G Terraform foundation (NetBox → validated intent → Terraform,
  no AWS writes), Stage 18H AWS VPC IPAM and Stage 18I reconciliation. It stays outside the T01–T10 evidence, as stated in §3.
