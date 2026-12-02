# ALEAPP adapter plan (not started)

Status: plan only. Nothing from ALEAPP is installed, run or integrated. Facts below come from a
source review of ALEAPP at `35946e6` (2026-12-01); none of ALEAPP's behaviour was executed.

## Preconditions

| Precondition | State |
|---|---|
| Engine protocol v2 | Done (`fia.engine/2`) |
| The first adapter works end to end | Done: iLEAPP `accountData`, real run on synthetic data (`docs/memory/TEST_RESULTS.md`) |
| The owner has reviewed ADR-0008 and the iLEAPP adapter | Open |
| Decision on KI-028 (memory and CPU caps in the runner) | Open; not a blocker for synthetic data |

Broad integration (many ALEAPP modules) waits until the first ALEAPP module has passed the same
checks as iLEAPP's.

## Pin and installation

- Release `v2026.5.0` = `a42a4eb` (2026-11-26). Record the full 40-character commit from the tag
  when installing; the adapter refuses any other.
- Install with `requirements-msl-lock.txt`. Without it the git-sourced readers float on master.
- Own Python 3.11 virtual environment, as for iLEAPP. Build packages without a wheel from source
  with the network off and record their sdist SHA-256 in the registry.

## First module: `accounts_de`

| Item | Plan |
|---|---|
| Input placement | `<input>/data/system_de/0/accounts_de.db` (the module needs a numeric user folder and skips `data_mirror` paths) |
| Profile | `{"leapp": "aleapp", "format_version": 1, "plugins": ["accounts_de"]}` |
| Command line | The iLEAPP adapter's, minus `-tz` (ALEAPP has no timezone option) |
| Output read | LAVA table `accounts_de`: `debug_time, last_authenticate_time, android_user, account_type, account_name, action_type, debug_account_id, debug_table_name, caller_uid` |
| Expected rows | ALEAPP's query is `debug_table LEFT JOIN accounts`, so one row per `debug_table` row. FIA counts it itself with the same join |
| Other modules | `usagestatsVersion` always runs first. The adapter selects `accounts_de` by its key and ignores other modules' status |
| `Debug Time` | Stored text with no time zone. Keep it raw with `timestamp_utc: null`; never present it as UTC |
| `Last Authenticate Time` | Milliseconds floored to whole seconds by ALEAPP. 0 (the AOSP default) and NULL pass through unconverted: keep raw, `timestamp_utc: null`, `info` `value.missing` |

## Synthetic data

FIA writes its own generator from the AOSP schema the module cites (`AccountsDb.java` at
`299fe6f5`: the DE `accounts` table and `debug_table`). It covers: accounts with a real time, 0
and NULL; debug rows for other tables (left join with no account); Arabic, CJK and emoji
account names; a second user folder.

## Code

- `fia/engines/external.py` stays as it is.
- New adapter module for `accounts_de`. The LAVA reading the two adapters share (schema version,
  module status, pinned table and columns, row counts, hashes) moves into one module when the
  second adapter is written, not before.
- The test stand-in becomes able to imitate either tool.

## Tests and acceptance

The same eleven cases the directive requires for iLEAPP (successful analysis, missing engine,
missing dependency, timeout, malformed output, empty output, partial output, unsupported input,
invalid schema, excessive output, evidence integrity), plus the version pin, cancellation,
process-tree stop and the left-join row count. Done when the full suite passes on Python 3.11
and 3.13, a mutation check finds no surviving guard, and a contained real run of the pinned
release on synthetic data matches the stand-in.

## Risks to settle first

- dulwich is Apache-2.0 OR GPL-2.0-or-later; confirm the Apache-2.0 option applies to the pinned
  version.
- sqlcipher3 is a C extension with its own crypto; heicreader ships a Go helper binary. Both are
  in the tool's environment only, never in FIA.
- A larger install than iLEAPP's, with more native builds on Windows (LV-006 covers iLEAPP first).
