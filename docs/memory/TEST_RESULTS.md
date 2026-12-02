# Test Results

Record each run with its command, environment, counts and outcome. Never edit past entries.

Commit IDs in entries dated before publication (`78c65ea`, `b315683`, `9413c94`, `2faaf6e`,
`12296ef`) belong to the first development history, which is kept privately. The public history
starts at the publication commit (`docs/governance/PUBLIC_SCOPE.md`).

## 2026-12-02 — Baseline before Genesis (commit `dcc98a6`)

Command: `python -B -m unittest discover -s tests -v`

| Python | Result |
|---|---|
| 3.11.18 | 6 tests, OK |
| 3.13.18 | 6 tests, OK |

## 2026-12-02 — Genesis Phase Zero, first commit

Environment: cloud container, Linux x86_64. Command:
`python3.11 -B -m unittest discover -s tests` and the same with `python3.13`.

| Python | Result |
|---|---|
| 3.11.18 | 44 tests, OK |
| 3.13.18 | 44 tests, OK |
| 3.11.18 as an unprivileged user (`runuser -u nobody`, copy of the tree) | 43 tests, OK (before the environment-audit test was added) |

Breakdown: 6 original `evidence_integrity` tests (unchanged), 4 vertical-slice and CLI tests,
16 tampering, authorization, input and path tests, 17 engine tests (corrupt, unsupported, limits,
fuzz, special values, engine crash boundary), 1 environment-audit leak test.

Other checks:
- README FIA commands run verbatim in a temporary directory: `verify` returned `verified: true`
  with 11 checks.
- `python evidence_integrity.py verify` accepts FIA working copies and manifests (`Match`, exit 0).
- Secret and personal-data grep over all new files (key patterns, emails, phone numbers,
  absolute home paths): no matches.
- Bug found by the tests and fixed: `init_case` created the case folder before validating the
  title and examiner, leaving an empty folder behind.

Not run: Windows CI (nothing pushed, KI-010); the owner's Dell (KI-002).

## Independent review

Pending at the time of the first commit; results are appended below when the review completes.

## 2026-12-02 — First independent review (separate review agent, read-only)

Verdict: **reject as committed; approve with fixes once H1–H5 are fixed.** Findings, each checked
against the code before fixing:

| ID | Finding |
|---|---|
| H1 | Registry entries were not validated: a crafted `evidence_id` (`../../../x`) made analysis write outside the case. `CaseLayout.relative` checked containment by text only. |
| H2 | The plist node limit counted leaves only: a ~343-byte binary plist with shared references (a DAG) made analysis run without end. |
| H3 | Engine output JSON cannot hold (SQLite BLOB, infinity) crashed the whole run outside the engine boundary; invalid UTF-8 failed the engine with a message that could quote cell text. |
| H4 | Truncating the custody log went unnoticed; a deleted log let `add` start a new chain; unrecorded result/report files and a report head inconsistent with the chain were not flagged. |
| H5 | `case.json` was not bound to custody: an edited scope or expiry was accepted. |
| M1 | The chain was checked only at append time, after files were written. |
| M2 | Deep JSON nesting gave a traceback; console encoding errors could crash; unexpected exceptions printed tracebacks. |
| M3 | `report` did not re-hash working copies. |
| M4 | Plist key paths joined with `/` collided (`{"a/b"}` vs `{"a": {"b"}}`). |
| M5 | SQLite cannot open UNC paths on Windows (documented as KI-014). |
| M6 | The environment audit kept a tool's first line even on failure, without redacting the home path or user name. |
| Low | Missing working copy not logged; wrong `case.file` failure text; no link/FIFO protection or byte cap when hashing; registry type/path not compared with custody; expired authorization accepted at `init`; aborted acquisitions not logged; bidi overrides, DEL and C1 controls accepted in labels. |

It also found that the previous entry's breakdown was wrong: the 44 tests were 6 original,
4 vertical-slice/CLI, 21 integrity/input and 12 engine tests, plus 1 audit test (not 16 and 17).

## 2026-12-02 — After fixing the review findings

Environment: cloud container, Linux x86_64. Command:
`python3.11 -B -m unittest discover -s tests` and the same with `python3.13`.

| Run | Result |
|---|---|
| Python 3.11.18 | 72 tests, OK |
| Python 3.13.18 | 72 tests, OK |
| Python 3.11.18 as `nobody` (copy of the tree; root bypasses file permissions) | 72 tests, OK |

New: 27 regression tests in `tests/test_fia_regressions.py` (one class per finding) and a
fake-tool test for the environment audit. One existing assertion changed on purpose: a node limit
of 10 now yields 9 values, because the list itself counts as a node (the H2 fix).

Mutation check (does each test actually guard its fix?): each fix was reverted on its own in a
scratch copy and the guarding test was run. 22 of 22 reverted fixes were caught; reverting H2
reproduced the hang (stopped by the 90-second timeout). A first run caught 21 of 22: the M2
console test checked stderr, which Python already escapes, so it passed without the fix. It now
checks stdout and is caught.

Other checks:
- CLI vertical slice from the README in a temporary directory: `verify` passed 13 checks. After
  deleting the last custody line, `verify --expected-head <recorded head>` failed
  `custody.expected_head` and `case.unrecorded_files` (exit 1).
- Secret and personal-data grep over the diff and the new test file: no matches.

Not run: Windows (nothing pushed, KI-010); the owner's machine (KI-002).

## 2026-12-02 — Second review of the fixes (separate review agent, read-only, on `b315683`)

Verdict: **approve with fixes.** The reviewer confirmed H1, H3, H4 (with its documented limit),
H5, M1–M5 and most low-severity fixes as fixed, and confirmed backward compatibility with a case
built by the earlier code. Its open findings, each reproduced or checked against the code before
fixing:

| ID | Finding | Fix |
|---|---|---|
| N1 (High) | SQLite's `substr` and `length` stop at a NUL in TEXT, so the bounded SELECT silently dropped the rest of a value, with no warning | TEXT is read and measured as bytes (`CAST AS BLOB`) and decoded in the database's encoding; a character split at the cut is left out |
| H2 (partial) | No output budget: a 4,232-byte plist (one 4 KiB value reached through 18 levels of shared lists) gave a 633 MB result and 2.6 GB of memory | `max_output_chars` across a run, smaller default limits, and a 64 MiB cap on a result at the analysis boundary |
| N2 (Medium) | `.DS_Store` or a temp file from an interrupted write failed `verify` with no way to recover | Desktop metadata and temporary-file names are a warning listing the files; any other file still fails |
| N3 (Low) | A result path that was a link: custody recorded the link's target, the write went to the link | Case paths that pass through a link or `..` are refused |
| N4 (Low) | A case created before the stricter label rules (DEL in the authorization reference) could not be opened, even by `verify` | Stored references are read leniently; only new input is checked strictly |
| N5 (Low) | Integrity checks ran before the lock; `verify` takes no lock; `O_NOFOLLOW` was moot on resolved paths | Checks run under the lock; `verify` warns when `case.lock` exists (KI-018); link refusal covers the resolved-path point |
| M6 (partial) | On Windows, `shutil.which` searches the current directory first; redaction was case-sensitive | The audit searches absolute PATH entries only (PATHEXT on Windows); redaction ignores case. Names under 3 characters stay unredacted (KI-019) |
| Low (partial) | Aborted acquisitions were not logged when the first hash failed, a leftover folder existed, or the manifest or registry write failed | One `try` from the first read to the registry write: the folder this run created is removed and the abort is logged |
| Weak tests | The large-cell test used only a BLOB and would pass if cut in Python; the H2 test did not check output size | A `tracemalloc` test shows a 32 MiB BLOB cell is cut before it reaches Python (peak under 4 MiB); NUL tests in UTF-8, UTF-16le and UTF-16be; output-size tests. (Corrected: this entry first said TEXT; the third review found the test used a BLOB only. A TEXT case was added in round 3.) |

