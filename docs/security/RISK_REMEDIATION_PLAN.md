# Risk Remediation Plan

Plan for the known issues the owner's Phase 0.2 directive (§04) lists. Facts and evidence for
each issue stay in `docs/memory/KNOWN_ISSUES.md`; this file says how each one is to be closed and
how closing it is proven. An item is closed only with a commit and a test, recorded in
`TEST_RESULTS.md`.

## Severity

| Severity | Meaning in FIA |
|---|---|
| Critical | Evidence is altered, or a wrong result is accepted as valid, with no signal to the examiner |
| High | A gap an opposing expert could use against the integrity, origin or authority of results, which FIA cannot detect or prove today |
| Medium | A run fails, is incomplete or uses unbounded resources, and FIA reports it or the examiner can see it |
| Low | An inconvenience or a narrow case with a documented workaround |

No open issue is Critical. Order of work: KI-001 (with KI-009, KI-023, KI-024 that build on it),
KI-010 (with KI-017 and KI-014, which need Windows), then the per-process resource caps (KI-025,
KI-021, also KI-028), then the rest.

| ID | Severity | Target |
|---|---|---|
| KI-001 | High | Next milestone, after the owner decides on ADR-0009 |
| KI-009 | High | Next milestone, with KI-001 |
| KI-010 | High | 0.2, blocked on the owner (GitHub billing) |
| KI-017 | Medium | 0.2, needs Windows CI or LV-003 |
| KI-025 | Medium | Next milestone (process caps) |
| KI-021 | Medium | Next milestone (process caps) |
| KI-016 | Medium | Next milestone |
| KI-002 | Medium | 0.2, owner action (LV-001) |
| KI-003 | Closed | Closed in SQLite engine 0.1.5 |
| KI-014 | Low | 0.2, with LV-003 |
| KI-020 | Low | Next milestone |
| KI-023 | Low | With KI-001 |
| KI-024 | Low | 0.2 |
| KI-018 | Low | Next milestone |
| KI-022 | Low | Next milestone |

## KI-001 Unsigned custody log

| | |
|---|---|
| Severity | High |
| Root cause | The log is a SHA-256 hash chain. A chain proves order relative to its head, not who wrote it; the standard library has no asymmetric signatures |
| Impact | Anyone with write access can rebuild the chain; truncation of events without files is caught only with `verify --expected-head` |
| Mitigation | ADR-0009 (proposed): Ed25519 signatures per event with PyCA `cryptography` as an optional pinned extra, signed checkpoints copied outside the case, optional RFC 3161 time stamps, a lab-kept trusted key list, rotation and revocation rules, offline verification and a published signature specification |
| Tests | RFC 8032 vectors; round trip; changed event; moved signature; deleted signature file on a signing-required case; unknown, expired and revoked keys; rotation missing a signature; truncation and rebuilding after a copied-out checkpoint; unsigned cases unchanged; older FIA on a signed case; verification with the network removed; Linux and Windows |
| Acceptance | All tests pass on both platforms; a third party verifies an exported case with only the specification, the public keys and a standard Ed25519 library; the dependency is reviewed and in the registry |
| Target | Next milestone, after the owner's decision on ADR-0009 |
| Remaining risk | A stolen private key signs anything until revoked; signing proves the key, not the examiner's authority (KI-009) |

## KI-009 Self-declared authorization and identity

| | |
|---|---|
| Severity | High |
| Root cause | The authorization record and the examiner name are typed by the examiner; nothing binds them to an authority or a person |
| Impact | FIA records but cannot prove authority to process the evidence |
| Mitigation | Examiner identity = the signing key in the lab's trusted key list (ADR-0009). Authorization records signed by the authorizing party's key (or a scanned warrant whose SHA-256 is signed by the lab), bound to the case at creation |
| Tests | A case with an authorization signed by a trusted key passes; an unsigned, wrongly signed, expired or out-of-scope authorization is refused or flagged; the binding survives export |
| Acceptance | `verify` reports who authorized the case and with which key, and fails a forged record |
| Target | Next milestone, with KI-001 |
| Remaining risk | FIA cannot check that the authorizing party is legally entitled to authorize; that stays a human and legal check (gate G5) |

## KI-010 Windows not tested by CI

| | |
|---|---|
| Severity | High |
| Root cause | GitHub does not start any job on the account (billing lock); the workflow itself is in place |
| Impact | Windows behaviour (no `O_NOFOLLOW`, junctions, UNC, locking, long paths, process stopping) is unproven; gate G1 is not met |
| Mitigation | The owner clears the lock; the next push runs the Ubuntu and Windows matrix on Python 3.11 and 3.13. Meanwhile a static review of Windows behaviour is recorded, and LV-003 and LV-010 run locally |
| Tests | The full suite on `windows-latest`, both Pythons; the adapter tests (KI-027 test is skipped there by design and listed) |
| Acceptance | Green Windows jobs on the branch; every Windows difference recorded with its fix, none fixed by weakening a protection |
| Target | 0.2 |
| Remaining risk | CI runners are not examiners' machines (antivirus, OneDrive, policies); LV-003 covers that |

