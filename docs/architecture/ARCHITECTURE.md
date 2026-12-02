# FIA Architecture (Genesis, 0.1)

FIA follows an evolutionary modular architecture: a **modular monolith** with
hexagonal boundaries (ports and adapters). Engines are replaceable, and nothing in the domain core
depends on a database, a UI or an AI provider. Services are split out only when a measured need
appears (ADR-0001).

## What exists today

```text
evidence_integrity.py      Original record/verify CLI (unchanged; FIA writes manifests it accepts)
fia/
  model.py                 Domain records: Authorization, Case, Provenance, Artifact, TimelineEvent, EngineOutput
  hashing.py               Streaming SHA-256 and hash-while-copying
  storage.py               Case directory layout, atomic JSON writes, single-writer lock
  case.py                  Create/load a case (authorization recorded at creation)
  evidence.py              Acquisition: type detection by content, read-only source, verified working copy
  custody.py               Hash-chained, append-only chain-of-custody log (JSON Lines)
  engines/
    base.py                Universal Engine Protocol v1 (manifest, context, limits)
    sqlite_messages.py     Engine: FIA synthetic messages schema (SQLite, read-only/immutable)
    plist_generic.py       Engine: generic property-list extractor (binary and XML)
    __init__.py            Static engine registry (no dynamic loading)
  analysis.py              Runs engines; verifies the working copy before and after each engine
  report.py                JSON report (the record) and static HTML rendering
  verify.py                Read-only verification of the whole case
  synthetic.py             Deterministic synthetic evidence
  cli.py, __main__.py      `python -m fia init|add|analyze|report|verify|synthetic`
scripts/environment_audit.py  Read-only environment audit
```

## Data flow of the vertical slice

```text
source file (read-only) ──hash──► acquisition hash
        │ copy + hash bytes read
        ▼
working copy (chmod read-only) ──hash══ must equal acquisition hash ──► manifest.json (v1)
        │                                                               registry.json
        ▼                                                               custody: evidence.acquired
engine (read-only, immutable SQLite / plistlib, resource limits)
        │ verify working copy hash before and after
        ▼
results/<evidence>/<engine>.json  ──sha256──► custody: analysis.completed
        ▼
report.json + report.html  ──sha256──► custody: report.generated
        ▼
verify (read-only): chain, case.json, working copies, manifests, originals, results, report, provenance
```

## Case directory layout

```text
<case>/
  case.json                        case, examiner, authorization (reference, scope, valid until)
  custody.jsonl                    hash-chained events
  case.lock                        present only while a writer runs
  evidence/registry.json           Evidence DNA records
  evidence/<evidence_id>/working_copy.<ext>   read-only exact copy
  evidence/<evidence_id>/manifest.json        evidence_integrity.py v1 manifest
  results/<evidence_id>/<engine_id>.json      engine results with provenance
  reports/report.json, report.html
```

Paths stored inside the case are relative and resolved through `CaseLayout.resolve`, which
refuses any path that leaves the case directory. Untrusted names (such as the original file name)
are recorded as data and never used to build paths.

## Layers and where Genesis code sits

| Layer | Genesis status |
|---|---|
| Experience | CLI only (`fia/cli.py`). No UI. |
| Security & Governance | Authorization checks (scope, expiry), case lock, custody log, read-only verification. |
| Intelligence | Not started. |
| Investigation | Timeline ordering only. |
| Forensic Engine | Engine protocol and two engines. |
| Universal Integration | Port defined (`Engine` protocol). Adapters for external tools come in 0.2. |
| Evidence & Data | Acquisition, working copies, registry, results, reports. Files and JSON, no database. |
| Infrastructure | Local filesystem, Python standard library, CI on Ubuntu and Windows. |
| Research & Validation | Synthetic data generator and the test suite. |

## Ports and adapters

| Port | Today | Planned adapters |
|---|---|---|
| `Engine` (`fia/engines/base.py`) | Two in-process engines; one subprocess adapter, iLEAPP `accountData` (`fia/engines/external.py`, ADR-0008) | ALEAPP `accounts_de` (`ALEAPP_ADAPTER_PLAN.md`); more modules per tool after review |
| Storage (`CaseLayout`, atomic JSON) | Local filesystem | SQLite case index for search; PostgreSQL for the enterprise edition (migration path below) |
| Authorization | `Authorization.check(type, date)` | Role-based examiner identity and signed authorization records |
| Custody | Hash-chained JSONL | Signed events (Ed25519 via a reviewed library, after an ADR) and external anchoring |
| Model provider | None | Model gateway with local-first providers (a later phase). Never part of the domain core. |

## Rules that keep the core replaceable

1. Engines read only the working copy they are given and return data. They never write files,
   call the network, run shell commands or interpret findings.
2. The registry is static; adding an engine is a reviewed code change (ADR-0002).
3. Every artifact and timeline event carries provenance: the evidence ID, the evidence SHA-256,
   the engine ID and version, and a locator (table and row ID, or plist key path).
4. Derived data keeps its layer label (`classification`). Phase Zero produces only `extracted`.
5. The domain model has no dependency outside the standard library.

## Migration path (multi-user and isolated deployments)

The JSON files are the system of record in Genesis. When multi-user access is needed:

1. Add a SQLite index built from the JSON records, without changing them.
2. Introduce a storage port with SQLite and PostgreSQL adapters. Custody stays append-only, with
   database-enforced immutability.
3. Run engines as isolated workers once their cost justifies it,
   without changing the protocol.
