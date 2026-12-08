# Final submission audit checklist (Stage 18K)

*Prepared in Stage 18J-A; executed in Stage 18K, after the final Word document and PDF exist. Each item is ticked only
with evidence (command output or a reviewed screenshot). The pattern lists used for the attribution and confidentiality
searches are the same private lists used in Stage 18J-A; they are held outside the repository and are not committed.*

## 1. Scope of the final audit

- [ ] Git repository - current tracked tree (`git ls-files`) and staged files
- [ ] Git history - every reachable commit: subjects, bodies, trailers, author / committer metadata, and file content
- [ ] final Word DOCX
- [ ] final PDF
- [ ] all screenshots and exported figures (`09-paper/figures/`), including image metadata (PNG text chunks, EXIF)
- [ ] document properties of DOCX and PDF (author, company, title, subject, keywords, last modified by, template)
- [ ] comments (none may remain), tracked changes (all accepted or rejected), hidden text (none)
- [ ] headers/footers, captions, cross-references, table of contents
- [ ] bibliography (Harvard style; every in-text citation resolves; no unverified source)
- [ ] hyperlinks (each target opens and is public; no internal or private URL)
- [ ] appendices (only intended material)
- [ ] filenames of every submitted file
- [ ] ZIP / package contents (list every entry before upload)

## 2. Final conditions (all must hold)

- [ ] no automated-author attribution anywhere (text, metadata, history, filenames)
- [ ] no references to automated writing tools or model vendors unrelated to the academic subject
- [ ] no prompt fragments, tool transcripts or conversation text
- [ ] no hidden comments or notes about how text was produced
- [ ] no AWS account identifiers, account aliases or ARNs
- [ ] no AWS credentials, session tokens or keys; no NetBox token
- [ ] no AWS resource IDs (IPAM, scope, pool, VPC, subnet, ENI, route table, security group)
- [ ] no internal company information, internal URLs, internal tool names or internal screenshots
- [ ] no private local paths (user name, synchronised-folder paths, backup or archive locations)
- [ ] no accidental personal or private information (e-mail addresses, student numbers, browser tabs or bookmarks)

## 3. How to check (Stage 18K)

1. Repository and history: re-run the private Stage 18J-A attribution and privacy audits against the final commit;
   expected result 0 for current material. Historical findings are handled according to the owner decisions recorded in
   `03-architecture/FINAL-IMPLEMENTATION-FREEZE.md` §9.
2. DOCX: File → Info → Check for Issues → **Inspect Document** (comments, revisions, document properties, personal
   information, headers/footers, hidden text, invisible content); remove what it finds, then re-inspect. Confirm Review
   → Track Changes is off and no change remains. Open File → Info → Properties → Advanced Properties and check every field.
3. PDF: open Document Properties (author, producer, creator, keywords); export from the cleaned DOCX; search the PDF text
   for the private pattern lists; confirm bookmarks and hyperlinks.
4. Images: inspect every figure at 200 % against the rules in `09-paper/SCREENSHOT-CAPTURE-GUIDE.md` §2; strip metadata
   before insertion if any is present; every row in `09-paper/FIGURE-MANIFEST.md` must be APPROVED FOR WORD = YES.
5. Package: follow `09-paper/SUBMISSION-PACKAGE-MANIFEST.md` (allowed content and exclusions). Build any source archive
   from tracked files only (`git archive`), never by zipping the working folder; this keeps out `.venv/`, `.env`,
   Terraform state, saved plans, `.terraform/`, local settings and anything private. List the ZIP entries and compare
   them with the manifest.
6. Raw evidence: decision `KEEP_IMMUTABLE_EXCLUDE_FROM_SUBMISSION` (freeze document §9). The 44 historical raw logs that
   contain a local path stay unchanged in the repository and are not placed in the submission package; the paper cites
   them by file name and SHA256 only. Never edit the hash-frozen originals.
7. Terminology: confirm that project labels taken from professional practice (for example `GND`, `J5-style`,
   `Morpheus-style`, `BFC`, `DCEO`) are generic and not employer-internal names before they appear in the paper; prefer
   the generic equivalents in the paper text (network deployment team, priority trouble ticket, readiness gate,
   brick-based Clos fabric, data-centre engineering operations).
8. Declarations: if the ATU submission process presents a mandatory academic-integrity or tool-use declaration, complete
   it truthfully as a separate compliance item. It is not pre-filled in the repository and is not part of the engineering
   documentation.

## 4. Result record

| Item | Tool / method | Result | Evidence | Date |
|---|---|---|---|---|
| Repository current tree | private attribution and privacy audits | | | |
| Git history | private attribution audit | | | |
| DOCX | Inspect Document + text search | | | |
| PDF | properties + text search | | | |
| Figures | manual review at 200 % + metadata check | | | |
| Package | ZIP listing | | | |
