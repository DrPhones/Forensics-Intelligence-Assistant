# Next Action

## Waiting on the owner

1. Approve creating the private strategy repository. It must be private, and its access is
   checked before it is created.
2. The local items in `LOCAL_VALIDATION_QUEUE.md`, LV-001 and LV-002 first, then LV-010 and
   LV-011 (Windows: the adapter, junctions, open files, renames, paths, read-only attributes).
3. Fix the GitHub account billing lock so CI jobs start (KI-010), then the Windows results.
4. Review ADR-0008 and the iLEAPP adapter (0.2.0, after two AI reviews; a human review is
   still needed).
5. Decide on ADR-0009 (signed custody; an optional, pinned `cryptography` dependency).

## Publication and CI (approved by the owner on 2026-12-02)

1. Done: `claude/fia-public` is pushed after the public-scope check, with a draft pull request.
   Never merge it without the owner. Every later push repeats the check.
2. Linux and Windows CI on Python 3.11 and 3.13: triggered, but GitHub does not start the jobs
   (KI-010). Fix Windows differences without weakening a protection, and record each one.

## Next engineering task (approved scope: roadmap 0.2 Mobile Foundation)

**Engine protocol v2 and the first iLEAPP adapter, on synthetic data.**

Acceptance criteria:
- ~~Protocol v2 adds input schemas, structured error codes and compatibility information
  (KI-005), with v1 engines still passing.~~ Done: `fia.engine/2`, `tests/test_fia_protocol_v2.py`.
- ~~An ADR for subprocess adapters.~~ Done: ADR-0008.
- ~~One iLEAPP module run through the adapter against a synthetic iOS fixture, with provenance
  that includes the iLEAPP version and commit.~~ Done: `accountData`, real run recorded in
  `TEST_RESULTS.md`.
- ~~Tests: normal, missing tool, tool timeout, malformed tool output, the working copy
  unchanged.~~ Done: the directive's eleven cases and more, mutation-checked.
- ~~SQLite query time budget (KI-003).~~ Done: engine 0.1.5, `tests/test_fia_time_budget.py`.

Stop and ask if: iLEAPP's license or bundled components conflict with the registry rules, or a
real device extraction would be needed to test.

## Then (Phase 0.2 directive, in order)

1. ~~Risk remediation plan and ADR-0009.~~ Done: `docs/security/RISK_REMEDIATION_PLAN.md`,
   ADR-0009 proposed. Next from the plan without owner decisions: KI-024 (validate custody event
   structure).
2. ~~Static review of Windows behaviour.~~ Done: findings fixed or tracked (KI-014, KI-017,
   KI-032 to KI-036, LV-011), `TEST_RESULTS.md`.
3. ~~Independent review of the phase 0.2 changes, then the phase report to the owner.~~ Done:
   adapter review fixed (0.2.0), phase report sent.
4. ALEAPP `accounts_de`, only after the owner reviews ADR-0008
   (`docs/architecture/ALEAPP_ADAPTER_PLAN.md`).
