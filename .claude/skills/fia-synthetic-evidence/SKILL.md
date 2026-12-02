---
name: fia-synthetic-evidence
description: Create synthetic, clearly fake test evidence for FIA (SQLite, plist and future formats). Use whenever a test, demo, bug report or training example needs evidence. Never use real data.
---

# FIA synthetic evidence

**Goal.** Realistic structure, zero real personal data, deterministic content.

**Scope.** `fia/synthetic.py` and per-test fixtures created in temporary directories.

**Inputs.** The structure to imitate (from public documentation, never from a real extraction).

**Steps.**
1. Mark the data as synthetic inside the file (for example, a `fia_synthetic` table or a
   `FIASyntheticNotice` key).
2. Use fictitious names and reserved values (555-01xx phone numbers, `example.com`, `SYNTHETIC-*`
   identifiers).
3. Use fixed timestamps and values so results are reproducible.
4. Include edge cases on purpose: missing values, hostile strings (`<script>`), odd encodings, and
   boundary dates.
5. Generate files at test time into temporary directories. Do not commit binary fixtures unless
   they are needed for byte-exact regression, and then document how they were made.

**Constraints.** No copying from real devices, public leaks or other people's datasets. Never
include anything that could identify a real person.

**Outputs.** Generator functions and fixtures that tests create on the fly.

**Quality bar.** A reviewer can confirm at a glance that the data is fake.

**Permissions.** Repository files; temporary directories.

**Stop when.** A test seems to need real data. Ask the owner; the answer is usually a better
synthetic generator.

**Tests.** Every FIA test uses this data; `fia.synthetic` is exercised by the vertical slice test.
