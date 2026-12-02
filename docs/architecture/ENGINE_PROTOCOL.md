# FIA Universal Engine Protocol, versions 1 and 2 (`fia.engine/1`, `fia.engine/2`)

Source of truth: `fia/engines/base.py` (contract) and `fia/analysis.py` (the runner that enforces
it). This document explains them; if they disagree, the code wins and this document is a bug.

Both versions are supported side by side. The built-in engines use version 1 and write
`fia.engine-result/1` results. New engines, and every adapter for an external tool, use version 2.
Cases created by Genesis (results without `elapsed_seconds` or `limits.max_seconds`) still report
and verify; `tests/test_fia_protocol_v2.py` keeps that true.

## Contract

```python
class Engine(Protocol):
    manifest: EngineManifest | EngineManifestV2
    def run(self, context: EngineContext) -> EngineOutput: ...
```

`EngineContext` gives the engine `evidence_id`, `evidence_sha256`, `path` (the read-only working
copy), `limits`, and two values for stopping early: `deadline` (a `time.monotonic()` value) and
`cancel` (a `threading.Event`). `context.stop_reason()` returns `"engine.cancelled"`,
`"limit.time"` or `None`. Cancellation takes precedence over the deadline. The engine returns an
`EngineOutput`: `status`, `artifacts`, `timeline`, `warnings`, `stats` and, in version 2,
`diagnostics`.

### Status values

| Status | Meaning |
|---|---|
| `ok` | Extraction completed without warnings. |
| `partial` | Results produced, with warnings (missing values, truncation, limits reached, stopped early). |
| `unsupported` | The input is valid but not something this engine handles (for example, a different schema). |
| `error` | The input is unreadable or corrupt, or the engine failed. No results are kept. |

## The runner is the engine boundary

For both versions the runner turns each of these into an `error` result with no artifacts, and
the run continues with the next engine: an exception from `run`, a status not in the table above,
output that cannot be stored as JSON exactly (bytes, NaN, infinity, mixed-type keys), and output
whose result file would exceed 64 MiB (the limit `report` and `verify` read back). The built-in
engines keep within `max_output_bytes`, so the last case applies only to an engine that ignores
its budget. The runner records the exception type only, not the message, which could contain
paths or evidence content. Every result records `elapsed_seconds` (wall clock for the run).

For version 2 the runner also refuses, as `engine.invalid_output`, output that breaks these rules:

1. Every diagnostic is a `Diagnostic` object (a registered code, a severity, a message).
2. `ok` has no `warning` or `error` diagnostic.
3. `partial`, `unsupported` and `error` have at least one `warning` or `error` diagnostic, so
   every degraded result says why with a code.
4. `unsupported` and `error` carry no artifacts or timeline events.

An engine whose `protocol` is neither version is not run; its result is an error with
`engine.unsupported_protocol`.

## Time and cancellation

`Limits.max_seconds` (default 300) bounds one engine run. For a version 2 engine the runner uses
the smaller of `Limits.max_seconds` and the manifest's `resources.timeout_seconds`. It sets
`context.deadline` before calling `run`.

- `cancellation: "cooperative"`: the engine checks `context.stop_reason()` between units of work
  (rows, nodes) and stops when it returns a code, reporting that code as a `warning` diagnostic
  and status `partial`. The runner cannot interrupt Python code that does not check.
- `cancellation: "process-kill"`: for adapters that run an external tool. The adapter starts the
  tool as a child process and kills it when the deadline passes (`tool.timeout`), when the run
  is cancelled (`engine.cancelled`) or when its workspace grows past the output limit
  (`tool.excessive_output`).
- `partial_results: "keep"` keeps what was gathered before a `limit.time` or `engine.cancelled`
  stop. `"discard"` makes the runner replace the result with an error carrying that code and no
  artifacts, for engines whose partial output would mislead.

