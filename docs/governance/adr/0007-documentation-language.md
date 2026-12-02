# ADR-0007: Engineering docs in English, owner reports in Arabic

- Status: Proposed (2026-12-02). The owner may change it.

## Context
The owner asks for Arabic reports and communication, English code and identifiers, and
gradually bilingual documentation. The existing repository documentation is in English. The open
core targets international academic contributors.

## Decision
Engineering documents (architecture, protocols, registries, memory files) are in English so that
any model or contributor can resume work. Phase reports and handover summaries for the owner are
in Arabic (for example `docs/memory/GENESIS_REVIEW.ar.md`). Arabic user documentation starts with
the first user-facing release.

## Consequences
One language per engineering document avoids translations drifting apart. The owner reads Arabic
summaries and can request Arabic versions of any document.
