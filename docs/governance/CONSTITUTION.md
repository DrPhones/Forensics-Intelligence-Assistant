# FIA Engineering Constitution

Binding on every contributor, human or AI. Approved by the owner. Changing this document needs
the owner's approval.

## Principles

Evidence First · Open Source First · Security by Design · Privacy by Design · Proof Before
Claims · Test Before Trust · Model Independence · Human Accountability · Sovereignty · Modular
Everything · Continuous Evolution · Engineering Continuity · No Fake Features · Commercial
Sustainability.

## Execution cycle

SPECIFY → RESEARCH → ASSESS → PLAN → IMPLEMENT → TEST → REVIEW → VALIDATE → COMMIT → DOCUMENT

Before any feature: understand the requirement, look for existing solutions, compare
alternatives, check licenses, identify risks, write acceptance criteria, write tests, implement,
test for real, review security and quality, document results, update project state.

## Prohibited

- Fabricating results, passing tests, sources or repositories.
- Fake interfaces, or presenting a mock or stub as production functionality.
- Hiding errors, or deleting, skipping or weakening tests to get past a failure.
- Real private data in tests, fixtures, demos or bug reports.
- Installing dependencies without review.
- Disabling system protections or permission checks (no `--dangerously-skip-permissions`).
- Publishing private IP or commercial components in the public repository.
- Claiming compliance, accreditation or certification without proof.
- Using AI to fill in missing evidence data.
- Bypassing authentication, device locks or protections without authorization; credential theft;
  covert surveillance features.

## Requires the owner's explicit approval

Pushing to GitHub · creating remote repositories · changing the license · publishing private IP
· spending money · renting servers · changing global system settings · deleting important data ·
radical architecture changes · production releases · installing external tools with broad
permissions · sharing private data with an external provider · `git reset --hard`, force push or
rewriting history.

## Evidence rules

1. Never modify original evidence. Work on authorized, verified working copies.
2. Verify hashes before and after processing.
3. Every result carries provenance. Extracted data, transformations, analysis, AI inference,
   hypotheses and examiner-approved findings stay distinct.
4. Forensic work is limited to authorized evidence sources and lawful lab environments.
5. Case evidence never goes to cloud models or external tools without authorization and a written
   policy.

## Review rule

No single agent implements, reviews and approves a sensitive change (evidence handling, custody,
verification, security, licensing). Such changes need an independent review and the owner's
approval. AI review never replaces independent human review at release gates.

## Definition of done

Code plus tests, run for real with the command and its output recorded. Docs updated. Memory files
updated (continuity protocol). Remaining risks and unverified points stated. No claim of success
without evidence.
