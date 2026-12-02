---
name: fia-parser-development
description: Build or change an FIA engine (parser) under the Universal Engine Protocol, with synthetic fixtures and negative tests first. Use for anything under fia/engines/ or a new evidence type.
---

# FIA parser development

**Goal.** Engines that are replaceable, read-only, bounded and fully traceable.

**Scope.** In-process engines in `fia/engines/`. An adapter for an external tool (iLEAPP, ALEAPP)
follows ADR-0006 and ADR-0008, the "Adapter engines" section of `ENGINE_PROTOCOL.md`, and the
iLEAPP adapter as its model: a pin, a stand-in for tests, and a contained real run.

**Inputs.** Target format and its documentation. `docs/architecture/ENGINE_PROTOCOL.md`. A
synthetic fixture plan (`fia-synthetic-evidence`).

**Steps.**
1. Check the open-source registry for an existing parser and its license.
2. Write synthetic fixtures: valid, missing fields, corrupt, unsupported variant, oversized.
3. Write tests: statuses (`ok`, `partial`, `unsupported`, `error`), provenance locators, raw plus
   UTC timestamps, limits, and input unchanged (hash before and after).
4. Implement the engine: open read-only, respect `Limits`, emit `classification="extracted"`, use
   deterministic IDs, and catch only the parser's own error types.
5. Fill every manifest field truthfully, including limitations and `test_status`.
6. Register it in `fia/engines/__init__.py`. Run the full suite. Request an independent review.

**Constraints.** No writes, network, subprocesses or environment reads. No interpretation. Never
guess missing values. No real data in fixtures.

**Outputs.** Engine, fixtures, tests, a manifest with limitations, a capability-matrix row.

**Quality bar.** A fuzz or random-input test does not raise. Every artifact can be located in the
source by its locator.

**Permissions.** Repository files; temporary directories.

**Stop when.** The format can only be tested with real data, the license is unclear, or the engine
would need a capability outside the protocol.

**Tests.** `tests/test_fia_engines.py` patterns; add a new test module per engine.
