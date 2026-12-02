# Next Action

## Waiting on the owner

1. Approve creating the private strategy repository. It must be private, and its access is
   checked before it is created.
2. The local items in `LOCAL_VALIDATION_QUEUE.md`, LV-001 and LV-002 first.

## Current task: publication and CI (approved by the owner on 2026-12-02)

1. Run the check in `docs/governance/PUBLIC_SCOPE.md`, push `claude/fia-public`, and open a
   draft pull request. Never merge it without the owner.
2. Linux and Windows CI on Python 3.11 and 3.13. Fix Windows differences without weakening a
   protection, and record each difference.

## Next engineering task (approved scope: roadmap 0.2 Mobile Foundation)

**Engine protocol v2 and the first iLEAPP adapter, on synthetic data.**

Acceptance criteria:
- ~~Protocol v2 adds input schemas, structured error codes and compatibility information
  (KI-005), with v1 engines still passing.~~ Done: `fia.engine/2`, `tests/test_fia_protocol_v2.py`.
- An ADR for subprocess adapters (timeout, separate venv, read-only copy, output parsing).
- One iLEAPP module run through the adapter against a synthetic iOS fixture. Its output becomes
  FIA artifacts with provenance that includes the iLEAPP version and commit.
- Tests: normal, missing tool, tool timeout, malformed tool output, the working copy unchanged.
- ~~SQLite query time budget (KI-003).~~ Done: engine 0.1.5, `tests/test_fia_time_budget.py`.

Stop and ask if: iLEAPP's license or bundled components conflict with the registry rules, or a
real device extraction would be needed to test.
