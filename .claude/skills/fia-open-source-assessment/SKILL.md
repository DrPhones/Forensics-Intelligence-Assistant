---
name: fia-open-source-assessment
description: Assess a third-party project, skill, plugin or MCP server for FIA (existence, license, maintenance, security, integration path) and record it in the registries. Use before using, installing or copying anything external.
---

# FIA open-source assessment

**Goal.** Use the best open work without license, security or sovereignty surprises.

**Scope.** Engines, libraries, datasets, Claude Code plugins, skills and MCP servers.

**Inputs.** The project URL and the intended use.

**Steps.**
1. Confirm the repository exists. Clone it shallowly into a scratch directory (never into this
   repository) and record the commit and date.
2. Read the license file itself. Flag field-of-use restrictions (such as MVT §3.0), copyleft,
   bundled third-party notices, and missing licenses.
3. Check maintenance (recent commits), dependency weight, and how it would run (prefer a separate
   process behind an adapter).
4. For skills and plugins: run NVIDIA SkillSpector statically, read every hook (event, command,
   network, writes), look for telemetry and opt-outs, and triage HIGH and CRITICAL findings by
   hand.
5. Record the decision (Adapter candidate, Reference, Excluded, Later, Adopt with conditions) in
   `docs/registries/OPEN_SOURCE_REGISTRY.md` or `TOOLING_REGISTRY.md`.

**Constraints.** Never run an install script or project code during assessment. Never send
evidence or private code to a tool under assessment. Licenses are not legal advice; flag them for
counsel.

**Outputs.** Registry entry with commit, license, decision, risks and conditions.

**Quality bar.** Every claim cites a file and line, or says "not verified".

**Permissions.** Read-only; network for public clones and documentation.

**Stop when.** The license is custom or unclear, the project is not found at the stated address,
or adoption would need broad permissions.

**Tests.** Not applicable. The registry entry is the deliverable and is reviewed with the change.
