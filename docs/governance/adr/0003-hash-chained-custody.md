# ADR-0003: Hash-chained, unsigned custody log

- Status: Accepted (2026-12-02). Amended the same day after the independent review: the first
  event must be `case.created`, and the consequences below were corrected.

## Context
Chain of custody must show what happened to which bytes, in order. The constitution forbids novel,
unreviewed cryptography. Key management is not designed yet.

## Decision
Append-only JSON Lines. Each event holds `seq`, `prev_hash` and
`event_hash = SHA-256(canonical JSON of the event)`. Appends verify the existing chain first. The
report records the head hash at generation time.

## Consequences
- Edits, insertions, reordering and removal of any event before the last are detected.
- Removing events from the end (truncation) leaves a valid shorter chain. The verifier still
  catches it when a removed event recorded a result or report file (that file is then
  unrecorded), but not when the removed events left no file, such as `integrity.failed`. Only a
  head hash kept outside the case catches every truncation: `fia verify --expected-head`.
- Deleting the whole log stops every writing command, because only case creation may start one.
- Someone with write access can rebuild the whole chain. Detection then requires an external
  record of the head hash (KI-001). Signing with a reviewed library (for example Ed25519) and
  external anchoring are deferred to a future ADR with key management.
