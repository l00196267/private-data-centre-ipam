# NetBox implementation freeze

**Effective:** 06 Dec 2026, after Stage 18F (commit `b13bbc0`, final validation 57/57; 18D 35/35 and 18E 53/53 after 18F;
P0 open 0).

**NetBox functional expansion ends at Stage 18F.**

## Allowed from this point

- bug fixes
- validation fixes
- documentation fixes
- security / confidentiality fixes
- reconciliation work (for example Stage 18I NetBox ↔ AWS reconciliation, read-only first)

## Not allowed (unless a genuine blocker is discovered and recorded)

- new NetBox feature domains
- new physical infrastructure features
- new operational workflows
- new monitoring platforms
- new DCIM expansion

Any exception must name the blocker, the evidence that it blocks a P0 item or the research question, and the smallest
change that removes it. It follows the existing gate (discover → plan → precheck → dry-run → canary → apply → read-back →
validate → idempotency → evidence) and the protected-set invariants (T01–T10, brownfield, 18D-r2 baseline, no DELETE).

## Known P1 limitations (documented, not blockers)

These remain open by decision and are reported as limitations, not implemented after the freeze:

| P1 item | Current state | Why it is not a blocker |
|---|---|---|
| IP-level ownership / DNS | ownership held on devices and prefixes; no per-IP owner, no DNS records | the research question concerns allocation accuracy, conflict prevention and reproducibility, all measured in T01–T10 |
| Brownfield metadata | protected brownfield devices keep partial metadata | they are deliberately immutable (brownfield protection invariant) |
| Real asset identity | synthetic SIM-AT-* identities only | no real hardware exists in the lab; real serials would be fabricated data |
| Change-log limitations | single API identity; observed NetBox 4.7.1 serialization limitation handled by the count-only adapter | change history is still complete and counted; per-person identity needs a multi-user deployment |
| Custom-field schema limitations | custom fields optional; validation done by scripts | enforcement is shown by the validators; making fields required would alter protected objects |
| Service ownership | operational owner roles, no service catalogue | outside the IPAM research scope |
| Monitoring integration | SIMULATED_MONITORING fixtures only | no production monitoring source exists for a simulated lab |

Source of these items: `07-testing/processed/professional-ipam-audit.json` (audit 52 gap analysis).
