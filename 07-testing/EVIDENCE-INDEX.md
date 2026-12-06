# T01–T10 Evidence Index

Report source: `05-automation/44-process-t01-t10-results.py` (run 2026-12-03T21:15:57.607286+00:00).
SHA256 hashes of every file are frozen in `07-testing/evidence-freeze-manifest.json`.
Logs of T01–T05 were captured by PowerShell `Tee-Object` and are UTF-16; later logs are UTF-8.

| Test | Scripts | Raw evidence | Processed | Logs |
|---|---|---|---|---|
| T01 | `31-t01-preflight.py`<br>`32-create-t01-controlled-fixture.py`<br>`33-measure-t01-next-available.py` | `t01-controlled-fixture.json`<br>`t01-next-available-ip-runs.csv`<br>`t01-preflight.json` | `t01-next-available-ip-summary.json` | `t01-fixture-apply.txt`<br>`t01-fixture-idempotency.txt`<br>`t01-fixture-precheck.txt`<br>`t01-next-available-benchmark-run.txt`<br>`t01-preflight-after-fixture.txt`<br>`t01-preflight-run.txt` |
| T02 | `34-measure-t02-single-ip-allocation.py` | `t02-single-ip-allocation-runs.csv` | `t02-single-ip-allocation-summary.json` | `t02-allocation-precheck.txt`<br>`t02-single-ip-allocation-run.txt` |
| T03 | `35-measure-t03-bulk-allocation.py` | `t03-bulk-allocation-runs.csv` | `t03-bulk-allocation-summary.json` | `t03-bulk-allocation-precheck.txt`<br>`t03-bulk-allocation-run.txt` |
| T04 | `36-t04-duplicate-detection-precheck.py`<br>`37-run-t04-duplicate-detection.py` | `t04-duplicate-detection-precheck.json`<br>`t04-duplicate-detection-result.json`<br>`t04-manual-duplicate-working-copy.csv` | `t04-duplicate-detection-summary.json` | `t04-duplicate-detection-precheck.txt`<br>`t04-duplicate-detection-run.txt`<br>`t04-global-unique-setting.txt` |
| T05 | `38-t05-invalid-subnet-precheck.py`<br>`39-run-t05-invalid-subnet.py` | `t05-invalid-subnet-precheck.json`<br>`t05-invalid-subnet-result.json`<br>`t05-manual-invalid-subnet-working-copy.csv` | `t05-invalid-subnet-summary.json` | `t05-invalid-subnet-precheck.txt`<br>`t05-invalid-subnet-run.txt`<br>`t05-post-run-verification.txt` |
| T06 | `40-t06-owner-lookup-precheck.py`<br>`41-run-t06-owner-lookup.py` | `t06-owner-lookup-precheck.json`<br>`t06-owner-lookup-result.json`<br>`t06-owner-lookup-runs.csv` | `t06-owner-lookup-summary.json` | `t06-owner-lookup-precheck.txt`<br>`t06-owner-lookup-run.txt` |
| T07 | `42-t07-utilisation-precheck.py`<br>`43-run-t07-utilisation.py` | `t07-utilisation-precheck.json`<br>`t07-utilisation-result.json`<br>`t07-utilisation-runs.csv` | `t07-utilisation-summary.json` | `t07-utilisation-precheck.txt`<br>`t07-utilisation-run.txt` |
| T08 | `46-t08-release-precheck.py`<br>`47-run-t08-release-ip.py` | `t08-pre-release-manual-ipam-backup.csv`<br>`t08-pre-release-netbox-objects.json`<br>`t08-release-precheck.json`<br>`t08-release-result.json`<br>`t08-release-runs.csv` | `t08-release-summary.json` | `t08-release-precheck-attempt1-format-error.txt`<br>`t08-release-precheck.txt`<br>`t08-release-run.txt` |
| T09 | `48-t09-reallocate-precheck.py`<br>`49-run-t09-reallocate-ip.py` | `t09-reallocation-precheck.json`<br>`t09-reallocation-result.json`<br>`t09-reallocation-runs.csv` | `t09-reallocation-summary.json` | `t09-reallocation-precheck.txt`<br>`t09-reallocation-run.txt` |
| T10 | `50-t10-rebuild-precheck.py`<br>`51-run-t10-rebuild-reproducibility.py` | `t10-rebuild-precheck.json`<br>`t10-rebuild-result.json`<br>`t10-rebuild-runs.csv`<br>`t10-rebuilt-manual-ipam-run1.csv`<br>`t10-rebuilt-manual-ipam-run2.csv`<br>`t10-source-of-truth-export.json` | `t10-rebuild-summary.json` | `t10-post-run-verification.txt`<br>`t10-rebuild-precheck.txt`<br>`t10-rebuild-run.txt` |

## Cross-test outputs

- `07-testing/processed/t01-t10-master-results.csv` / `.json` — master results dataset
- `07-testing/processed/t01-t10-statistical-summary.json` — statistics, consistency checks, inconsistencies
- `08-evidence/charts/` — paper figures (PNG 300 dpi + PDF) with source data in `charts/data/`
- `09-paper/results-t01-t10.md` — Results synthesis (result / interpretation / limitation)

## Notes

- `08-evidence/logs/t08-release-precheck-attempt1-format-error.txt` is a preserved failed attempt (script formatting bug, no writes, no evidence produced).
- T04 also relies on `08-evidence/logs/t04-global-unique-setting.txt` (ENFORCE_GLOBAL_UNIQUE=True).
- T05 and T10 have independent read-only verification logs (`*-post-run-verification.txt`).
