# ADR-0006: Third-party engines as isolated adapters; MVT excluded

- Status: Accepted (2026-12-02)

## Context
iLEAPP and ALEAPP (MIT) are the most relevant open mobile parsers. They have large dependency sets
and bundled third-party binaries. MVT's license §3.0 permits use only with the data owner's
explicit consent, which conflicts with warrant-based forensic use. Some tools are GPL.

## Decision
Third-party engines run as subprocesses in their own environments behind FIA adapter engines, on a
copy of the working copy, with timeouts. Their output becomes FIA artifacts with provenance, and
the tool's version and commit are recorded. MVT is excluded from integration. GPL components are
never linked into closed components.

## Consequences
- FIA keeps zero in-process third-party code.
- Adapters are the only place where subprocesses are allowed. Each needs tests on synthetic data
  and an entry in the open-source registry before merge.
