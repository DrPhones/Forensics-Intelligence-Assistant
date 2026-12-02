---
name: fia-evidence-integrity
description: Rules and checks for any FIA change that touches evidence acquisition, hashing, working copies, chain of custody, reports or verification. Use before editing fia/evidence.py, fia/hashing.py, fia/custody.py, fia/analysis.py, fia/report.py, fia/verify.py or evidence_integrity.py.
---

# FIA evidence integrity

**Goal.** Keep originals unchanged, results traceable, and every integrity claim provable.

**Scope.** Acquisition, hashing, working copies, manifests, custody events, result and report
hashing, verification. Not engines' parsing logic (see `fia-parser-development`).

**Inputs.** The requested change. `docs/security/THREAT_MODEL.md`, ADR-0003 and ADR-0004.

**Steps.**
1. State which invariant the change touches: source opened read-only only; working copy equals the
   acquisition hash; working copy verified before and after each engine; every result and report
   hash recorded in custody; custody chain verified before append; verifier never writes.
2. Write the failing test first, including a tamper or negative case.
3. Make the smallest change. Keep `evidence_integrity.py` and its v1 manifest format compatible.
4. Run `python -B -m unittest discover -s tests -v` and the vertical slice from `AGENTS.md`.
5. Ask `fia-independent-reviewer` for a review. Report to the owner for approval.

**Constraints.** No new cryptography or dependencies without an ADR. No weakening of any check to
make a test pass. No real evidence.

**Outputs.** Code, tests, updated THREAT_MODEL/DATA_SCHEMA when behaviour changes, memory files.

**Quality bar.** Every new failure path has a test. Errors are a single line, with no traceback,
and never leak evidence content.

**Permissions.** Repository files only; synthetic data in temporary directories.

**Stop when.** An invariant would weaken, a core test fails, or the change needs signing or keys
(that needs an ADR and owner approval).

**Tests.** `tests/test_fia_vertical_slice.py`, `tests/test_fia_integrity.py`,
`tests/test_evidence_integrity.py`.
