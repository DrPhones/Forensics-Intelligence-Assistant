# ADR-0005: Extraction-only engines and classification layers

- Status: Accepted (2026-12-02)

## Context
The owner requires a clear distinction between original evidence, working copy, extracted data,
transformations, analysis, AI inference, hypotheses and examiner-approved findings.

## Decision
Every artifact carries `classification`. Genesis engines emit only `extracted`. Raw values are kept
next to normalized ones (for example, raw timestamp plus UTC ISO). Implausible or missing values
become `null` with a warning; they are never guessed.

## Consequences
- Reports state that they contain no interpretation.
- Later layers (analysis, AI) must create new records with their own classification. They must not
  edit extracted ones.
