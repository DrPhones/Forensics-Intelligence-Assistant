# ADR-0002: Static engine registry, no dynamic plugin loading

- Status: Accepted (2026-12-02)

## Context
The owner asks for a plugin architecture and replaceable engines. Loading engine code at runtime
from paths or entry points would let any file on disk execute inside the evidence-handling
process.

## Decision
Engines implement the `Engine` protocol and are listed in a static tuple in
`fia/engines/__init__.py`. Adding an engine is a reviewed code change. Third-party tools run as
separate processes behind adapter engines (ADR-0006).

## Consequences
- Default deny: no code runs unless it was reviewed into the repository.
- An engine maintained outside this repository would need an explicit, signed registration
  mechanism. That needs a future ADR.
