# Capability Matrix

Statuses: Planned · Researching · Integrated · Implemented · Tested · Validated ·
Independently Reviewed · Production Ready · Deprecated. "Tested" means automated tests on
synthetic data pass. Nothing is Validated (no scientific validation against reference data) and
nothing is Production Ready.

| Capability | Status | Implementation | Tests | Limitations | Platforms | Version | Deps / License |
|---|---|---|---|---|---|---|---|
| Hash and verify a file against a v1 manifest | Tested (pre-existing) | `evidence_integrity.py` | `tests/test_evidence_integrity.py` | Unsigned manifest | Any (Py ≥ 3.11) | — | stdlib / Apache-2.0 |
| Case creation with authorization record | Tested (review pending) | `fia/case.py`, `fia/model.py` | `test_fia_integrity.py` | Self-declared authorization (KI-009) | Linux tested; Windows pending (KI-010) | 0.1.0.dev0 | stdlib |
| Read-only acquisition into a verified working copy | Tested (review pending) | `fia/evidence.py`, `fia/hashing.py` | vertical slice, integrity, input tests | Single file; SQLite WAL not acquired (KI-008) | Linux tested; Windows pending (KI-010) | 0.1.0.dev0 | stdlib |
| Evidence DNA registry | Tested | `fia/evidence.py` | vertical slice | Review status always `unreviewed` | Linux tested; Windows pending (KI-010) | 0.1.0.dev0 | stdlib |
| Hash-chained chain of custody | Tested (review pending) | `fia/custody.py` | tampering tests | Unsigned (KI-001) | Linux tested; Windows pending (KI-010) | 0.1.0.dev0 | stdlib |
| Engine protocol v1 + static registry | Tested | `fia/engines/base.py`, `__init__.py` | engine tests | No structured codes (use v2) | Linux tested; Windows pending (KI-010) | fia.engine/1 | stdlib |
| Engine protocol v2 (manifest, diagnostics, time and cancellation policies) | Tested (review pending) | `fia/engines/base.py`, `fia/analysis.py` | `test_fia_protocol_v2.py` (rules, policies, mutation-checked) | Cooperative cancellation only stops engines that check; no engine uses v2 yet | Linux tested; Windows pending (KI-010) | fia.engine/2 | stdlib |
| SQLite engine (synthetic messages schema) | Tested | `fia/engines/sqlite_messages.py` | engine tests, regression tests (NUL, empty cells, UTF-16, memory, output budget, undecodable text), time budget, row id, scripts | Synthetic schema only; no deleted-record recovery; no UNC paths (KI-014); SQLite holds a whole cell in its memory (KI-021); time budget cannot interrupt one long built-in call | Linux tested; Windows pending (KI-010) | 0.1.5 | stdlib |
| Generic plist engine | Tested | `fia/engines/plist_generic.py` | engine tests, fuzz, regression tests (shared references, long keys, output budget, key paths, large data values, per-value memory, branch-local limits, shared dictionaries, non-text keys) | No NSKeyedArchiver decoding; `plistlib.load` is not bounded by the time budget or a memory cap (KI-025) | iOS-style plists; Linux tested, Windows pending | 0.2.6 | stdlib |
| Timeline (UTC, raw value kept) | Tested | engines + `fia/report.py` | vertical slice | Ordering only; no correlation | Linux tested; Windows pending (KI-010) | 0.1.0.dev0 | stdlib |
| Provenance on every artifact and event | Tested | `fia/model.py`, engines | vertical slice, report provenance check | — | Linux tested; Windows pending (KI-010) | 0.1.0.dev0 | stdlib |
| JSON + static HTML report | Tested | `fia/report.py` | vertical slice, XSS test | Not a judicial report format | Linux tested; Windows pending (KI-010) | fia.report/1 | stdlib |
| Read-only independent verifier | Tested (review pending) | `fia/verify.py` | integrity tests | Local trust only | Linux tested; Windows pending (KI-010) | 0.1.0.dev0 | stdlib |
| Synthetic evidence generator | Tested | `fia/synthetic.py` | all FIA tests | Two formats | Linux tested; Windows pending (KI-010) | 0.1.0.dev0 | stdlib |
| Environment audit | Tested | `scripts/environment_audit.py` | `test_environment_audit.py` | Run on the container only (KI-002) | Linux/Windows/macOS | 1 | stdlib |
| External tool runtime (adapters) | Tested (review pending) | `fia/engines/external.py`, `analyze --tools` | `test_fia_ileapp_adapter.py`; mutation results, including the guards Linux cannot exercise, in TEST_RESULTS.md | No operating-system sandbox: no network, memory or CPU cap (KI-028); Windows stops only the tool process (KI-027); pin check is metadata-only (KI-029) | Linux tested; Windows pending (KI-010, LV-010) | ADR-0008 | stdlib / Apache-2.0 |
| iOS accounts via iLEAPP `accountData` (adapter) | Tested on synthetic data with the real pinned release (review pending) | `fia/engines/ileapp_accounts.py` | `test_fia_ileapp_adapter.py` against a stand-in (also run as an unprivileged user); contained real runs in `TEST_RESULTS.md`; two independent AI reviews, findings fixed or tracked | One acquired `Accounts3.sqlite`, not a full extraction; locators name iLEAPP's output row; times truncated to whole seconds by iLEAPP | Linux tested; Windows pending (LV-010); real device data pending (LV-006) | 0.2.0, iLEAPP 2026.5.0 `93393a6` | iLEAPP MIT (run, never imported) |
| Android accounts via ALEAPP `accounts_de` (adapter) | Planned | `docs/architecture/ALEAPP_ADAPTER_PLAN.md` | — | Not installed or run | Android | — | ALEAPP MIT |
| AI / agents in the product | Planned | — | — | — | — | — | — |

\* "Independently Reviewed" is by the `fia-independent-reviewer` agent in this session (see
TEST_RESULTS.md). It is not an independent human review, which release gates require.
