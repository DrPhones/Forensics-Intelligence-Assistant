# Third-party agent skills: provenance

Vendored into `.claude/skills/` so they load in every Claude Code session on this repository, including cloud sessions (which load committed `.claude/skills/` but do not install marketplace plugins).

**Retrieved:** 2026-12-01 (UTC), shallow clone of each default branch. Files are byte-identical copies of the pinned commit (verified with `diff -r`); nothing was edited. Licences are in `.claude/third_party_licenses/`.

**Set:** `core` (always-on; this repository has no UI surface)

## Sources

| Repository | Commit | Licence | Paths copied |
|---|---|---|---|
| `DietrichGebert/ponytail` | `ebd8654c2c627f721eb8f9c0d1bd4090a29f9e10` | MIT | skills/ponytail, ponytail-audit, ponytail-debt, ponytail-gain, ponytail-help, ponytail-review |
| `Graphify-Labs/graphify` | `d249de367088771edfe9acbc9613583899cafc89` | Apache-2.0 (+ MIT, NOTICE) | skills/graphify |
| `cobusgreyling/loop-engineering` | `dc4807a6d5c83d1d1b97dab30284b25cca3a7030` | MIT | skills/* (7 skills) |
| `vercel-labs/skills` | `6de9f49a6025650df82d05dabae7a0a5c3f254ad` | MIT | skills/find-skills |

## Security review

- Scanner: NVIDIA SkillSpector v2.13.7, **static analysis only** (`--no-llm`); the LLM semantic stage was NOT_RUN.
- Every source repo scored `DO_NOT_INSTALL` under static rules. Every CRITICAL finding was reviewed by hand and was a false positive: dev/benchmark/CI scripts sending an API key to its own provider (Anthropic, Gemini, GitHub). HIGH findings were concentrated in tests, docs and installers that are not copied here. No exfiltration, concealed binary or hidden instruction was found in the copied skill files.
- Verdict: PARTIAL. Re-scan before every version bump.

## Not carried over (by design)

- **Plugin hooks** are not installed: ponytail's always-on persona (SessionStart/UserPromptSubmit), impeccable's PostToolUse UI check. The skills still work when invoked or triggered by their description.
- Skills that reference `${CLAUDE_PLUGIN_ROOT}` or `../../docs`, `../../resources` (egm-*, taste-skill `gate.mjs`) degrade for those steps only; they are designed for full plugin installs.
- `graphify` and `loop-engineering` skills fetch their CLIs (`graphifyy` from PyPI, `@cobusgreyling/loop` from npm) when used. Those packages were not scanned.

## Excluded

- `openai/codex-plugin-cc`: sends code to OpenAI and needs an OpenAI/ChatGPT credential. Not selected.
- `tashfeenahmed/freellmapi`: a self-hosted app, not a skill. Do not route project code or secrets through free third-party providers.
- Everything else in the requested list is **on demand**: install a specific skill only when a task needs it, after a SkillSpector scan, and add it to this table.

## Precedence

Project instructions (`CLAUDE.md`, repo rules) override these skills. If a vendored skill conflicts with them, the project rule wins.

## Updating

1. Clone the upstream repo at a new commit. 2. Run `skillspector scan <dir> --no-llm --recursive` and review CRITICAL/HIGH findings. 3. Replace the folder wholesale (no local edits). 4. Update the commit in the table above.