Version 1 engines get the same deadline, and the built-in engines honour it. The SQLite engine
sets a progress handler that interrupts SQLite every 10,000 steps once `stop_reason()` returns a
code, and checks it before each row. The plist engine checks it once per node. Both keep what
they read and report `partial` with a warning. One built-in call that runs long is not
interrupted: SQLite reading one huge cell (KI-021) or `plistlib.load` parsing the file (KI-025).

## Version 2 manifest (`EngineManifestV2`)

Validated when it is created; an invalid manifest raises `FIAError` at import, so it cannot be
registered.

| Required field | `EngineManifestV2` field | Rule |
|---|---|---|
| Engine ID | `engine_id` | Dotted, lowercase |
| Engine name and version | `name`, `version` | Semantic version of the engine |
| Parser version | `parser_version` | Version of the parsing logic, or of the upstream parser an adapter runs |
| Supported evidence types | `evidence_types` | Non-empty |
| Versioned input schema | `input_schema` | `fia.<name>/<n>`, for example `fia.input.sqlite/1` |
| Versioned output schema | `output_schema` | Always `fia.engine-result/2` |
| Capability manifest | `capabilities` | Non-empty list of the artifact kinds the engine can produce |
| Compatibility manifest | `compatibility` | `protocols` (must include `fia.engine/2`), `min_core_version`, `tested_with` (input or tool versions tested) |
| Resource limits | `resources.limits_used` | The `Limits` fields the engine honours; must include `max_seconds` |
| Timeout policy | `resources.timeout_seconds` | Finite and positive |
| Cancellation policy | `resources.cancellation` | `cooperative` or `process-kill` |
| Partial result policy | `resources.partial_results` | `keep` or `discard` |
| Engine provenance | `upstream` | `UpstreamSource(name, version, commit, url, license)` for an adapter; `None` for FIA's own engines |
| Validation status | `validation_status` | `synthetic-data-only`, `reference-dataset-validated` or `independently-reviewed` |
| License metadata | `license` (+ `upstream.license`) | SPDX identifier |
| Limitations | `limitations` | Non-empty; copied into every report |
| Platforms, permissions | `platforms`, `permissions` | As in version 1 |
| Structured error codes | `Diagnostic` and `DIAGNOSTIC_CODES` | See below |

The whole manifest is stored in every result (`engine`), so a result says which code, parser and
upstream commit produced it.

## Diagnostics (version 2)

A `Diagnostic` has a `code` from `DIAGNOSTIC_CODES`, a `severity` (`info`, `warning`, `error`)
and a `message` of at most 500 characters. The code says what happened; the message adds detail
and must not quote evidence content or local paths. The runner copies each `warning` and `error`
diagnostic into `warnings` as `"code: message"`, so reports written for version 1 still show it.

| Family | Codes |
|---|---|
| Input | `input.unsupported`, `input.corrupt`, `input.too_large` |
| Limits | `limit.rows`, `limit.text`, `limit.nodes`, `limit.depth`, `limit.output`, `limit.time` |
| Values | `value.missing`, `value.undecodable`, `value.invalid` |
| Engine (set by the runner) | `engine.exception`, `engine.invalid_output`, `engine.output_too_large`, `engine.unsupported_protocol`, `engine.cancelled` |
| External tool (adapters) | `tool.missing`, `tool.version_mismatch`, `tool.missing_dependency`, `tool.timeout`, `tool.failed`, `tool.malformed_output`, `tool.empty_output`, `tool.partial_output`, `tool.excessive_output`, `tool.workspace_left` |

Adding a code is a protocol change: add it to `DIAGNOSTIC_CODES` with its meaning and to this
table, in the same commit.

## Result schemas

`fia.engine-result/1` holds `schema`, `evidence_id`, `evidence_sha256`, `engine` (the manifest),
`started_at`, `finished_at`, `limits`, `status`, `stats`, `warnings`, `artifacts`, `timeline` and,
from 0.2, `elapsed_seconds`. `fia.engine-result/2` adds `diagnostics`. Readers treat
`elapsed_seconds`, `limits.max_seconds` and `diagnostics` as optional, because results written
before 0.2 do not have them.