## 2026-12-02 — After fixing the second review's findings

Environment: cloud container, Linux x86_64. Command: `python3.11 -B -m unittest discover -s tests`
(run from the repository root) and the same with `python3.13`.

| Run | Result |
|---|---|
| Python 3.11.18 | 85 tests, OK |
| Python 3.13.18 | 85 tests, OK |
| Python 3.11.18 as `nobody` (copy of the tree) | 85 tests, OK |

New: 13 tests. `ReReviewSqliteTextTest` (2), `ReReviewOutputBudgetTest` (2),
`ReReviewVerifierPolicyTest` (4), `ReReviewAbortLoggingTest` (3), the memory test in
`H3UnusualValuesTest` (1) and an audit test for tools in the current directory (1). The BLOB-only
large-cell test was renamed to `test_large_blob_is_cut_and_reported` to say what it proves, and the
audit's fake-tool test now uses an upper-case home path to cover case-insensitive redaction.

Mutation check over both review rounds: 37 fixes reverted one at a time in a scratch copy.
- First run: 34 of 37 caught. Two misses were patterns that no longer matched moved code (H5 and
  the analysis boundary); after correcting the patterns, both reverts were caught. The third
  miss was real: reverting the invalid-UTF-8 handling went unnoticed because the old
  `text_factory` was no longer reached (text now arrives as bytes). That dead code was removed,
  and the mutation now reverts the decode handler in `_read_cell`.
- Final run: **37 of 37 caught.**

Backward compatibility: a case built by `78c65ea` (init, add both samples, analyze, report) passes
the new `verify`; new `analyze`, `report` and `verify` on it also pass (exit 0).

Not run: Windows (nothing pushed, KI-010); the owner's machine (KI-002).

## 2026-12-02 — Third review (separate review agent, read-only, on the round-2 changes)

Verdict: **reject.** Confirmed fixed: N3, N4, N5, M6 (minor leftovers below). Each finding below
was checked against the code before fixing; two of them (empty cells, uncounted key paths) I had
also found in my own measurements while the review ran.

