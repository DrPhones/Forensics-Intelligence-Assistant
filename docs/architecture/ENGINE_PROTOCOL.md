# FIA Universal Engine Protocol, version 1 (`fia.engine/1`)

Source of truth: `fia/engines/base.py`. This document explains it; if they disagree, the code wins
and this document is a bug.

## Contract

```python
class Engine(Protocol):
    manifest: EngineManifest
    def run(self, context: EngineContext) -> EngineOutput: ...
```

`EngineContext` gives the engine `evidence_id`, `evidence_sha256`, `path` (the read-only working
copy) and `limits`. The engine returns an `EngineOutput`: `status`, `artifacts`, `timeline`,
`warnings`, `stats`.

### Status values

| Status | Meaning |
|---|---|
| `ok` | Extraction completed without warnings. |
| `partial` | Results produced, with warnings (missing values, truncation, limits reached). |
| `unsupported` | The input is valid but not something this engine handles (for example, a different schema). |
| `error` | The input is unreadable or corrupt, or the engine failed. No results are kept. |

The analysis runner is the engine boundary. It turns any of these into an `error` result with no
artifacts, and the run continues with the next engine: an exception from `run`, a status not in
the table above, output that cannot be stored as JSON exactly (bytes, NaN, infinity, mixed-type
keys), and output whose result file would exceed 64 MiB (the limit `report` and `verify` read
back). The built-in engines keep within `max_output_bytes`, so the last case applies only to an
engine that ignores its budget. It records the exception type only, not the message, which could contain paths
or evidence content.

## Manifest fields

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
| Resource Requirements | `Limits` (runner-supplied) | Row cap, text cap, plist size, node and depth caps, output budget in bytes |
| Provenance | `Provenance` on every artifact and event | |
| Error Schema | `status` + `warnings` | A structured error code list is a gap (KI-005) |
| Input Schema | Implicit per evidence type | Formal input schemas are a gap (KI-005) |
| Integrity Information | Custody `analysis.completed` (result SHA-256, working copy verified) | |
| Compatibility Information | Not yet modeled | Gap (KI-005) |

## Obligations

1. **Read-only.** Open the working copy read-only (SQLite: `mode=ro&immutable=1`,
   `PRAGMA query_only`). The runner re-hashes the working copy before and after every engine and
   stops the analysis if it changed.
2. **No side effects.** No writes, network, subprocesses or environment reads.
3. **Bounded.** Respect `Limits`. Report truncation as a warning and `partial`.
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
`fia/engines/__init__.py`. An independent review is required before merge.

## External engines (roadmap 0.2)

External tools (iLEAPP, ALEAPP) will be wrapped by adapter engines that run the tool as a
subprocess in its own environment, on a copy of the working copy, with a timeout. The adapters
convert the tool's output into FIA artifacts and record the tool's name, version and commit in
the manifest. The subprocess is the only exception to "no subprocesses". It is confined to adapter
engines and needs its own ADR.