## Version 1 manifest (`EngineManifest`)

| Required field | `EngineManifest` field | Genesis value / note |
|---|---|---|
| Engine ID | `engine_id` | Dotted, lowercase, validated (`fia.sqlite.synthetic_messages`) |
| Engine Name | `name` | |
| Version | `version` | Semantic version of the engine |
| Supported Evidence Types | `evidence_types` | `sqlite`, `plist` |
| Supported Platforms | `platforms` | `("any",)` for both Genesis engines |
| Permission Manifest | `permissions` | `("read:working_copy",)`, the only permission that exists |
| Output Schema | `output_schema` | `fia.engine-result/1` |
| Limitations | `limitations` | Stated per engine and copied into every report |
| Test Status | `test_status` | `synthetic-data-only` |
| License | `license` | `Apache-2.0` for FIA engines |
| Protocol version | `protocol` | `fia.engine/1` |
| Resource Requirements | `Limits` (runner-supplied) | Row cap, text cap, plist size, node and depth caps, output budget in bytes, time |
| Provenance | `Provenance` on every artifact and event | |
| Error Schema | `status` + `warnings` | Structured codes need version 2 |
| Integrity Information | Custody `analysis.completed` (result SHA-256, working copy verified) | |

## Obligations

1. **Read-only.** Open the working copy read-only (SQLite: `mode=ro&immutable=1`,
   `PRAGMA query_only`). The runner re-hashes the working copy before and after every engine and
   stops the analysis if it changed.
2. **No side effects.** No writes, network, subprocesses or environment reads. Adapter engines
   (below) are the one exception: they start their configured tool, with the runtime in
   `fia/engines/external.py`, and write only inside a private workspace they remove. A
   workspace they cannot remove is reported as `tool.workspace_left`, never as an exception
   that would replace the result.
3. **Bounded.** Respect `Limits`. Report truncation as a warning and `partial` (in version 2,
   as a `limit.*` diagnostic).
   `max_plist_nodes` counts every node visited, containers included. A structure referenced from
   several places counts each time it is reached, so shared references cannot multiply the work.
   A plist branch nested deeper than `max_plist_depth`, or whose displayed key path would be
   longer than `max_text_chars` characters, is skipped before its key path is built. It counts
   as one node, is reported in one summary warning per limit, and its siblings are still read.
   Keys are never cut: the locator must name a location that exists in the evidence. A
   dictionary's keys are converted to text and sorted once per run, however often the
   dictionary is referenced. A key whose text cannot fit is neither converted nor sorted: the
   text of a `bytes` key is its repr, at least its length plus 3 characters, so a longer key is
   skipped without converting it. The text of a `bytes` key that can fit is made once per key
   object and kept only when it fits, so dictionaries that share one key object share its text.
   Other keys are text already or have short text (numbers, dates, UIDs). This bounds the
   memory one value can use, since a binary plist can repeat one long key at every level, and
   the work each visit of a shared structure adds.
   `max_output_bytes` (default 48 MiB) is a budget for the bytes the run's artifacts, timeline
   events and warnings take in the result file. Engines charge each item with `stored_size`,
   which measures it exactly as the result file will hold it, before keeping it, so long keys,
   JSON escapes and a value reached many times all count. A result therefore stays under the
   64 MiB result limit by construction. When the budget runs out, the engine stops, keeps what
   it has and reports `partial` with a warning. One value cannot use up the budget by itself:
   text and binary values are cut to `max_text_chars` characters or bytes first, with a warning.
   SQLite text and BLOB cells are cut inside SQLite. Text is read as raw bytes (`CAST AS BLOB`)
   because SQLite's text functions stop at the first NUL character; it is decoded in the
   database's encoding (`PRAGMA encoding`, UTF-8 or UTF-16, recorded as `text_encoding` in the
   stats) and cut to `max_text_chars` characters without splitting one. SQLite still reads a
   whole cell into its own memory (KI-021).
