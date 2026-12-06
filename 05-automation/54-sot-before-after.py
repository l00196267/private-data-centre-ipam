"""Stage 18B-8: compare the 18A baseline audit with the current audit (file-only, no NetBox access)."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / "07-testing/processed/professional-ipam-audit-18a-baseline.json"
CUR = ROOT / "07-testing/processed/professional-ipam-audit.json"
OUT = ROOT / "03-architecture/stage18b-before-after.md"
CORRECTIONS = {
    "Config context scope": "18A finding was a false positive: the context has been tag-scoped (tag `canary`) since creation; "
                            "the 18A audit ignored string-valued tags. Fixed in the audit, no NetBox change made.",
}

b, a = (json.loads(p.read_text(encoding="utf-8")) for p in (BASE, CUR))
rb = {g["component"]: g for g in b["gap_analysis"]}
ra = {g["component"]: g for g in a["gap_analysis"]}
sb = {s["domain"]: s["level"] for s in b["maturity_scorecard"]}
qb = {q["question"]: q["answerable"] for q in b["sot_questions"]}
esc = lambda t: str(t).replace("|", "/")
L = ["# Stage 18B-8 - Professional SoT re-assessment: before (18A) vs after (18B)", "",
     f"Baseline: `{BASE.relative_to(ROOT).as_posix()}` (byte-exact from commit 7788ac2, audit {b['finished_utc']}).",
     f"After: `{CUR.relative_to(ROOT).as_posix()}` (audit {a['finished_utc']}, read-only, change log unchanged during audit).",
     "Report source: `05-automation/54-sot-before-after.py`.", "",
     "## Status summary", "", "| Status | 18A | 18B |", "|---|---|---|"]
for k in ["IMPLEMENTED", "PARTIAL", "MISSING", "NOT REQUIRED", "FUTURE", "UNDEFINED"]:
    L.append(f"| {k} | {b['status_summary'].get(k, 0)} | {a['status_summary'].get(k, 0)} |")
L += ["", "## Maturity (0-5, rule-based)", "", "| Domain | 18A | 18B | Why not higher (18B) |", "|---|---|---|---|"]
L += [f"| {s['domain']} | {sb.get(s['domain'])} | {s['level']} | {esc(s['why_not_higher'])} |" for s in a["maturity_scorecard"]]
L += ["", "## Gap rows that changed", "", "| P | Component | 18A | 18B | Current (18B) | Note |", "|---|---|---|---|---|---|"]
for c, g in ra.items():
    o = rb.get(c)
    if not o or o["status"] != g["status"]:
        L.append(f"| {g['priority']} | {c} | {o['status'] if o else 'new row'} | {g['status']} | {esc(g['current'])} | {CORRECTIONS.get(c, '')} |")
L += ["", "## SoT questions that changed", "", "| Question | 18A | 18B |", "|---|---|---|"]
L += [f"| {q['question']} | {qb.get(q['question'])} | {q['answerable']} |" for q in a["sot_questions"] if qb.get(q["question"]) != q["answerable"]]
L += ["", "## Remaining open P0 / P1", "", "| P | Area | Component | Status | Stage |", "|---|---|---|---|---|"]
for c, g in sorted(ra.items(), key=lambda x: (x[1]["priority"], x[1]["area"], x[0])):
    if g["priority"] in ("P0", "P1") and g["status"] not in ("IMPLEMENTED", "NOT REQUIRED"):
        L.append(f"| {g['priority']} | {g['area']} | {c} | {g['status']} | {g.get('stage')} |")
OUT.write_text("\n".join(L) + "\n", encoding="utf-8", newline="\n")
print(f"Wrote {OUT.relative_to(ROOT).as_posix()}")
