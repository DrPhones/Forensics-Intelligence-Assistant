---
name: fia-session-handover
description: FIA continuity protocol. Use at the start of every session to resume from the engineering memory, and at the end of every task or checkpoint to update it so another model can continue without re-explanation.
---

# FIA session handover

**Goal.** Any model can resume FIA work from the repository alone.

**Scope.** Start and end of sessions and checkpoints.

**Inputs.** `git status`, `CLAUDE.md`, `AGENTS.md`, `docs/memory/*`.

**Steps at start.**
1. `git status`; `git log --oneline -5`.
2. Read `PROGRESS.md`, `NEXT_ACTION.md` and `KNOWN_ISSUES.md`, then only the documents the task needs.
3. Run the test suite. Compare with `TEST_RESULTS.md`. Report any difference before starting.
4. Confirm the next approved task with the owner if `NEXT_ACTION.md` is waiting on them.

**Steps at end.**
1. Run the tests and record the command, Python version, count and result in `TEST_RESULTS.md`.
2. Update `PROGRESS.md` (what was done), `NEXT_ACTION.md` (next task with acceptance criteria),
   `KNOWN_ISSUES.md`, `CAPABILITY_MATRIX.md`, and an ADR if an engineering decision was made.
3. Update `HANDOVER.md` with the state, open questions and anything uncommitted.
4. Commit locally with a clear message. Push only with the owner's approval.

**Constraints.** No secrets, case data or personal data in memory files. Never claim work
continues after the session ends.

**Outputs.** Updated memory files and a local commit.

**Quality bar.** A new model reading only the memory files can state the current state, the next
task, and how to verify it.

**Permissions.** Repository files; git commit (not push).

**Stop when.** Tests fail at session start, or the working tree has unexplained changes. Report to
the owner first.

**Tests.** The test suite run recorded in `TEST_RESULTS.md`.