4. **Provenance.** Every artifact and event carries a locator that lets an examiner find the
   exact source: `{"table": ..., "rowid": ...}` for SQLite, and `{"key_path": [...]}` for plists,
   a list of dictionary keys (text) and array indexes (integers). The list form is exact. The
   readable `/a/b` string in the artifact data is for display and is ambiguous when a key
   contains `/`.
5. **Exact values.** Keep stored values and their types. Wrap values JSON cannot hold:
   `{"blob_base64": ...}`, `{"undecodable_text_base64": ...}` and `{"real_non_finite": "inf"}`.
   Text is `undecodable_text_base64` when the characters kept contain bytes that are not valid
   in the database's encoding; invalid bytes past the cut do not change how the kept part is
   labelled. An undecodable value keeps all the bytes read for it (at most four per character
   kept), so the invalid bytes are in what is stored.
6. **Extraction only.** Set `classification` to `extracted`. Do not infer meaning.
7. **Timestamps.** Keep the raw value and its format in `original`. Normalize to UTC ISO 8601 in
   `timestamp_utc`, or `null` when the value is missing or implausible (outside 1970–2100).
8. **Deterministic IDs.** `stable_id(evidence_sha256, engine_id, <locator value>)`, so a re-run
   gives the same IDs. Changing the locator format changes the IDs and needs a new engine version
   (the plist engine went to 0.2.0 for the list form).

## Adding an engine

Follow `.claude/skills/fia-parser-development/SKILL.md`: write synthetic fixtures first, then
tests (normal, corrupt, unsupported, limits, read-only), then the engine, then register it in
`fia/engines/__init__.py`. A new engine uses version 2 and checks `context.stop_reason()`
between units of work. An independent review is required before merge.

## Adapter engines (external tools)

An adapter runs a pinned third-party tool and turns its output into FIA artifacts (ADR-0006,
runtime decisions in ADR-0008). The first is `fia.adapter.ileapp.account_data`
(`fia/engines/ileapp_accounts.py`). An adapter:

- has a `tool` attribute naming the tool it needs. `analyze` runs it only when that tool is in the
  examiner's tools file (`analyze --tools FILE`, schema `fia.tools/1`: absolute `python` and
  `script` paths per tool, nothing else; UTF-8, with or without a byte-order mark; `python` must
  be a program, not a `.bat` or `.cmd` file). In JSON a backslash starts an escape (`\t` is a
  tab), so Windows paths need each backslash doubled or forward slashes (`C:/fia-tools/...`).
  Without that entry the adapter does not run and writes no result. The tools reach the engine as
  `EngineContext.tools`.
- uses version 2 with `cancellation: "process-kill"` and `partial_results: "discard"`, and records
  the tool's name, version, commit, URL and license in `upstream`.
- checks the input itself, read-only, before starting anything (`input.unsupported` for input the
  tool's parser cannot read), and checks the installed tool against its pin
  (`tool.missing`, `tool.version_mismatch`) before starting it.
- runs the tool with `run_tool`: an argument list, never a shell; the tool's own environment; a
  scrubbed environment whose home and temporary folders are in the workspace; a copy of the
  working copy; stopped on deadline, cancellation or excessive output.
- validates the tool's output against the pinned schema and reports every failure with a `tool.*`
  code. The exit code is not trusted alone.
- names the tool's output in the locator (`tool`, `tool_version`, `tool_commit`, `parser`,
  `method: "external-tool"`, the output table and row, and the tool's source path).

Tests run the adapter against a stand-in that mirrors the pinned release. The real release is
run on synthetic data whenever the pin changes, and its output is compared with the stand-in
(`docs/memory/TEST_RESULTS.md`).
