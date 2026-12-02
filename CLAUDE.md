# CLAUDE.md

Forensics Intelligence Assistant (FIA): an evidence-first forensic platform. This repository is
the **public open core** (Apache-2.0). Read [AGENTS.md](AGENTS.md) first. It holds the rules,
commands and continuity protocol that apply to every agent.

## Load only what the task needs

| Task | Read |
|---|---|
| Any session start | `AGENTS.md`, `docs/memory/PROGRESS.md`, `docs/memory/NEXT_ACTION.md`, `docs/memory/KNOWN_ISSUES.md` |
| Evidence handling, custody, verification | `docs/security/THREAT_MODEL.md`, skill `fia-evidence-integrity` |
| New or changed engine | `docs/architecture/ENGINE_PROTOCOL.md`, skill `fia-parser-development` |
| Data model change | `docs/architecture/DATA_SCHEMA.md` |
| Architecture question | `docs/architecture/ARCHITECTURE.md`, `docs/governance/adr/` |
| Third-party code or tool | `docs/registries/`, skill `fia-open-source-assessment` |
| Product scope or priorities | `docs/memory/ROADMAP.md`, `docs/governance/PUBLIC_SCOPE.md` |
| Work that needs a real phone, USB or the owner's machine | `docs/memory/LOCAL_VALIDATION_QUEUE.md` |

## Non-negotiable

- Never modify original evidence. Synthetic data only in development, tests and demos.
- No push, PR, merge, release, license change or new remote repository without the owner's
  explicit approval. No `--dangerously-skip-permissions`.
- No claim of success without the command run and its output.
- No strategy document, private plan, commercial or misuse-sensitive capability in this public
  repository (`docs/governance/PUBLIC_SCOPE.md`).
- Reports to the owner are in Arabic. Code, identifiers and engineering docs are in English.
