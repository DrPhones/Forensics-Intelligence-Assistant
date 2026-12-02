# Handover

State on 2026-12-02, after Genesis Phase Zero and the preparation of the public branch. For the
Genesis report in Arabic, see `GENESIS_REVIEW.ar.md`.

## Where things are

- Branch `claude/fia-public` holds Genesis without the owner's private documents
  (`docs/governance/PUBLIC_SCOPE.md`). The owner approved pushing it, after the check in that
  file, and opening a draft pull request. Nothing is merged into `main` without the owner.
- The core is `fia/`, tests are in `tests/`, and the docs map is in `CLAUDE.md`.
- 128 tests pass on Python 3.11 and 3.13 in the container, and as an unprivileged user
  (TEST_RESULTS.md). Seven rounds of agent review. 78 reverted fixes were each caught by
  their tests; the one change without such a test is listed in TEST_RESULTS.md.
- Not verified: Windows until CI runs (KI-010), and the owner's machine (KI-002). Work that needs
  a device or the owner's machine is in `LOCAL_VALIDATION_QUEUE.md`.

## Open questions for the owner

1. Approval to create the private strategy repository.
2. The local items in `LOCAL_VALIDATION_QUEUE.md` (LV-001, LV-002 first).

## How to resume

Follow the continuity protocol in `AGENTS.md`, then `NEXT_ACTION.md`.
