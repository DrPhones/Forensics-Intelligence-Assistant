# FIA Universal Data Schema, version 1 (initial)

All records are JSON (UTF-8, no NaN or Infinity). Hashes are lowercase hex SHA-256. Times are UTC
ISO 8601 with a `Z` suffix. Each top-level file carries a `schema` identifier so that readers can
refuse versions they do not know.

| Schema ID | File | Producer |
|---|---|---|
| `fia.case/1` | `case.json` | `fia.case.init_case` |
| `fia.evidence-registry/1` | `evidence/registry.json` | `fia.evidence.add_evidence` |
| manifest v1 | `evidence/<id>/manifest.json` | identical to `evidence_integrity.py` |
| custody event (no schema field; fixed keys) | `custody.jsonl` | `fia.custody.append_event` |
| `fia.engine-result/1` | `results/<id>/<engine>.json` | `fia.analysis.analyze_case` |
| `fia.report/1` | `reports/report.json` | `fia.report.build_report` |
| `fia.environment-audit/1` | stdout | `scripts/environment_audit.py` |

## Entities implemented in Genesis

### Case and Authorization Scope

`case_id`, `title`, `examiner`, `created_at`, `authorization {reference, scope[], valid_until}`.
Every acquisition and analysis checks the scope (evidence types) and the expiry date. A case
cannot be created with an authorization that has already expired. `case.json` is bound to the
custody log: its SHA-256 is recorded in the `case.created` event, and every writing command
refuses a `case.json` that no longer matches.

### Evidence (Evidence DNA)

| DNA field | Registry field |
|---|---|
| Evidence ID | `evidence_id` (derived from case ID and SHA-256) |
| Case ID | `case_id` |
| Source / Original location | `original.path`, `original.name` |
| SHA-256, File size | `original.sha256`, `original.size_bytes` (plus `mtime_ns`) |
| Evidence type | `type` (detected from content, never from the file name) |
| Acquisition method | `acquisition_method` |
| Acquisition timestamp, Examiner | `acquired_at`, `acquired_by` |
| Parent evidence IDs, Transformations | `parent_evidence_ids`, `transformations` (empty: exact copy) |
| Chain of custody | `custody.jsonl` events that reference the `evidence_id` |
| Verification status | Computed on demand by `python -m fia verify` (read-only) |
| Known limitations | `notes` (for example, a WAL-mode database whose `-wal` file was not acquired) |
| Stored locations | `working_copy` and `manifest`, which must equal `evidence/<evidence_id>/working_copy.<ext>` and `evidence/<evidence_id>/manifest.json` exactly; `evidence_id` must be 32 lowercase hex characters. Any other entry makes the whole registry invalid. |
| Review status | `review_status` (`unreviewed`) |
| Engine and parser version | In each engine result and report entry |

### Artifact

`artifact_id`, `kind`, `data`, `provenance`, `classification`.

### Event (timeline)

`event_id`, `timestamp_utc` (or `null`), `original` (raw value, field or key path, format and any
assumption), `description`, `artifact_id`, `provenance`.

### Provenance

`evidence_id`, `evidence_sha256`, `engine_id`, `engine_version`, `locator`.

### Chain of Custody Event / Audit Event

`seq`, `timestamp`, `action`, `actor`, `details`, `prev_hash`, `event_hash`, where
`event_hash = sha256(canonical_json(event without event_hash))`. The first event must be
`case.created`; only case creation may start a log. Actions used: `case.created`,
`evidence.acquired`, `evidence.acquisition_aborted`, `analysis.completed`, `integrity.failed`
(including a missing or unreadable working copy, with `actual_sha256: null`), `report.generated`.

### Engine Result and Report

Defined by the schema IDs above. A report includes the custody head hash at generation time,
which must equal the `prev_hash` of its own `report.generated` event, and lists every
`integrity.failed` event in `integrity_events`. The `report.generated` event stores the SHA-256 of
`report.json` and `report.html`. Every file under `evidence/`, `results/` and `reports/` must be
referenced by the registry or by a custody event; the verifier fails on any other file and on
any link. Two kinds are a warning instead, listed by name for the examiner to review and remove.
FIA never reads either kind:

- Desktop metadata: `.DS_Store`, `Thumbs.db` and `desktop.ini` in any ASCII letter case, and
  `._<name>` when a file or folder named exactly `<name>` exists in the same folder.
- Temporary files from an interrupted write of FIA's own, only where FIA writes them:
  - `.<name>.<8 random characters>.tmp` for `report.json` and `report.html` in `reports/`, for
    `registry.json` in `evidence/`, for `manifest.json` in `evidence/<id>/`, and for result
    files in `results/<id>/`;
  - `.working_copy.partial` in `evidence/<id>/`.

Paths stored in a case must not pass through a link or contain `..`; any such path is refused,
and `verify` reports it as a failed check. A result file is at most 64 MiB. A report combines
every result and can be larger, and a result written before that limit existed can be larger
too. `report` and `verify` hash a result or report while streaming it, and load it only when
the hash matches the custody record. They then read it at its own size and hash those bytes
again before parsing them. In `verify`, a file that cannot be read is a failed check.

## Layers of derived data

`classification` keeps these apart from end to end. Genesis produces only `extracted`.

| Value | Meaning |
|---|---|
| (original evidence) | The source. Never modified, never stored in results. |
| (working copy) | Read-only exact copy, the only thing engines read. |
| `extracted` | Values read from the working copy, unchanged apart from normalization recorded alongside. |
| `transformed` | Decoded, converted or joined data, with the transformation recorded. |
| `analytical` | Rule-based or statistical results. |
| `ai_inference` | Model output. Always labelled, never presented as fact. |
| `hypothesis` | A proposed explanation to be tested. |
| `examiner_approved` | A finding an identified examiner accepted. |

## Planned entities (not implemented)

Entity, Relationship, Finding, Hypothesis, Contradiction, Confidence, Capability, Validation
Result, Acquisition Record (separate from the registry entry). These arrive with the phases that
need them. No placeholder code exists for them.

## CASE/UCO mapping

FIA keeps a lean native schema and plans an exporter rather than adopting the ontology
internally:

| FIA | CASE/UCO |
|---|---|
| Case | `case-investigation:Investigation` |
| Authorization | `case-investigation:Authorization` |
| Evidence (original) | `uco-observable:ObservableObject` with `uco-observable:FileFacet` and `uco-types:Hash` |
| Working copy | `uco-observable:ObservableObject` derived via `case-investigation:ProvenanceRecord` |
| Custody event | `uco-action:Action` linked to `case-investigation:ProvenanceRecord` |
| Engine | `uco-tool:Tool` |
| Artifact (message) | `uco-observable:Message` |

The mapping is a design note and has not been validated against the ontology (KI-006).