## KI-017 Windows link and junction checks

| | |
|---|---|
| Severity | Medium |
| Root cause | Windows has no `O_NOFOLLOW`, and `Path.is_symlink()` does not report directory junctions |
| Impact | A narrow race: a link swapped in after the source check is opened; a folder swapped for a junction during a failed acquisition's cleanup could lose FIA-named files in the junction's target. Needs concurrent local write access. (The Windows review found a worse form, a junction planted in advance under `reports/` or `evidence/`, which made `report` and `add` write into another case. Fixed 2026-12-02: `load_case` refuses name-surrogate reparse points and checks real paths, and `report` checks its paths before writing; tests in `JunctionTest`, the real-junction one Windows-only) |
| Mitigation | On Windows, after opening, compare `os.fstat` of the handle with the `os.lstat` taken before (device and file index), and refuse reparse points through `st_file_attributes` and `st_reparse_tag` (standard library). Use `os.path.isjunction` (Python 3.12+) or the reparse tag on 3.11 before cleanup |
| Tests | Windows-only tests creating a symlink (where permitted) and a junction (`mklink /J` or `_winapi.CreateJunction`) at each checked point |
| Acceptance | The tests pass on Windows CI; POSIX behaviour unchanged |
| Target | 0.2, needs Windows CI or LV-003 |
| Remaining risk | Administrators can still change files; read-only is a guard, not a boundary (T2) |

## KI-025 Plist memory grows with file size

| | |
|---|---|
| Severity | Medium |
| Root cause | `plistlib.load` parses the whole file in memory and cannot see the deadline |
| Impact | A crafted 63 MiB plist peaked at 894 MiB; realistic files are far smaller |
| Mitigation | Run built-in engines in a child process with an operating-system memory and time cap, reusing the adapter runner: POSIX `resource.setrlimit` set in the child, Windows Job Object limits. Keep the 64 MiB limit until then; raising it is not a fix |
| Tests | A crafted plist over the cap ends as `error` with a limit code, the parent unharmed; normal plists unchanged; the cap measured on Linux and Windows |
| Acceptance | Peak memory per engine bounded by the configured cap on both platforms (LV-005 on 16 GB) |
| Target | Next milestone |
| Remaining risk | A cap turns an oversized file into an error with no data; the examiner must raise it deliberately (KI-020) |

## KI-021 SQLite reads a whole cell into memory

| | |
|---|---|
| Severity | Medium |
| Root cause | SQLite materialises a cell before FIA's `substr` cut returns |
| Impact | Memory grows with the largest cell (a 128 MiB cell used about 146 MiB) |
| Mitigation | The same per-process memory cap as KI-025. Where the table is a rowid table, read large cells with `sqlite3.Blob` incremental I/O |
| Tests | A 128 MiB cell under the cap: `partial` with the cut value or `error` with a limit code, never a crash of the parent |
| Acceptance | Peak memory bounded by the cap; results unchanged for normal databases |
| Target | Next milestone |
| Remaining risk | `WITHOUT ROWID` tables cannot use `Blob`; they rely on the cap |

## KI-016 Registry and custody out of step after a crash

| | |
|---|---|
| Severity | Medium |
| Root cause | Acquisition writes the registry and then appends `evidence.acquired`; a crash between them leaves one without the other |
| Impact | `verify` fails; nothing is lost; the examiner must review |
| Mitigation | Append `evidence.acquisition_started` (with the planned evidence ID and source hash) before writing; on the next writing command, an unmatched start is reported and resolved by an explicit, recorded `recover` step |
| Tests | Crash injected at each step (before copy, after copy, after registry, after custody); each ends in a state `verify` explains and `recover` resolves with a custody event |
| Acceptance | No crash point leaves an unexplained difference |
| Target | Next milestone |
| Remaining risk | A crash in the middle of an append can still leave a torn last line, which `verify` already reports |

## KI-002 Owner's machine not audited

| | |
|---|---|
| Severity | Medium |
| Root cause | The cloud session cannot reach the owner's machine |
| Impact | Hardware, Windows version, GPU and tool assumptions are unverified |
| Mitigation | The owner runs `python scripts/environment_audit.py` (LV-001) and shares the JSON |
| Tests | The audit's own tests (already in the suite) |
| Acceptance | The JSON is recorded (redacted) and assumptions are checked against it |
| Target | 0.2, owner action |
| Remaining risk | One machine is one data point |

## KI-003 SQLite query time limit (closed)

| | |
|---|---|
| Severity | Closed (was Medium) |
| Root cause | No time limit on a single SQLite query |
| Impact | A crafted database could hang analysis |
| Mitigation | Done in SQLite engine 0.1.5: progress handler interrupts SQLite at the run's deadline |
| Tests | `tests/test_fia_time_budget.py`, mutation-checked |
| Acceptance | Met (`TEST_RESULTS.md`, phase 0.2) |
| Target | Closed |
| Remaining risk | Reading one huge cell is a single SQLite step and is not interrupted (KI-021) |

