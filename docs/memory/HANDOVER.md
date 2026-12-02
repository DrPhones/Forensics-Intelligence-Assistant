# Handover

State on 2026-12-02, during phase 0.2 (Mobile Foundation). For the Genesis report in Arabic, see
`GENESIS_REVIEW.ar.md`.

## Where things are

- Branch `claude/fia-public` holds FIA without the owner's private documents
  (`docs/governance/PUBLIC_SCOPE.md`), pushed with a draft pull request. Every push follows the
  check in that file. Nothing is merged into `main` without the owner.
- The core is `fia/`, tests are in `tests/`, and the docs map is in `CLAUDE.md`.
- Phase 0.2 so far: engine protocol v2, time budget, the iLEAPP `accountData` adapter with its
  external-tool runtime (ADR-0008), the risk remediation plan, and ADR-0009 (signed custody,
  proposed). 181 tests pass on Python 3.11 and 3.13 in the container (`TEST_RESULTS.md`).
- The pinned iLEAPP (`v2026.5.0`, `93393a6`) was installed in the cloud container only, outside
  the repository, to run it once on synthetic data. It is not part of FIA and is not in Git.
- Not verified: Windows, until CI runs (KI-010) or LV-003 and LV-010 run locally; the owner's
  machine (KI-002). Work that needs a device or the owner's machine is in
  `LOCAL_VALIDATION_QUEUE.md`.

## Open questions for the owner

1. Approval to create the private strategy repository.
2. Clear the GitHub billing lock so CI jobs start (KI-010).
3. Decide on ADR-0009: an optional, pinned `cryptography` dependency for signed custody.
4. Review ADR-0008 and the iLEAPP adapter before the ALEAPP adapter starts.
5. The local items in `LOCAL_VALIDATION_QUEUE.md` (LV-001, LV-002, then LV-010).

## How to resume

Follow the continuity protocol in `AGENTS.md`, then `NEXT_ACTION.md`.
