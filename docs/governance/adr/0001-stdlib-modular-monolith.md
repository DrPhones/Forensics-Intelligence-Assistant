# ADR-0001: Python standard-library modular monolith for Genesis

- Status: Accepted (2026-12-02)

## Context
The repository had one standard-library script, CI on Ubuntu and Windows, and no dependencies.
The owner asks for the simplest technology that meets the need, a modular monolith first, and
no Rust or databases before there is a real need.

## Decision
Build the Genesis core as the `fia` package in Python ≥ 3.11 using only the standard library
(`sqlite3`, `plistlib`, `hashlib`, `json`). Use hexagonal boundaries (an engine port, storage
helpers) so that adapters can be added later. Keep `evidence_integrity.py` unchanged.

## Consequences
- No supply-chain surface. It runs on the existing CI matrix without changes.
- No Pydantic or FastAPI yet. Schemas are enforced by code and tests, not by a schema library.
  Revisit when an API or UI starts.
- Performance is adequate for synthetic and small inputs. Large images need dfVFS-class tooling
  via adapters.
