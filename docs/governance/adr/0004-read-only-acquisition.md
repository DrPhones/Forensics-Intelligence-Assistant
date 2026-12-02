# ADR-0004: Read-only acquisition into a verified working copy

- Status: Accepted (2026-12-02)

## Context
Originals must never change, and analysis must run on authorized working copies with hashes
verified before and after processing.

## Decision
`add` hashes the source, copies it while hashing the bytes read, re-hashes the copy, compares size
and mtime before and after, makes the copy read-only, and writes a manifest in the
`evidence_integrity.py` v1 format. Analysis re-hashes the working copy before and after every
engine. Type detection uses content, never file names. Symlinks, non-regular files and sources
inside the case are refused.

## Consequences
- Three full reads per acquisition. That is acceptable for integrity; revisit for very large
  images.
- A SQLite source in WAL mode is copied as a single file. FIA records a note when the header shows
  WAL mode or companion files exist. Multi-file acquisition is future work.
- The original tool can verify FIA working copies (`python evidence_integrity.py verify`).