## KI-014 SQLite cannot open a working copy on a UNC path

| | |
|---|---|
| Severity | Low |
| Root cause | `Path.as_uri()` turns a UNC path into `file://server/share/...`. SQLite's URI rules (sqlite.org/uri.html) accept only an empty or `localhost` authority; any other is an error unless SQLite was built with `SQLITE_ALLOW_URI_AUTHORITY`, which Python's bundled SQLite cannot be assumed to be |
| Impact | SQLite evidence in a case on a network share gives `error` (handled) |
| Mitigation | Also strip a `\\?\` prefix, which `as_uri()` turns into `file://%3F/...`, and check a mapped drive, which may resolve to its UNC path (Windows review W-M4). Test on Windows whether an empty-authority URI whose path keeps the UNC prefix (`file:////server/share/...`) opens read-only; it is not described in SQLite's documentation, so it is adopted only if it works on the Python builds FIA supports. Otherwise refuse a network case directory at `init` with a clear message. Opening without a URI is not an option: it loses `mode=ro&immutable=1` |
| Tests | Windows test on a local admin share (`\\localhost\C$\...`) when available; unit test of the URI builder on every platform |
| Acceptance | SQLite evidence on a UNC case path analyses, or the case is refused up front |
| Target | 0.2, with LV-003 |
| Remaining risk | Network shares add locking and caching behaviour FIA does not control; local disks stay the recommendation |

## KI-020 Limits not configurable from the command line

| | |
|---|---|
| Severity | Low |
| Root cause | `Limits` is set in code only |
| Impact | Large evidence gives `partial` results with a warning |
| Mitigation | `analyze --limit name=value`, each with a reviewed upper bound, recorded in the result's `limits` and in the `analysis.completed` custody event |
| Tests | Valid, out-of-range, unknown and malformed values; the recorded limits match those used |
| Acceptance | An examiner can raise a limit within its bound and the record shows it |
| Target | Next milestone |
| Remaining risk | Higher limits mean more memory and time; the caps of KI-025 bound them |

## KI-023 Large files read by `report` and `verify`

| | |
|---|---|
| Severity | Low |
| Root cause | A file whose hash matches its custody record is loaded at its own size |
| Impact | Someone who can rebuild the chain (KI-001) can make the commands use a lot of memory |
| Mitigation | Signed custody (KI-001) removes the precondition; also record each file's size in its custody event and refuse a file larger than a stated bound |
| Tests | An oversized file with a matching hash is refused before loading on a signed case |
| Acceptance | Memory bounded by the stated bound |
| Target | With KI-001 |
| Remaining risk | Old cases without signatures keep today's behaviour |

## KI-024 Malformed custody events stop commands

| | |
|---|---|
| Severity | Low |
| Root cause | `verify` and `report` read event fields without checking their types |
| Impact | A rebuilt chain with a malformed event stops the command (exit 2) instead of failing a check |
| Mitigation | Validate each event against a per-action schema (required fields and types) when the log is read; a bad event becomes a failed `custody.chain` check |
| Tests | One malformed event per action and field, each giving a failed check, never exit 2 |
| Acceptance | No event content stops `verify` or `report` with an exception |
| Target | 0.2 |
| Remaining risk | None beyond KI-001 |

## KI-018 `verify` takes no lock

| | |
|---|---|
| Severity | Low |
| Root cause | Taking the lock would write to the case, and `verify` is read-only |
| Impact | Verifying during `analyze` or `report` can fail spuriously; it warns when `case.lock` is present |
| Mitigation | Read the custody head and the lock state before and after verifying; if either changed, report the run as inconclusive instead of failed |
| Tests | A simulated concurrent append during verification gives "inconclusive", not "fail" |
| Acceptance | No spurious failure while another command writes |
| Target | Next milestone |
| Remaining risk | The examiner must still re-run after the other command |

## KI-022 Non-UTF-8 source paths refused

| | |
|---|---|
| Severity | Low |
| Root cause | The registry stores paths as JSON text |
| Impact | Such a source must be copied to a UTF-8 path first and the original path noted by hand |
| Mitigation | Record the raw bytes (`os.fsencode`) as base64 next to a display form |
| Tests | A Linux source with invalid UTF-8 bytes is acquired and its recorded raw path round-trips |
| Acceptance | The original path is recorded exactly |
| Target | Next milestone |
| Remaining risk | None known |

## Also tracked

KI-027 (Windows process tree), KI-028 (no operating-system sandbox for external tools), KI-029
(pin check reads metadata only), KI-030 (adapter workspace outside the case) and KI-031 (the
tool's output is not kept) came with the iLEAPP adapter (ADR-0008). KI-028 shares the process caps
planned for KI-025 and KI-021. KI-032 to KI-036 came from the Windows static review of 2026-12-02
(Medium: KI-032 report replace on Windows, KI-033 case-only rename; Low: KI-034 to KI-036); they
need a Windows machine or the Windows CI runner and are checked by LV-011.
