# Submission package manifest (boundary of the academic deliverable)

*Stage 18J-A working document (not submission text). It fixes what the academic submission package may contain and what
it must never contain. The package is assembled and audited in Stage 18K with
`09-paper/FINAL-SUBMISSION-AUDIT-CHECKLIST.md`.*

## 1. Three surfaces

| Surface | Purpose | Content |
|---|---|---|
| Engineering repository | technical implementation and immutable provenance | the Git repository including its full history and all hash-frozen evidence |
| Current tree | clean professional state | the files at the latest commit; current material audited at 0 findings for attribution, secrets, AWS identifiers, private paths, internal material and e-mail addresses |
| Academic submission package | curated assessment deliverable | only the items in §2, selected from the current tree; never the Git history |

The final Word document and PDF are written from the current tree and the processed evidence. They contain no Git-history
content and no commit trailers.

## 2. Allowed content

The package may contain only:

- the final DOCX
- the final PDF
- approved figures (every one marked APPROVED FOR WORD = YES in `09-paper/FIGURE-MANIFEST.md`)
- selected sanitised or processed evidence, chosen from `07-testing/processed/`, `08-evidence/charts/` (with
  `08-evidence/charts/data/`) and the Stage 18C–18J validation results listed in `08-evidence/FINAL-EVIDENCE-MANIFEST.md`
- the final evidence manifest (`08-evidence/FINAL-EVIDENCE-MANIFEST.md`)
- academic traceability material, if required (for example `09-paper/academic-traceability-matrix.md`)
- a source appendix only when required, produced from tracked files with `git archive` (never by copying or zipping the
  working folder)

Every item selected for the package is re-scanned in Stage 18K before upload.

## 3. Always excluded

| Category | Items |
|---|---|
| Version control | `.git/`, the Git history and any history export |
| Historical raw evidence with local paths | the 44 files listed in §5 |
| Private material | the private archive, the Terraform state backup, the owner's private progress tracker |
| Terraform working files | `terraform.tfstate`, `terraform.tfstate.backup`, `*.tfplan`, `.terraform/` |
| Credentials and configuration | `.env`, AWS CLI configuration, credential and login caches, NetBox tokens |
| Development material | development worklogs, superseded drafts, scratchpads, prompts, chat transcripts, tool transcripts |
| Images | unapproved screenshots and any figure not approved in `09-paper/FIGURE-MANIFEST.md` |
| Local files | temporary files, `__pycache__/`, `.pytest_cache/`, `.venv/`, IDE settings, local start-up scripts |

## 4. Records

```text
GIT_HISTORY_DECISION = KEEP_HISTORY_UNCHANGED_DOCUMENTED
historical_legacy_commits_with_findings = 5
history_rewritten = false
historical_raw_private_path_files = 44
historical_raw_preserved = true
included_in_submission_package = false
CURRENT_IPAM_SCREENSHOT_PRIVACY = PASS
```

`CURRENT_IPAM_SCREENSHOT_PRIVACY` was recorded after visual inspection on 07 Dec 2026 of the current
`08-evidence/screenshots/IPAM (1).png` (991 × 1064 px, NetBox login page only; no browser tabs, bookmarks, browser profile,
address bar, e-mail fragment, student number, private URL or notification; no PNG text or EXIF metadata). It is valid
only for the file with this SHA256:

```text
IPAM_SCREENSHOT_SHA256 = 246970d0331ea1da3bedbbfe337c0f9a9b605f15b02f5e9a5a5c76de6d80c026
```

Earlier lab screenshots in `08-evidence/screenshots/` are setup evidence and are not planned figures; none enters the
package unless it is added to `09-paper/FIGURE-MANIFEST.md` and approved there.

Academic-integrity and tool-use declarations required by the ATU submission process are a separate final-submission
compliance item for Stage 18K. They are answered truthfully at that point and are not pre-filled here.

## 5. Historical raw evidence excluded from the package (44 files)

These files are immutable engineering evidence (SHA256 freeze for T01–T10) and stay unchanged in the repository. They
record a local working path from the capture environment, so they are not placed in the academic package. A result that
originates in one of them is cited from its sanitised processed counterpart in `07-testing/processed/`.

| File |
|---|
| `07-testing/raw/t01-preflight.json` |
| `07-testing/raw/t04-duplicate-detection-result.json` |
| `08-evidence/logs/brick-architecture-plan.txt` |
| `08-evidence/logs/brick-b01-asn-correction-run.txt` |
| `08-evidence/logs/brick-b01-canary-render-run.txt` |
| `08-evidence/logs/brick-b01-full-render-run.txt` |
| `08-evidence/logs/brick-b01-routed-links-run.txt` |
| `08-evidence/logs/brick-b01-routing-intent-run.txt` |
| `08-evidence/logs/config-rendering-api-discovery-run.txt` |
| `08-evidence/logs/data-centre-metadata-plan.txt` |
| `08-evidence/logs/ipam-routing-foundation-run.txt` |
| `08-evidence/logs/netbox-current-state-audit.txt` |
| `08-evidence/logs/netbox-data-model-discovery.txt` |
| `08-evidence/logs/netbox-full-coverage-after-config-foundation.txt` |
| `08-evidence/logs/netbox-full-coverage-after-ipam-canary-fixed.txt` |
| `08-evidence/logs/netbox-full-coverage-after-ipam-canary.txt` |
| `08-evidence/logs/netbox-full-coverage-after-loopbacks.txt` |
| `08-evidence/logs/netbox-full-coverage-after-platform-assignment.txt` |
| `08-evidence/logs/netbox-full-coverage-after-routed-links.txt` |
| `08-evidence/logs/netbox-full-coverage-run.txt` |
| `08-evidence/logs/pre-rack-automation-backup-sha256.txt` |
| `08-evidence/logs/repository-current-state-audit.txt` |
| `08-evidence/logs/t01-fixture-apply.txt` |
| `08-evidence/logs/t01-fixture-idempotency.txt` |
| `08-evidence/logs/t01-fixture-precheck.txt` |
| `08-evidence/logs/t01-next-available-benchmark-run.txt` |
| `08-evidence/logs/t01-preflight-after-fixture.txt` |
| `08-evidence/logs/t01-preflight-run.txt` |
| `08-evidence/logs/t02-single-ip-allocation-run.txt` |
| `08-evidence/logs/t03-bulk-allocation-run.txt` |
| `08-evidence/logs/t04-duplicate-detection-precheck.txt` |
| `08-evidence/logs/t04-duplicate-detection-run.txt` |
| `08-evidence/logs/t05-invalid-subnet-precheck.txt` |
| `08-evidence/logs/t05-invalid-subnet-run.txt` |
| `08-evidence/logs/t06-owner-lookup-precheck.txt` |
| `08-evidence/logs/t06-owner-lookup-run.txt` |
| `08-evidence/logs/t07-utilisation-precheck.txt` |
| `08-evidence/logs/t07-utilisation-run.txt` |
| `08-evidence/logs/t08-release-precheck.txt` |
| `08-evidence/logs/t08-release-run.txt` |
| `08-evidence/logs/t09-reallocation-precheck.txt` |
| `08-evidence/logs/t09-reallocation-run.txt` |
| `08-evidence/logs/t10-rebuild-precheck.txt` |
| `08-evidence/logs/t10-rebuild-run.txt` |
