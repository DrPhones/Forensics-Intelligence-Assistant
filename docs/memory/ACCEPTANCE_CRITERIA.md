# Phase Zero Acceptance Criteria

Unmet criteria are listed as such, with the reason and what completes them.

| # | Criterion | Status | Evidence |
|---|---|---|---|
| 1 | Current repository audited | Met | GENESIS_REVIEW.ar.md §1; baseline tests 6/6 on Python 3.11.18 and 3.13.18 at `dcc98a6` |
| 2 | Existing functionality preserved | Met | `evidence_integrity.py` and its tests unchanged; FIA manifests verified by it (`test_manifests_verify_with_the_original_integrity_tool`) |
| 3 | Required tests pass, or failures documented | Met (Linux) | 122 tests on Python 3.11 and 3.13 and as `nobody`; mutation check 78/78 (TEST_RESULTS.md). Windows CI pending push (KI-010) |
| 4 | Actual engineering constitution | Met | `docs/governance/CONSTITUTION.md` |
| 5 | Twenty decisions documented | Met | Kept in the owner's private repository |
| 6 | Resumable engineering memory | Met | `CLAUDE.md`, `AGENTS.md`, `docs/memory/` |
| 7 | Open-source registry | Met | `docs/registries/OPEN_SOURCE_REGISTRY.md` |
| 8 | Skills, Plugins and MCP registry | Met | `docs/registries/TOOLING_REGISTRY.md` |
| 9 | Clear engine contracts | Met (v1 and v2) | `docs/architecture/ENGINE_PROTOCOL.md`, `tests/test_fia_protocol_v2.py` |
| 10 | Initial unified data model | Met (initial) | `docs/architecture/DATA_SCHEMA.md` |
| 11 | Threat model | Met | `docs/security/THREAT_MODEL.md` |
| 12 | Synthetic test data | Met | `fia/synthetic.py` |
| 13 | A real working forensic path | Met | `python -m fia init/add/analyze/report/verify` (vertical slice test and CLI test) |
| 14 | Proof that originals were not modified | Met | Byte and mtime comparison in the vertical slice test; `verify` re-hashes originals |
| 15 | Provenance for results | Met | Provenance on every artifact and event; report provenance check |
| 16 | Chain of custody | Met (unsigned) | `fia/custody.py`; KI-001 |
| 17 | Verifiable report | Met | Report hashes in custody; `verify` checks them |
| 18 | Invalid input handled | Met | `test_fia_integrity.py`, `test_fia_engines.py`, `test_fia_regressions.py` (crafted registry, shared-reference plists, long keys, NUL, empty and invalid text, oversized output, deep JSON, links and `..` in case paths, non-UTF-8 source paths) |
| 19 | No secret leakage | Met as far as checked | No secrets used; canary test on the environment audit; grep of the diff for key patterns (TEST_RESULTS.md). No CI secret scanner (KI-007) |
| 20 | No unproven claims | Met as far as reviewed | Statuses use "Tested"; nothing marked Validated or Production Ready |
| 21 | Capability matrix updated | Met | CAPABILITY_MATRIX.md |
| 22 | NEXT_ACTION.md updated | Met | NEXT_ACTION.md |
| 23 | Phase handover report | Met | HANDOVER.md, GENESIS_REVIEW.ar.md |

## Phase Zero tasks that are only partly done

| Task | Gap | Completes it |
|---|---|---|
| B. Environment audit | The owner's machine not audited | KI-002 |
| C. Tooling bootstrap | Plugins registered and vetted, not installed (no `/plugin` in the cloud session) | KI-004 |
| H. Testing | Property-based tests not added (no third-party library; seeded fuzzing used instead) | Decide on Hypothesis as a dev-only dependency (owner approval) |
| J. Commit | Committed locally; not pushed | Owner approval to push (KI-012) |
