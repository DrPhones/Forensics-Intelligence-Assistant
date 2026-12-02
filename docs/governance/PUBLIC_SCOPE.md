# Public Scope

This repository is FIA's public open core under Apache-2.0. This document says what may be
published here and the check to run before every push. It is the public replacement for the
owner's private IP boundaries, and it reveals none of them.

## What belongs here

- The evidence integrity core, case workflow, custody log and independent verifier.
- The engine protocol, open engines and adapters for open-source tools, with their tests.
- Synthetic evidence generators and fixtures with known ground truth.
- Engineering documentation: architecture, data schema, threat model, ADRs, test results,
  known issues, and the registries of open-source projects and tools.
- Agent configuration that holds no secrets (`.claude/`, `AGENTS.md`, `CLAUDE.md`).

## What never goes here

- The owner's charter, strategy documents, decisions, internal roadmap and IP boundaries.
- Commercial plans, pricing, customers, partners, and details of engines that are not public.
- Private research plans and future innovations the owner has not chosen to publish.
- Capabilities with misuse potential, such as bypassing authentication or device locks, credential
  theft, or covert surveillance.
- Real case data, personal data, secrets, keys, tokens or credentials of any kind.

These live in the owner's private repository. When public work depends on a private decision,
the public document states the engineering rule and leaves out the reason.

## History

The public history starts from `dcc98a6` (the published integrity core). Genesis was developed
first on a branch that also held the private strategy documents. That branch is kept privately
and was never pushed. Its work reached this history as one publication commit without those
documents. Commit IDs from that first history appear in `docs/memory/` as references only. They
are not part of this repository.

## Check before every push

Run all of these from the repository root, with `<base>` set to the remote branch the push
extends (for example `origin/main` for a new branch):

1. `python -B -m unittest discover -s tests` passes. It includes `tests/test_public_scope.py`,
   which allows only known files under `docs/governance/` and checks that internal links resolve.
2. `python scripts/public_scope_check.py --base <base>` reports no finding. It checks every
   commit to be pushed, not only the last tree:
   - every path added or changed under `docs/governance/` against the allowed list;
   - every added line for private keys, tokens and passwords;
   - every author and committer email (only `noreply` addresses);
   - binary and large files, listed for review.
3. Read `git log --stat <base>..HEAD` and the full `git diff <base>..HEAD`.
4. Push only the reviewed branch by name, never with `--force`, and never directly to `main`.

A finding stops the push. Fix the commit before it is published. Once published, history cannot
be taken back.