| ID | Finding | Fix |
|---|---|---|
| R3-1 (High) | An empty TEXT or BLOB cell crashed the SQLite engine (SQLite's `substr` returns NULL for a zero-length BLOB), so one empty string lost all output. A regression from N1 | NULL is read as an empty value |
| R3-2 (High) | `report.json` combines all results; two legitimate 35 MiB results gave a 70.8 MiB report, and `verify` raised a false tamper alarm with a misleading message | `verify` parses the report only after its hash matches custody, with the file's own size as the limit; otherwise the dependent checks say "not checked" |
| H2 (High, still open) | Key paths were not counted: a 4,278-byte plist used 4.9 GB of memory | The output budget is now in result-file bytes (`max_output_bytes`, 48 MiB). `stored_size` measures each artifact, timeline event and warning exactly as stored, and both engines charge it before keeping the item |
| R3-3 (Medium) | Defaults did not keep results under 64 MiB: JSON escapes (6 bytes per control character), the uncounted raw `sent_at`, emoji. A crafted database could suppress all extraction | Same byte budget: every stored byte counts, so results stay under the limit by construction and end as `partial`, not `error` |
| R3-4 (Medium) | One 7 MiB plist thumbnail stopped the run after 1 of 2,002 values | Plist binary values are cut to `max_text_chars` bytes with a warning, like SQLite BLOBs |
| R3-5 (Medium) | Cleanup after a failed acquisition followed links: a folder swapped for a link lost every file in the target; a planted link changed an outside file's mode | Cleanup removes only the files the run creates, by name; refuses a folder that is a link; leaves anything not a regular file in place; changes permissions only on Windows |
| R3-6 (Low) | The leftover rule hid forged names (`.report.json.FORGED.tmp`), links and `.working_copy.partial` anywhere | Only `tempfile` names for files FIA writes in that folder, `.working_copy.partial` in `evidence/<id>/`, `._X` when X exists, desktop metadata; links always fail |
| R3-7 (Low) | An invalid byte past the cut could mark valid kept text undecodable; the text encoding was not recorded | Only invalid bytes among the kept characters count; `text_encoding` is recorded in the stats |
| R3-8 (Low) | `verify` exited 2 on a linked result instead of reporting a failed check | Refused paths become failed checks |
| R3-9 (Low) | `results/../results/x.json` was accepted although the docstring said `..` was refused | Any `..` part is refused |
| Abort logging | A non-UTF-8 source name hid the real error behind "unexpected UnicodeEncodeError"; logging only caught two error types | Such paths are refused before anything is read (KI-022); a logging failure becomes a note and never replaces the original error |
| Weak test | `test_huge_cell_never_enters_memory` overclaimed: it used a BLOB, and SQLite itself still loads the whole cell | Renamed `test_huge_cell_is_cut_before_python`, TEXT case added; SQLite's own memory documented (KI-021) |

Not changed: quoted PATH entries are skipped by the audit (as `shutil.which` does); on Python 3.11
a root-relative Windows entry such as `\tools` counts as absolute (drive root, not the current
directory). KI-016 now also covers a failed custody append after the registry write.

## 2026-12-02 — After fixing the third review's findings

Environment: cloud container, Linux x86_64. Command: `python3.11 -B -m unittest discover -s tests`
from the repository root, and the same with `python3.13`.

| Run | Result |
|---|---|
| Python 3.11.18 | 98 tests, OK (about 7.5 s) |
| Python 3.13.18 | 98 tests, OK |
| Python 3.11.18 as `nobody` (copy of the tree) | 98 tests, OK |

New: 13 tests (`ThirdReviewEngineTest` 5, `ThirdReviewCaseTest` 8), a TEXT case in the renamed
memory test, and two stronger assertions (a real `tempfile` name in the leftover test; a planted
link left in place after cleanup).

Mutation check over all three rounds: **54 of 54 reverted fixes caught.**
- First run: 53 of 55. One miss showed dead code: the new valid-prefix fallback already handles a
  character split at the cut, so the incremental decoder was removed and that mutation now
  targets the fallback.
- The other miss is excluded and stated here. Allowing `chmod` on POSIX during cleanup cannot be
  caught without a race, because a planted link is refused before `chmod` is reached.

Measurements with the default limits (result file size, from `analysis._run_engine`). "Before"
is the round-2 code; values marked (R) are the third reviewer's runs, the others are mine.

| Input | Before | After |
|---|---|---|
| 75 KB plist, 60 nested 1,000-character keys, 2,000 values | 228 MB of JSON | 49.9 MB, `partial`, peak memory 26 MB |
| 1 MB plist, 10,000-character keys, 49,000 values | not run (memory) | 49.9 MB, `partial`, peak memory 30 MB |
| Plist with empty keys 63 deep, 49,000 values | over 64 MiB, `error` | 48.0 MiB, `partial` |
| Plist with 49,999 dates | 62.8 MiB | 47.9 MiB, `partial` |
| SQLite with control-character text (R: an 8.7 MiB database; mine: 4,000 rows) | `error`, no artifacts (R) | 48.0 MiB, `partial`, 3,614 of 4,000 rows |
| SQLite, 20,000 rows with empty text | `error` (crash) | 25.2 MiB, `ok` |
| Plist with a 7 MiB thumbnail and about 2,000 values | 1 of 2,002 kept (R) | all 2,001 kept, thumbnail cut with a warning |

The slowest of these took 10.5 s (about twice the time before, because each item is encoded once
for the budget and once in the result).

Backward compatibility: cases built by `78c65ea` and by `b315683` pass the new `verify`, then
new `analyze`, `report` and `verify` (exit 0, no failed or warning checks). README demo: 13 of 13
checks pass; after deleting the last custody line, `verify --expected-head` fails
`custody.expected_head` and `case.unrecorded_files` (exit 1).

Not run: Windows (nothing pushed, KI-010); the owner's machine (KI-002).

## 2026-12-02 — Fourth review (separate review agent, read-only, on the round-3 changes)

Verdict: **reject, narrowly.** Nine of the eleven earlier findings confirmed fixed; output budget
and one-value cutting only partly (below). The reviewer confirmed that cases built by `78c65ea` and
`b315683` still verify, and that a real 95.9 MiB `report.json` (two 47.97 MiB results) verifies.
Each finding below was reproduced before fixing.

| ID | Finding | Fix |
|---|---|---|
| R4-1 (High) | Plist leaf memory was unbounded: `_leaf` built the key path, locator, `stable_id` and the JSON for `stored_size` before the budget check. A binary plist can store one long key once and use it at 63 levels: a 262 KB file peaked at 619 MB, a 1 MB file at 2,421 MB (mine: 250 KB, 591 MB) | The walk tracks the displayed key path's length. A branch whose key path would exceed `max_text_chars`, or that is nested deeper than `max_plist_depth`, is skipped before any of its text is built, counted as a node, and reported in one warning. Keys are never cut, so the locator stays exact |
| R4-2 (Medium) | One long key path stopped the whole walk: `z_last`, sorted after it, was lost | Same change: only that branch is skipped; its siblings are read. The depth limit works the same way |
| R4-3 (Low) | A result file over 64 MiB whose hash matches made `verify` exit 2 instead of failing a check; `78c65ea` and `b315683` had no output limit | `verify` and `report` read a hash-matching result at its own size; a read failure is a failed check in `verify`. `report` parses the bytes it has just hashed instead of reading the file again |
| R4-4 (Low) | With forged custody, `verify` reads a hash-matching `report.json` of any size (400 MiB peaked at 1.6 GB) | Documented as KI-023 (needs signed custody, KI-001) |
| R4-5 (Low) | `_UndecodableText(value[:chars])` cut by bytes and could leave out the invalid byte | An undecodable value keeps all the bytes read for it (at most four per character kept) |
| R4-6 (Low) | `evidence/._<id>` (metadata for a folder) and `Desktop.ini` failed verification | `._<name>` is accepted when a file or folder `<name>` exists (not `._`, `._.` or `._..`); desktop metadata names are compared case-insensitively |
| R4-7 (Low) | Limits cannot be changed from the CLI | Already KI-020; numbers added |
| Note | A Windows junction would pass `is_symlink()` in the cleanup's folder check (inference) | Added to KI-017; not testable here (KI-010) |
| Weak tests | Nothing tested per-leaf memory or multibyte undecodable text | Both added (`FourthReviewEngineTest`) |

Process note: the reviewer's `cd` in a background command created `analyze_k.sh` and a synthetic
`exp6/case` in the repository root. The reviewer deleted both; I confirmed with `git status`
that only the intended files had changed.

## 2026-12-02 — After fixing the fourth review's findings

Environment: cloud container, Linux x86_64. Command: `python3.11 -B -m unittest discover -s tests`
from the repository root, and the same with `python3.13`.

| Run | Result |
|---|---|
| Python 3.11.18 | 107 tests, OK (about 7.4 s) |
| Python 3.13.18 | 107 tests, OK |
| Python 3.11.18 as `nobody` (full copy of the tree) | 107 tests, OK |

New: 9 tests (`FourthReviewEngineTest` 5, `FourthReviewCaseTest` 4). The memory test uses
`tracemalloc`: the round-3 engine peaks at 31.6 MB on it, against a 4 MB limit. One expected value
changed: `X'68FF656C6C6F'` with three characters kept now stores all 6 bytes (`aP9lbGxv`), since
they fit in the bytes read.

Mutation check over all four rounds: **65 of 65 reverted fixes caught** (11 new). Two older
patterns were updated to the new code (H2, R3-appledouble).

Measurements with the default limits:

| Input | Before (round 3) | After |
|---|---|---|
| 250 KB plist, a 250,000-character control-character key at 63 levels | peak 591 MB, `z_last` lost | peak 19 MB, `partial`, `a_first` and `z_last` kept |
| 1 MB plist, same shape | 2,421 MB (R) | peak 21 MB, same result |
| 442 KB plist, key path of 64,011 characters (just under the bound) above 49,000 values | not run | 65 values, 47.7 MiB, `partial`, peak 127 MB |
| Round-3 worst cases (empty keys 63 deep; 49,999 dates; 49,999 short strings) | 48.0 / 47.9 / 28.2 MiB | unchanged |

Timing is not stable in this container. In one process on the same input (empty keys 63 deep,
49,000 values), the full engine run took 6.1–6.6 s with the new code and 15.7 s with the round-3
code, with identical output. The round-3 measurement script gave 14.5–14.8 s and 11.6–13.0 s.
I do not claim a speed-up; no run took longer than about 16 s.

Backward compatibility: cases built by `78c65ea` and `b315683` pass the new `verify`, then new
`analyze`, `report` and `verify` (exit 0, no failed or warning checks). README demo: 13 of 13
checks pass; after deleting the last custody line, `verify --expected-head` fails
`custody.expected_head` and `case.unrecorded_files` (exit 1).

Not run: Windows (nothing pushed, KI-010); the owner's machine (KI-002).

## 2026-12-02 — Fifth review (separate review agent, read-only, on the round-4 changes)

Verdict: **reject, narrowly.** The five round-4 fixes were confirmed correct. The reviewer checked
the key-path arithmetic on 18,031 nodes of random plists. On 300 random plists under the bounds,
artifact IDs, locators, order and warnings were identical to engine 0.2.2. Undecodable text was
checked in UTF-8 and UTF-16 edge cases. Odd forged results become failed checks. I reproduced the
High and the Medium before fixing them.

| ID | Finding | Fix |
|---|---|---|
| R5-1 (High, a round-4 regression) | Skipped branches no longer used up the output budget, so the walk went on through every visit of a shared dictionary. On each visit it converted every key to text and sorted the keys again. A `bytes` key's text is a repr of 4 characters per byte: a 1 MB plist referencing one such dictionary 25,000 times took 129 s, against 0.4 s for engine 0.2.2 (mine, with 2,000 references: 11.1 s against 0.48 s). A second variant used two 10-million-character text keys that differ only at the end: 67.6 s against 1.7 s for a 40 MB file | A dictionary's keys are converted and sorted once per run, whatever the number of references. A key whose text cannot fit in `max_text_chars` is never converted, because a `bytes` repr is at least its length plus 3 characters |
| R5-2 (Medium) | The docs said `report` reads a result only after its hash matches, but it read the whole file first: a planted 1.5 GB file peaked at 1.45 GB | `report` and `verify` share one reader. It hashes while streaming, loads the file only on a match, reads it at the size just hashed and hashes those bytes again before parsing |
| R5-3 (Low) | `verify` hashed a result, then read it again, so the bytes parsed were not the bytes hashed | Same reader |
| R5-4 (Low) | `casefold()` accepted look-alikes such as `thumbſ.db` (long s) and `desKtop.ini` (Kelvin sign) as desktop metadata | ASCII names only, compared in lower case |
| R5-5 (Low, inference) | Windows strips trailing dots and spaces, so `._report.html.` could match `report.html` there | `._<name>` needs `<name>` exactly in the folder listing |
| R5-6 (Low) | Forged custody details (a missing `result_sha256`, a list as an evidence ID) stop `verify` or `report` with exit 2 | A malformed result record is now a failed check in `verify`; the rest is KI-024 |
| R5-7 (Low) | The skip warning did not say which limit applied | One warning per limit |
| R5-8 (Low, docs) | T1 said a crafted file "cannot multiply memory"; a 739 KB plist peaked at 591 MB during `analyze` (bounded by the 48 MiB budget) | T1 states the bound measured, about 0.6 GB |
| Weak tests | The key-path arithmetic was not pinned: `>=`, a missing slash and a double slash all survived. No test covered non-text keys, UTF-16 undecodable text, or `report` loading a mismatching file | Tests added for each (`FifthReviewEngineTest`, `FifthReviewCaseTest`) |

While writing the R5-2 test I found that every JSON read reserved 64 MiB: Python's `read(n)`
reserves n bytes first, and reads were sized by the limit. `read_bytes` now sizes the read by the
file and still follows a file that grows while it is read.

## 2026-12-02 — After fixing the fifth review's findings

Environment: cloud container, Linux x86_64. Command: `python3.11 -B -m unittest discover -s tests`
from the repository root, and the same with `python3.13`.

| Run | Result |
|---|---|
| Python 3.11.18 | 115 tests, OK (about 7.4 s) |
| Python 3.13.18 | 115 tests, OK |
| Python 3.11.18 as `nobody` (full copy of the tree) | 115 tests, OK |

New: 8 tests (`FifthReviewEngineTest` 5, `FifthReviewCaseTest` 3). Three older tests were tied to
`verify.JSON_LIMIT` and `verify.read_json`, which the shared reader replaced. They now test the
behaviour instead: a read capped for one file, and a read that raises `OSError`. The repeat-visit
test measures CPU time: 0.02 s with the per-run key cache, 4.1 s without it, against a 2 s limit.
The non-text-key memory test peaks at 7.6 MB with the bound and 19.1 MB without it, against a
12 MB limit.

Mutation check over all five rounds: **73 of 73 reverted fixes caught** (8 new). Reverting the
key cache is caught by the test's timeout.

Measurements with the default limits. Values marked (R) are the fifth reviewer's runs. Peak is
the process's maximum resident memory, including building the file.

| Input | Before (round 4) | After |
|---|---|---|
| 1 MB plist, one dictionary with a 1,000,000-byte `bytes` key, referenced 25,000 times | 129 s (R) | 0.02 s, peak 24 MB, `partial` (node limit), branches skipped with a warning |
| Same with a 65,533-byte key | not run | 0.02 s, peak 20 MB |
| 40 MB plist, two 10-million-character keys with an astral character near the end, 16,667 references (my variant) | not run; engine 0.2.2: 1.60 s, peak 553 MB | 0.21 s, peak 337 MB, `partial`, both too-long branches skipped |
| 250 KB and 1 MB plists, one 250,000- or 1,000,000-character key at 63 levels | peak 18 MB and 21 MB | unchanged |
| 442 KB plist, key path of 64,011 characters above 49,000 values | 65 values, 47.7 MiB, peak 127 MB | unchanged |
| Round-3 worst cases (empty keys 63 deep, ints and dates; 49,999 dates; 49,999 short strings) | 48.0 / 48.0 / 47.9 / 28.2 MiB | unchanged (4.9–8.1 s) |

Backward compatibility: cases built by `78c65ea`, `b315683` and `9413c94` pass the new `verify`,
then new `analyze`, `report` and `verify` (exit 0, no failed or warning checks). README demo: 13
of 13 checks pass; after deleting the last custody line, `verify --expected-head` fails
`custody.expected_head` and `case.unrecorded_files` (exit 1).

Not verified: the reviewer's exact 10-million-character text variant (67.6 s before) was not
rerun; my astral variant above has the same shape. Not run: Windows (nothing pushed, KI-010); the
owner's machine (KI-002).

## 2026-12-02 — Sixth review (separate review agent, read-only, narrow: the round-5 changes)

Verdict: **approve with fixes.** The reviewer confirmed:
- The `id()` memo is sound, because every dictionary stays reachable for the whole run.
- The `bytes` text bound holds for all 256 byte values.
- Sorting long common-prefix keys costs the same as engine 0.2.2.
- About 5,500 random plists gave output identical to 0.2.2 whenever no branch was skipped.
- `read_recorded_json` never parsed anything but hashed bytes (files swapped, grown, shrunk, linked, FIFO, missing).

The reviewer created no files in the repository. I reproduced H1 before fixing it.

| ID | Finding | Fix |
|---|---|---|
| R6-H1 (High, a round-5 regression) | The key memo kept a copy of a non-text key's text for every distinct dictionary. Binary plists let distinct dictionaries share one key object: 24,999 dictionaries sharing a 65,533-byte printable data key (a 340 KB file) peaked at 1,574 MiB and took 6.0 s, against 54 MiB and 1.0 s for engine 0.2.2 (mine: 1,574 MiB, 5.95 s) | Engine 0.2.5: the text of a `bytes` key is made once per key object and kept only when it fits, so dictionaries share it and a dictionary's memo holds no copy |
| R6-L1 (Low) | The fifth review's malformed-record fix (R5-6) had no test, and KI-024 overstated it: a missing or non-text `result_file`, or `details` that is not an object, still stops `verify` | Tests for the cases handled (a missing `result_sha256`, a list as the evidence ID); KI-024 states exactly what is and is not handled |
| R6-L2 (Low) | `read_bytes` opened with `path.open()`, so a FIFO swapped in after its regular-file check would block the read (integrity was safe: the bytes are hashed again) | `read_bytes` opens through `open_regular`: regular files only, no blocking, and no final link where the system has `O_NOFOLLOW` (on Windows the earlier link check is the only guard, KI-010) |
| R6-L3 (Low) | Each `._<name>` candidate listed its folder again: 10,000 planted names took 25.8 s of CPU (needs write access to the case; `verify` still fails) | Each folder is listed once per `verify` run, and the unrecorded files are a set difference |
| R6-L4 (Low, test gap) | Overestimating the `bytes` bound (four characters per byte) would skip a printable data key that fits, and no test noticed | Test with a 40-byte printable key under a 100-character limit |

## 2026-12-02 — Seventh review (separate review agent, read-only, narrow: the round-6 changes)

Verdict: **approve with fixes** (three Low findings). The reviewer confirmed the following:
- **`id(key)` as a cache key:** sound. Over 2,000 instrumented runs, the cached text always equalled a fresh `str(key)`.
- **Engine output:** identical between 0.2.4 and 0.2.5 on 6,300 random binary plists with non-text and shared keys.
- **H1, generalised:** fixed. 8 dictionaries sharing 2,000 keys of 16 KB took 1,053 MiB before and 177 MiB after.
- **`read_bytes`:** behaviour unchanged for every caller, on Linux and, from the code, on Windows.
- **The listing cache:** gave checks identical to before.
- **The new tests:** each one fails when its fix is reverted.

The reviewer created no files in the repository.

| ID | Finding | Fix |
|---|---|---|
| R7-L1 (Low) | The per-key cache also held entries for short keys (numbers, dates, UIDs). One dictionary of 3.9 million number keys (63 MiB) peaked at 1,177 MiB against 894 MiB for 0.2.4 (reviewer's runs; mine: 1,177 and 1,122 MiB) | Only `bytes` keys are cached; other keys' text is short and is made when needed (894 MiB, 8.2 s). There is no test: a 30% difference is too small for a stable threshold |
| R7-L2 (Low, docs) | T1 said memory stays bounded by the budget at about 0.6 GB, but parsing that file alone used about 713 MiB (true before this change too) | T1 says memory grows with the budget and with the file size; new KI-025 |
| R7-L3 (Low, docs) | The sixth-review record had no results after the fix, and "no link" did not hold on Windows | The section below; the R6-L2 row is corrected |

My own change after that review was wrong. I removed the per-dictionary memo (round 5), because once `bytes` key text was cached, the memo's only remaining job seemed to be avoiding re-sorting. I measured re-sorting at 0.86 s for 400 shared 65,535-character keys, but those were ASCII keys, which Python compares with `memcmp`.

I asked the same reviewer to check this change. It found a Medium (R7-M1): keys of two-byte characters are compared one character at a time.
- **Reviewer's file:** 62.5 MiB, 500 CJK keys of 65,535 characters that differ only at the end, referenced 99 times. It took 18.24 s against 0.26 s for 0.2.4. Mine: 3.2 s against 0.02 s for a 2 MiB file.
- **Fix:** the memo is restored. It keeps no copies of key text: it holds the keys themselves, or the shared text of a `bytes` key.
- **Test:** `SeventhReviewEngineTest`, a 4 MiB file: 0.04 s with the memo, about 4.4 s without it, against a 1 s limit.
- **Docs:** the T1 and obligation-3 sentences about repeated work hold again. T1 no longer says the budget bounds the engine's memory beyond the parsed file: 61 MiB of data keys used 325 MiB, the same as 0.2.4 (KI-025).


## 2026-12-02 — After fixing the sixth and seventh reviews' findings

Environment: cloud container, Linux x86_64. Command: `python3.11 -B -m unittest discover -s tests`
from the repository root, and the same with `python3.13`.

| Run | Result |
|---|---|
| Python 3.11.18 | 122 tests, OK (about 8 s) |
| Python 3.13.18 | 122 tests, OK |
| Python 3.11.18 as `nobody` (full copy of the tree) | 122 tests, OK |

New: 7 tests (`SixthReviewEngineTest` 2, `SixthReviewCaseTest` 4, `SeventhReviewEngineTest` 1).
The FIFO test turns a blocked read into a failure after 5 s with `SIGALRM`, so a regression
cannot hang the suite.

Mutation check over all seven rounds: **78 of 78 reverted fixes caught**.
- 5 rows are new.
- 5 rows were updated to the new code.
- `R5-entries-once` (the memo) is now caught by the new CJK test. In the run where the round-5 repeat-visit test was the only guard, that row was missed.
- `R6-key-text-once` is caught by the sixth review's H1 test.
- Caching only `bytes` keys (R7-L1) has no reverting test, because a 30% difference is too small for a stable threshold.

Measurements with the default limits. The engine is 0.2.5 as committed after this round. Peak
is traced memory (tracemalloc) or the process's maximum resident memory (RSS), as marked.

| Input | Before | After |
|---|---|---|
| 340 KB plist, 24,999 dictionaries sharing a 65,533-byte printable data key (R6-H1) | 0.2.4: traced 1,574 MiB, 6.0 s | traced 11 MiB, 1.3 s (measured while another job ran) |
| 31 MiB plist, 8 dictionaries sharing 2,000 data keys of 16 KB | 0.2.4: RSS 1,053 MiB | RSS 177 MiB, 0.19 s |
| 61 MiB plist, one dictionary of 3,900 non-printable data keys of 16 KB | 0.2.4: RSS 325 MiB | RSS 325 MiB (KI-025) |
| 63 MiB plist, one dictionary of 3.9 million number keys (R7-L1) | 0.2.4: RSS 894 MiB (R; mine was 1,122 MiB with the file built in the same process); the round-6 cache: 1,177 MiB | RSS 894 MiB, 9.5 s |
| 62.5 MiB plist, 500 shared CJK keys of 65,535 characters (R7-M1) | without the memo: 18.24 s (R); 0.2.4: 0.26 s (R) | 0.27 s |
| 1 MB plist, a 1,000,000-byte data key in a dictionary referenced 25,000 times (R5-1) | round 4: 129 s (R) | 0.03 s |
| 40 MB plist, two 10-million-character keys (astral, and plain text) referenced 16,667 times | engine 0.2.2: 1.60 s (astral) | 0.27 s and 0.04 s |
| `verify` with 10,000 planted `._` names (R6-L3) | HEAD `2faaf6e`: 24.3 s | 0.67 s; still fails `case.unrecorded_files` |
| Round-3 worst cases; 1 MB long-key plist; 442 KB near-bound plist | 48.0 / 48.0 / 47.9 / 28.2 MiB; 21 MB; 127 MB | unchanged (4.8–6.9 s; 21 MB; 127 MB) |

Backward compatibility: cases built by `78c65ea`, `b315683`, `9413c94` and `2faaf6e` pass the
new `verify`, then new `analyze`, `report` and `verify` (exit 0, no failed or warning checks).
README demo: 13 of 13 checks pass; after deleting the last custody line, `verify
--expected-head` fails `custody.expected_head` and `case.unrecorded_files` (exit 1).

Not run: Windows (nothing pushed, KI-010); the owner's machine (KI-002).

## 2026-12-02 — Public branch prepared (owner decision: strategy documents stay private)

`claude/fia-public` starts from `dcc98a6` and holds the Genesis tree without the owner's private
documents. `docs/governance/PUBLIC_SCOPE.md` replaces them in public. Public references to them
were rewritten, or removed where they revealed private plans.

New checks:
- `tests/test_public_scope.py` allows only `CONSTITUTION.md`, `PUBLIC_SCOPE.md` and ADRs under
  `docs/governance/`, and checks that every relative Markdown link and backticked repository path
  resolves. Before the references were rewritten it failed on exactly the three stale paths.
- `scripts/public_scope_check.py --base <ref>` checks every commit to be pushed: governance
  paths, secret patterns in added lines (the value is never printed), author and committer
  emails, and binary or large files. Its tests build throwaway Git repositories and check that a
  private document, a GitHub-token-shaped string, a personal email and a key hidden behind a
  `++` line prefix are each found, that clean commits pass, and that an unknown base exits 2.

| Run | Result |
|---|---|
| Python 3.11.18 | 128 tests, OK |
| Python 3.13.18 | 128 tests, OK |

## 2026-12-02 — Engine protocol v2, time budget, scripts benchmark (phase 0.2)

Commits on `claude/fia-public`: `d7c6aa7` (protocol v2) and the commit that adds this section
(time budget, row id fix, benchmark). Both passed `scripts/public_scope_check.py` before push.

| Run | Result |
|---|---|
| Python 3.11.18 (SQLite 3.45.1) | 155 tests, OK |
| Python 3.13.18 (SQLite 3.53.1) | 155 tests, OK |
| Windows CI | Not run: GitHub did not start the jobs (account billing lock, KI-010) |

Mutation check (each change made by hand, the relevant test file run, the code restored):
- Protocol v2: removing each runner rule (ok with a warning, degraded status without a
  diagnostic, results with unsupported or error, non-`Diagnostic` objects, the discard policy,
  the smaller timeout, the unsupported-protocol refusal), cancellation precedence, and the
  validation-status check: 9 of 9 caught. The `Diagnostic` type check first survived, because a
  plain string fails later anyway; a test with a look-alike object carrying an unregistered code
  now catches it.
- Time budget and row id: the progress handler, the per-row check, the interruption mapping, the
  row id name, the `unsupported` refusal, and the plist per-node check: 6 of 6 caught.

New finding fixed (KI-026): a column named `rowid` hid SQLite's real row id. Reproduced before
the fix: two rows got locator `rowid: 7` and the same artifact ID.

Not reachable, by design: a `messages` column defined as a generated column is hidden by
`PRAGMA table_info`, so the engine reports the table `unsupported` and never computes it. A
computed value is not stored evidence.

### Scripts benchmark

`python scripts/benchmark_engines.py` (defaults: 20,000 rows or plist values of 1,000 characters,
each engine in a fresh child process, peak resident memory from the operating system). Binary
plists store one copy of a repeated string, so the plist inputs are small. `partial` means the
48 MiB output budget ran out first: JSON keeps non-ASCII characters as they are, three or four
bytes each. A first version measured time with `tracemalloc` on, which made runs up to five
times slower; it was removed.

| Python | Script | Engine | Input | Status | Values | Time | Peak RSS |
|---|---|---|---|---|---|---|---|
| 3.11.18 | ascii | sqlite 0.1.5 | 26.1 MiB | ok | 20,000 | 2.88 s | 74.3 MiB |
| 3.11.18 | ascii | plist 0.2.6 | 0.3 MiB | ok | 20,000 | 1.30 s | 40.4 MiB |
| 3.11.18 | latin | sqlite 0.1.5 | 39.2 MiB | partial | 18,408 | 2.79 s | 88.2 MiB |
| 3.11.18 | latin | plist 0.2.6 | 0.3 MiB | ok | 20,000 | 1.31 s | 40.4 MiB |
| 3.11.18 | cjk | sqlite 0.1.5 | 78.3 MiB | partial | 11,691 | 1.68 s | 64.4 MiB |
| 3.11.18 | cjk | plist 0.2.6 | 0.3 MiB | partial | 14,136 | 0.97 s | 35.4 MiB |
| 3.11.18 | arabic | sqlite 0.1.5 | 39.2 MiB | partial | 15,724 | 2.28 s | 78.7 MiB |
| 3.11.18 | arabic | plist 0.2.6 | 0.3 MiB | ok | 20,000 | 1.37 s | 40.3 MiB |
| 3.11.18 | emoji | sqlite 0.1.5 | 78.3 MiB | partial | 9,859 | 1.57 s | 76.6 MiB |
| 3.11.18 | emoji | plist 0.2.6 | 0.3 MiB | partial | 11,542 | 0.82 s | 33.1 MiB |
| 3.13.18 | ascii | sqlite 0.1.5 | 26.1 MiB | ok | 20,000 | 1.23 s | 72.6 MiB |
| 3.13.18 | ascii | plist 0.2.6 | 0.3 MiB | ok | 20,000 | 0.49 s | 38.3 MiB |
| 3.13.18 | latin | sqlite 0.1.5 | 39.2 MiB | partial | 18,408 | 1.21 s | 86.7 MiB |
| 3.13.18 | latin | plist 0.2.6 | 0.3 MiB | ok | 20,000 | 0.63 s | 38.3 MiB |
| 3.13.18 | cjk | sqlite 0.1.5 | 78.3 MiB | partial | 11,691 | 0.81 s | 63.5 MiB |
| 3.13.18 | cjk | plist 0.2.6 | 0.3 MiB | partial | 14,136 | 0.41 s | 33.7 MiB |
| 3.13.18 | arabic | sqlite 0.1.5 | 39.2 MiB | partial | 15,724 | 1.12 s | 77.4 MiB |
| 3.13.18 | arabic | plist 0.2.6 | 0.3 MiB | ok | 20,000 | 0.60 s | 38.3 MiB |
| 3.13.18 | emoji | sqlite 0.1.5 | 78.3 MiB | partial | 9,859 | 0.72 s | 76.3 MiB |
| 3.13.18 | emoji | plist 0.2.6 | 0.3 MiB | partial | 11,542 | 0.35 s | 31.5 MiB |

Most engine time goes to measuring each item's stored size exactly (`dataclasses.asdict` and a
JSON encode per item, profiled with `cProfile`), which the output budget needs. Not measured:
Windows, and the owner's 16 GB machine (LV-005).

## 2026-12-02 — iLEAPP `accountData` adapter (phase 0.2)

New: `fia/engines/external.py` (runtime), `fia/engines/ileapp_accounts.py` (adapter 0.1.0),
`analyze --tools`, ADR-0008. Tests: `tests/test_fia_ileapp_adapter.py` against a stand-in
(`tests/fake_ileapp.py`) that mirrors the pinned release's command line, LAVA layout, column
types and value conversion.

| Run | Result |
|---|---|
| Python 3.11.18 (SQLite 3.45.1) | 181 tests, OK (26 adapter tests) |
| Python 3.13.18 (SQLite 3.53.1) | 181 tests, OK |
| Windows | Not run: CI jobs do not start (KI-010); LV-010 covers it locally |

The eleven cases the directive requires, by test:

| Case | Test (`test_fia_ileapp_adapter.py`) | Result code |
|---|---|---|
| Successful analysis | `test_successful_analysis_maps_every_row_with_provenance` | `ok`, 5 artifacts, `report` and `verify` pass |
| Missing engine | `test_missing_engine`, `test_an_unconfigured_adapter_does_not_run` | `tool.missing`; no result when not configured |
| Missing dependency | `test_missing_dependency` | `tool.missing_dependency` |
| Timeout | `test_timeout`, `test_timeout_stops_every_process_the_tool_started` | `tool.timeout`; child process also killed (POSIX) |
| Malformed output | `test_malformed_output`, `test_a_parser_the_tool_did_not_complete_is_not_trusted` | `tool.malformed_output` |
| Empty output | `test_empty_output` | `tool.empty_output` |
| Partial output | `test_partial_output` | `partial` with a `tool.failed` warning, 4 of 5 rows |
| Unsupported input | `test_a_database_that_is_not_accounts3_is_not_given_to_the_tool` | `input.unsupported`; tool never started |
| Invalid schema | `test_invalid_schema` (old LAVA version, manifest columns, database columns), `test_more_rows_than_the_input_has` | `tool.malformed_output` |
| Excessive output | `test_excessive_output`, `test_a_tool_that_keeps_writing_is_stopped_before_it_finishes` | `tool.excessive_output`, after exit and while running |
| Evidence integrity | `test_a_tool_that_changes_its_copy_leaves_the_evidence_intact`, `test_the_tool_runs_isolated_on_a_copy` | `ok`; `verify` passes; working copy path never given to the tool |

Also tested: version and commit pin (`tool.version_mismatch`, tool never started), parser error
reported by the tool, cancellation (`engine.cancelled`), long values cut (`limit.text`), a tool
report within the allowance accepted, the tools file's validation, and `git_head` on detached,
branch, packed and escaping refs.

Mutation check (each guard broken in turn, the adapter tests run, the code restored and compared
byte for byte): first run 24 of 29 caught. The five survivors were weak tests, not dead code:
the in-run stop's message (the code was the same through the generic branch), an incomplete
parser status, Core Data 0, a ref escape test that never reached the check (no `refs` folder),
and a tools-file key test refused by a different check. After strengthening the tests, those
five and a new one (removing the report allowance) were all caught: 30 of 30.

Found and fixed while building it:
- The runtime first checked output size only after the tool exited, so a tool could write
  without limit while running. The workspace is now checked about once a second.
- The real release writes about 10 MB of its own report besides LAVA, which a small
  `max_output_bytes` would have refused. A measured 32 MiB allowance was added.
- The stand-in's output table was untyped; the real one types the datetime column `INTEGER`
  and the rest `TEXT`. The stand-in now matches.

### Real run of the pinned release (synthetic data)

iLEAPP `v2026.5.0` at `93393a62cfa1b21222252631591f6af52a6efaab`, in its own Python 3.11.18
virtual environment (`pip check` clean). Input: `fia.synthetic.write_accounts_db` (5 accounts:
two dated, NULL, Core Data 0, `NSDate.distantFuture`), SHA-256
`a3980ea4f6d72afc20ff291c69cc54e564d7ec8591ecf472fb4c7edaadcf9410` (made with SQLite 3.45.1;
the bytes depend on the SQLite version). Containment for both runs: `unshare --net` (no network
interface but loopback) and `setpriv` to user `nobody`, Linux 6.18, util-linux 2.39.3.

1. iLEAPP alone, with the adapter's command line, to read its output directly: exit 0, empty
   stderr; the input copy's hash unchanged; nothing written to the home or temp folders or to
   the iLEAPP checkout; output folder 9,975,334 bytes (LAVA plus HTML, TSV and timeline reports).
   LAVA: `lava_schema_version` 2, `accountData` status `Complete`, table `accountdata`, the
   pinned column map, `source_path` `private/var/mobile/Library/Accounts/Accounts3.sqlite`.
   Schema: `"timestamp" INTEGER`, the other five columns `TEXT`.
2. FIA end to end (`init`, `add`, `analyze --tools`, `report`, `verify`): analyze 4.3 s wall;
   `fia.adapter.ileapp.account_data: ok (5 artifacts)`; `verify`: `verified: true`, all 11
   checks pass; no `fia-tool-*` workspace left.

| Row | ZDATE (Core Data) | Stored by iLEAPP | FIA `timestamp_utc` |
|---|---|---|---|
| 1 | 721692000.0 | 1699999200 (integer) | 2023-11-14T22:00:00Z |
| 2 | 721695600.5 | 1700002800 (integer, truncated) | 2023-11-14T23:00:00Z |
| 3 | NULL | NULL | null (`value.missing`, info) |
| 4 | 0.0 | 0 (passed through unconverted) | null (`value.missing`, info) |
| 5 | 63113904000.0 (distantFuture) | `''` (text) | null (`value.missing`, info) |

The result's values, locators, raw values and diagnostics are the ones the stand-in tests assert.

## 2026-12-02 — Independent reviews of phase 0.2 (adapter and Windows)

Two separate read-only review agents (`fia-independent-reviewer`), each given the code and not
the author's conclusions:

1. **Adapter review** of commit `0eacfaa` (iLEAPP adapter and external tool runtime). Verdict:
   approve with fixes; 8 findings (1 High, 3 Medium, 4 Low). It reran the suites on a clean
   export (181 tests, OK on 3.11 and 3.13) and the real pinned iLEAPP as `nobody` under
   `unshare --net`, reproducing the earlier TEST_RESULTS claims.
2. **Windows static review** of `fia/` at `0eacfaa`. Verdict: approve with fixes; 1 High,
   5 Medium, 13 Low. Nothing was run on Windows: every claim is labelled as documented
   CPython or Windows behaviour, a reading of the CPython source, inferred, or a guess.

These are reviews by AI agents. They do not replace an independent professional human review,
which is still pending. No external review tool (Codex or another) was available in this
environment, so none was run and no result from one is claimed.

### Adapter review findings

| ID | Finding | Status |
|---|---|---|
| H1 (High) | Workspace cleanup could fail, replace a good result with `engine.exception`, leave iLEAPP's copy of the evidence in `/tmp`, and change permissions outside the workspace: the retry `chmod`ed the failing entry (POSIX needs write on its parent) and followed links. Reproduced with the real pinned iLEAPP run from a read-only checkout, whose `copytree` leaves `_HTML/_elements` read-only | **Fixed.** `remove_tree` opens up only real folders, found by an `lstat` walk that never follows a link; refuses a workspace that has become a link; retries on Windows only. A cleanup failure no longer replaces the result: `tool.workspace_left` (warning, folder name only), status `partial`, results kept. Tests: read-only folders with links to an outside file and folder, linked workspace, cleanup failure. Real run (b) below |
| M1 (Medium) | After exit, FIA read paths the tool controls, following links, with no type check or size cap: a FIFO as `stdout.txt` or `_lava_data.lava` hung FIA; a link to `/dev/zero` exhausted memory | **Fixed.** stdout and stderr are read through FIA's own handles (`w+b`); tool files are opened `O_NOFOLLOW \| O_NONBLOCK`, checked as regular files with `fstat`, and read up to the limit plus one byte; the output folders and database are `lstat`-checked. Tests: FIFO and `/dev/zero` stdout, FIFO and linked LAVA, FIFO database, linked output folder |
| M2 (Medium) | A tool that exits normally left its child processes running; one wrote outside the workspace 2 s after `analyze` returned `ok` | **Fixed.** On POSIX the runtime waits with `waitid(WNOWAIT)` and kills the process group after every exit, then reaps. Test: a stand-in that leaves a child behind. Windows: KI-027 updated |
| M3 (Medium) | 8 guards were untested despite the "mutation-checked" claim: row limit, output budget, LAVA size limit, table name, duplicate entry, BLOB `repr`, `-s`, proxy values | **Fixed.** A test for each; the claim is narrowed (CAPABILITY_MATRIX row 25). All 8 are in the mutation run below |
| L1 (Low) | A deadline passing while FIA read the output was reported as malformed output; a row shortfall used `tool.failed` | **Fixed.** The stop reason's code, "Stopped while iLEAPP's output was read; no results were kept"; the shortfall uses the new code `tool.partial_output`. Test |
| L2 (Low) | The recorded output hashes cannot be checked: the files are deleted, and two runs on the same input give different hashes | **Documented**: KI-031, ADR-0008. Real runs (a) and (b) below show it again |
| L3 (Low) | The locator's `source_path` was FIA's own placement of the input, which reads as the device path | **Fixed.** Removed from the locator; `stats.input_placed_by_fia` records the placement |
| L4 (Low) | Output values were read whole before being cut | **Fixed.** Values are cut in SQL to a byte window (4 × `max_text_chars` + 4) taken as a BLOB, so a NUL does not end the cut; the output database must be UTF-8; the window is decoded incrementally. Tests: a 1 MB cell arrives as 44 bytes; ASCII, Arabic, CJK, emoji and NUL values at and past the limit; UTF-16 output refused |

### Windows review findings

| ID | Finding | Status |
|---|---|---|
| W-H1 (High) | A directory junction passes every "not a link" check (`is_symlink()` is false for it; `is_dir()`, `open()` and `os.replace` follow it; no privilege needed), so `add` and `report` could write into another case | **Fixed.** `storage.is_link` also refuses name-surrogate reparse points (`st_reparse_tag & 0x20000000`; OneDrive placeholders and deduplicated files are not links); `load_case` checks each top-level folder's real path; `report` checks its paths before writing. Tests: real-path refusal with the `lstat` check bypassed, a swap after the case is opened, the reparse-tag table; a real-junction test runs on Windows only (skipped here; LV-011) |
| W-M1 (Medium) | Workspace removal raising on Windows (launcher child, helper process or antivirus holding a file) loses the result | **Fixed** with H1, plus up to 10 retries 0.2 s apart on `PermissionError` on Windows. KI-027 and KI-030 updated; LV-010 checks it |
| W-M2 (Medium) | `os.replace` fails while another process holds the target open, which can leave `report.json` and `report.html` out of step | Tracked: KI-032, LV-011 |
| W-M3 (Medium) | A case-only folder rename is recorded in custody and breaks `report` | Tracked: KI-033, LV-011 |
| W-M4 (Medium) | SQLite URIs also break for `\\?\` case paths and mapped drives | Tracked: KI-014 widened, LV-011 |
| W-M5 (Medium) | With `-E`, the tool uses the ANSI code page on Windows, so Arabic names could crash it on Windows only | **Fixed.** The tool runs with `-X utf8`; the stand-in records `utf8_mode` and the test checks it. LV-010 checks Arabic names |
| W-L1 | A test compared `S_IMODE` with `S_IREAD`; Windows reports 0o444 | **Fixed**: the test checks that no write bit is set |
| W-L2 | A temporary read failure is recorded as a permanent `integrity.failed` | Tracked: KI-034 |
| W-L3 | "Source inside the case" compares path text | Tracked: KI-035 |
| W-L4 | The cleanup retry's `chmod` follows links (reproduced) | **Fixed** with H1 |
| W-L5 | `os.walk(followlinks=False)` enters junctions on Windows (`tree_size`, `verify`) | **Fixed.** The runtime walks with its own `lstat` walk; `verify` lists a link as an entry and never enters it. Tests: a simulated junction status (runtime) and a linked folder in `results/` (`verify`). The second also closes a Linux gap: before, a link to a folder inside the case was not listed at all |
| W-L6 | Read-only attributes block writes on Windows | Tracked: KI-036, LV-011 |
| W-L7 | Python 3.13's `chmod` follows a link swapped in (race) | Tracked: KI-017 |
| W-L8 | A `.bat`/`.cmd` interpreter is run through `cmd.exe` unescaped | **Fixed**: refused when the tools file is loaded. Test |
| W-L9 | The scrubbed environment lacks Windows variables (guess) | **Fixed**: `WINDIR`, `COMSPEC`, `PATHEXT` and `PROCESSOR_ARCHITECTURE` are set, and `USERNAME` is `fia-tool`, never the examiner's name. Test. `ProgramData` is not passed; LV-010 shows whether the tool needs more |
| W-L10 | `verify` exits 2 when the original cannot be checked (reproduced as `nobody`) | **Fixed**: the checks are inside the `try`, so it is the documented warning. Test. An original path recorded on another operating system is still read as written |
| W-L11 | Tests searched JSON text for a Windows path, which JSON escapes | **Fixed**: they also search the JSON-escaped form |
| W-L12 | A tools file with a UTF-8 byte-order mark was refused; backslashes in JSON | **Fixed**: read as `utf-8-sig`; ENGINE_PROTOCOL.md explains doubled backslashes or forward slashes. Test |
| W-L13 | CI: no `.gitattributes` (CRLF checkout), the workflow runs on `main` pushes and pull requests only, 8.3 TEMP names | Recorded, no change: tests read text with newline translation; the draft pull request's events start the workflow, but every job is refused by the account's billing lock (KI-010) |
| Notes on work in progress | Any reparse point was treated as a link; `remove_tree` still walked with `os.walk` | **Fixed** before commit: the name-surrogate bit, and the runtime's own walk |

The review's "needs a Windows test" items (long paths without `LongPathsEnabled`, the 1 MiB C
stack, VeraCrypt or folder-mounted volumes, antivirus timing) are not claimed and wait for a
Windows run.

### Commands and results

Environment: cloud container, Linux x86_64. Command: `python3.11 -B -m unittest discover -s tests`
from the repository root under `set -o pipefail`, and the same with `python3.13`.

| Run | Result |
|---|---|
| Python 3.11.18 (SQLite 3.45.1) | 207 tests, OK (skipped=1: the Windows-only junction test) |
| Python 3.13.18 (SQLite 3.53.1) | 207 tests, OK (skipped=1) |
| Python 3.11.18 as `nobody` (copy of the tree) | 207 tests, OK (skipped=1) |
| Windows | Not run: CI jobs are refused by the billing lock (KI-010); LV-010 and LV-011 |

### Mutation check

Each review defect was put back, one at a time, into a frozen copy of the fixed code, and the
full suite was run as `nobody` (300 s limit; a timeout counts as caught). 35 mutants, **29
caught**. The 6 survivors:

| Mutant | Why it survived | Now |
|---|---|---|
| No regular-file check on the opened tool file | Not observable on Linux: an unprivileged tool cannot make a device node, and a folder already fails when read, with the same code. It is the guard on Windows, which has no `O_NOFOLLOW` | Survives on Linux; stated here |
| Manifest size limit removed | The frozen copy predated the direct test (truncated JSON fails anyway) | Caught by `test_a_tool_file_is_read_whole_up_to_its_limit_and_refused_past_it` |
| Clean-up pre-pass opens up links; links accepted as folders or files; walk enters links | Reached only by a Windows junction: on Linux `lstat` already reports a link as `S_IFLNK` | Caught by `test_a_junction_is_neither_walked_counted_nor_opened_up` (simulated junction status) |
| `verify` does not list linked folders | No test made a link to a folder | Caught by `test_a_linked_folder_inside_the_case_is_listed_and_fails_verification` |

Follow-up on a complete copy of the current tree (baseline 206 tests, OK): those five, and the
W-L10 fix put back (checks outside the `try`), were each caught by the test named above or by
`test_an_original_that_cannot_be_checked_is_a_warning_not_an_abort`. Of 36 mutants, 35 are
caught by the current tests; the one left cannot be observed on Linux. Three workspaces left by
mutants that disable clean-up (stand-in data only) were inspected and removed by hand.

### Real runs (adapter 0.2.0, pinned iLEAPP, synthetic data)

iLEAPP `v2026.5.0` at `93393a6`, its own Python 3.11.18 virtual environment, input from
`fia.synthetic.write_accounts_db`, each run under `unshare --net` (loopback only), through
`init`, `add`, `analyze --tools`, `report` and `verify`:

- (a) as root, the pinned checkout;
- (b) as `nobody`, a read-only copy of the checkout: the reviewer's scenario A, which adapter
  0.1.0 failed with `engine.exception` and 0 artifacts.

| | (a) | (b) |
|---|---|---|
| Status | `ok`, only `value.missing` (info) | same |
| Artifacts | 5 | 5 |
| Timestamps (row: UTC, raw) | 1: 2023-11-14T22:00:00Z, 1699999200; 2: 2023-11-14T23:00:00Z, 1700002800; 3: null, NULL; 4: null, 0; 5: null, `''` | same |
| Locator keys | `method`, `output_row`, `output_table`, `parser`, `tool`, `tool_commit`, `tool_version` (no `source_path`) | same |
| `input_placed_by_fia` | `private/var/mobile/Library/Accounts/Accounts3.sqlite` | same |
| `verify` | `verified: true` | `verified: true` |
| `fia-tool-*` left | none | none |
| LAVA SHA-256 | `98fdb2ed68d851ce115be8e1fcd981d991ebe655f040520f7a55eaa71975f986` | `934a9c66679ea8fe7328dd277b940cb21cc213d1c8fd06ad2c5a42c58ed395df` |

The same input gives a different LAVA hash on each run (KI-031): the hashes identify a run's
output, nothing more.

Not verified: any Windows behaviour (LV-010, LV-011); real device data (LV-006); a human review.
