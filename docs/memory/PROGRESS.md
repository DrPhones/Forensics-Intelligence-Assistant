# Progress

## 2026-12-02 — Genesis Phase Zero

- Audited the repository: one standard-library CLI (`evidence_integrity.py`), 6 tests passing on
  Python 3.11.18 and 3.13.18, CI on Ubuntu and Windows with actions pinned by SHA, Apache-2.0.
- Audited the cloud container (Linux x86_64, 4 cores, 15.7 GiB RAM; Python 3.11/3.12/3.13, git,
  Docker, Node 22, Rust 1.97, uv, gh, Claude Code 2.1.334; no Ollama, PowerShell or NVIDIA GPU).
  The owner's machine is pending (KI-002).
- Built the `fia` package (standard library only): case and authorization, read-only acquisition
  with a verified working copy and Evidence DNA, hash-chained custody, engine protocol v1 with
  SQLite and plist engines, timeline, provenance, JSON and HTML reports, read-only verifier,
  synthetic data, CLI.
- Added 38 tests (44 in total) covering the vertical slice, tampering, authorization, invalid input,
  malformed files, resource limits, path handling and secret leakage.
- Assessed open-source sources (iLEAPP, ALEAPP, MVT, libimobiledevice, Sleuth Kit, dfVFS, plaso,
  ExifTool, CASE/UCO) and Claude Code tooling (superpowers and 11 official plugins), with
  SkillSpector scans and hook reviews.
- Wrote the constitution, decisions, ADRs 0001–0007, architecture, engine protocol, data schema,
  threat model, risk register, registries and engineering memory. Added 5 project skills and
  3 agents.
- Independent review by a separate review agent, seven rounds (TEST_RESULTS.md):
  - Round 1 on `78c65ea`: five high findings (H1–H5) and lower ones. Fixed in `b315683`, with
    72 tests and 22 of 22 mutations caught.
  - Round 2 on `b315683`: approve with fixes; N1–N5 and three partial fixes. Fixed with 85 tests
    and 37 of 37 mutations caught; a case built by the earlier code still verifies.
  - Round 3 on the round-2 changes: reject. An empty-cell crash (a round-2 regression), key
    paths outside the output budget, a false alarm on a combined report over 64 MiB, and
    cleanup that followed links. Fixed with an output budget in result-file bytes, 98 tests and
    54 of 54 mutations caught.
  - Round 4 on the round-3 changes: reject, narrowly. Plist leaf memory was unbounded (a 1 MB
    file peaked at 2,421 MB) and one long key path stopped the whole walk. Fixed by skipping
    only the branch whose key path or depth is over the limit, before its text is built: 107
    tests and 65 of 65 mutations caught.
  - Round 5 on the round-4 changes: reject, narrowly. Skipped branches let shared dictionaries
    be reworked on every visit (129 s for a 1 MB file, a round-4 regression), and `report` read a
    result before its hash matched. Fixed by converting and sorting a dictionary's keys once per
    run and by one reader that hashes before loading: 115 tests and 73 of 73 mutations caught.
  - Round 6, a narrow review of the round-5 changes: approve with fixes. The key memo kept a
    copy of a shared key's text for each dictionary (a 340 KB file peaked at 1.6 GB, a round-5
    regression). Fixed by keeping the text of a `bytes` key once per key object; three Low
    findings fixed (a missing test, reads that could block on a FIFO, a quadratic listing).
  - Round 7, a narrow review of the round-6 changes: approve with fixes. Only `bytes` keys
    are cached, and the memory claims were corrected (KI-025). A follow-up check found that my
    removal of the per-dictionary memo made long two-byte keys re-sort on every visit (18 s
    against 0.26 s); the memo was restored with a test. 122 tests and 78 of 78 mutations caught.
- Phase report in Arabic: `GENESIS_REVIEW.ar.md`.

## 2026-12-02 — Public branch prepared

- Owner decision: the strategy and IP documents stay private, and the original branch is kept
  unchanged and is not pushed. A backup bundle of it was sent to the owner.
- `claude/fia-public` starts from the last public commit and holds the Genesis code, tests and
  public documentation in one publication commit, without the private documents.
- `docs/governance/PUBLIC_SCOPE.md`, `scripts/public_scope_check.py` and
  `tests/test_public_scope.py` define and guard what may be published.
- `docs/memory/LOCAL_VALIDATION_QUEUE.md` lists the work that needs the owner's machine or a
  real device. Cloud work continues on synthetic data.

## 2026-12-02 — Phase 0.2 Mobile Foundation, first steps

- Engine protocol v2 (`fia.engine/2`): validated manifest, registered diagnostic codes, timeout,
  cancellation and partial-result policies enforced by the runner. Built-in engines stay on v1;
  cases written before v2 still report and verify (`d7c6aa7`).
- Time budget (KI-003 closed): the SQLite engine (0.1.5) interrupts SQLite at the run's
  deadline and the plist engine (0.2.6) stops its walk; both keep what they read.
- Found and fixed KI-026: a column named `rowid` hid SQLite's real row id, giving two rows the
  same locator and artifact ID.
- `scripts/benchmark_engines.py` measures both engines on ASCII, accented Latin, CJK, Arabic and
  emoji text. KI-025 reviewed: no limit raised; the recommended fix is the process runner the
  adapters need.
- CI is triggered on every push but GitHub does not start the jobs (account billing lock,
  KI-010). Windows remains untested.
- First adapter: iLEAPP `accountData` (`fia.adapter.ileapp.account_data` 0.1.0) on the pinned
  release `v2026.5.0` (`93393a6`), with a tool-agnostic runtime (`fia/engines/external.py`,
  ADR-0008) and `analyze --tools`. 26 tests against a stand-in, 30 of 30 mutations caught, and a
  contained real run (no network, user `nobody`) whose output matched the stand-in. Remaining
  risks: KI-027 (Windows process tree), KI-028 (no operating-system sandbox), KI-029 (pin check
  reads metadata only). ALEAPP assessed and planned only (`docs/architecture/ALEAPP_ADAPTER_PLAN.md`).
- Two independent AI reviews (adapter; static Windows behaviour), recorded in `TEST_RESULTS.md`.
  Adapter 0.2.0 and the runtime fix the High findings: a cleanup failure no longer loses the
  result or follows links (`tool.workspace_left`), and a Windows junction is refused as a link
  and checked by its real path before `add` or `report` writes. Also fixed: tool-controlled
  files read without following links or hanging, child processes stopped after a normal exit,
  values cut in SQL, `-X utf8`, a batch interpreter refused, `verify` warning instead of
  aborting. Tracked, not fixed: KI-031 to KI-036 (Windows file replacement, case-only renames,
  read-only attributes, temporary read failures, path-text comparison, run-specific output
  hashes). 207 tests on Python 3.11 and 3.13 and as `nobody`; of 36 mutations, 35 caught and
  one not observable on Linux; contained real runs as root and as `nobody` on a read-only
  checkout both `ok`.
