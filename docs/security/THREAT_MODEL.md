# FIA Threat Model (Genesis scope)

Scope: the `fia` CLI and case directory on an examiner's workstation, the development process
(Claude Code, agents, plugins, CI), and the public repository. It is reviewed whenever a trust
boundary changes (new engine type, network feature, UI, model provider, multi-user storage).

## Assets

| Asset | Why it matters |
|---|---|
| Original evidence | Must never change; the integrity of the whole case rests on it. |
| Working copies | The only input to engines. Tampering would falsify results. |
| Custody log | Proves what was done, by whom, when, and to which bytes. |
| Results and reports | What a court or client sees. They must trace to evidence. |
| Case data confidentiality | Personal data of third parties. |
| Repository and release integrity | Users run this code on real evidence. |
| Private strategy and IP | Must stay out of the public repository (`docs/governance/PUBLIC_SCOPE.md`). |

## Trust boundaries

```text
[TB1] Evidence content ──► FIA parsers        Evidence is hostile input (crafted SQLite/plist, huge files, odd names)
[TB2] Examiner/CLI     ──► case directory     The examiner is trusted to act, not to be infallible
[TB3] Case directory   ──► verifier           Files may have been edited outside FIA
[TB4] Engines          ──► core               Engines are code we review; external tools run by adapters are less trusted
[TB5] Dev agents/plugins ──► repository       AI output and plugin text are untrusted until reviewed
[TB6] Repository       ──► public/CI          Anything committed may be published
[TB7] FIA              ──► network/models     None in Genesis; any future call is a boundary crossing
```

## Threats and mitigations

| ID | Threat | Boundary | Mitigation in Genesis | Residual risk |
|---|---|---|---|---|
| T1 | Crafted file crashes or hangs a parser | TB1 | Content-based type detection; SQLite read-only + immutable; plist size and depth limits, and a node limit that counts every visited node so shared references (DAGs) stay bounded; a plist branch deeper than the depth limit or under a key path longer than the text limit is skipped before its key path is built, and the rest of the file is still read; each dictionary's keys are converted and sorted once per run, a key too long to fit is neither converted nor sorted, and the text of a `bytes` key is made once per key object and kept only when it fits, so shared references and dictionaries that share one key cannot repeat that work or multiply that text; XML entity declarations rejected by `plistlib`; row caps; text/BLOB cells cut inside SQLite, with text read as bytes so a NUL cannot hide the rest; empty cells handled; an output budget in result-file bytes that counts everything stored (key paths, JSON escapes, repeated values), so a small crafted file cannot multiply result size; memory grows with the budget (about 0.6 GB measured for a 48 MiB result) and with the file size, up to the 64 MiB plist limit (KI-025); invalid text kept as bytes; the analysis boundary turns exceptions, unknown statuses, output JSON cannot hold and results over 64 MiB into `error` and continues; a time budget (`Limits.max_seconds`) that interrupts SQLite and stops the plist walk at the deadline, keeping what was read; locators use SQLite's real row id even when a column is named `rowid` (KI-026); fuzz test on 200 random binary plists | A time budget stops SQLite and plist reads at the run's deadline, but not one long built-in call. SQLite reads a whole cell into its own memory (KI-021). `plistlib` holds the whole parsed file in memory (KI-025). Memory use not capped by the OS. |
| T2 | Analysis modifies evidence | TB1/TB2 | Source opened only for reading; working copy is chmod read-only; engines get only the working copy; hash before and after each engine; analysis stops and logs `integrity.failed` on a mismatch | Root or an administrator can still write. Read-only is a guard, not a security boundary. |
| T3 | Source changes during acquisition | TB2 | Hash before copying, hash of the bytes read, fresh hash of the copy, size and mtime before/after; any difference aborts and registers nothing | A change with identical size and mtime between the first hash and the copy is caught by the hash comparison. |
| T4 | Results or reports edited or planted after the fact | TB3 | Each result and report hash stored in a custody event; `report` refuses tampered results and re-hashes every working copy first; `verify` flags any mismatch and any file in `evidence/`, `results/` or `reports/` that nothing records; only FIA's own temp-file names in the folders FIA writes them to, and desktop metadata, are a warning instead, and a link is never one | An attacker who rewrites files *and* rebuilds the whole custody chain is not detected locally (T5). Such an attacker can also make `verify` and `report` read a very large file the chain records (KI-023). |
| T5 | Custody log rewritten, truncated or deleted | TB3 | Hash chain with sequence numbers; the first event must be `case.created`; every writing command checks the chain under the lock before changing any file; a deleted log blocks all writes; the report's head hash must equal the event before its own record; `verify --expected-head` checks a head hash kept outside the case | Truncation that removes only events without files (for example `integrity.failed`) is caught only with `--expected-head`. A fully rebuilt chain is not detected without an external head. No signatures yet (KI-001). |
| T6 | Path traversal or symlink tricks | TB1/TB2/TB3 | Symlink and non-regular sources refused; source inside the case refused; files opened with `O_NOFOLLOW` and `O_NONBLOCK` and checked to be regular after opening, so a swapped link or FIFO is refused without blocking; registry entries validated (hex `evidence_id`, fixed stored paths); `CaseLayout.resolve` and `CaseLayout.relative` refuse any case path that escapes the case or passes through a link or `..`, so FIA never records one path while using another, and `verify` reports such a path as a failed check; `evidence/`, `results/` and `reports/` must be real directories, not symbolic links or Windows junctions, with real paths inside the case, and `report` checks its paths before writing; untrusted names never used in paths; cleanup after a failed acquisition removes only the files that run creates, by name, refuses a folder that has become a link and leaves anything else in place | Windows has no `O_NOFOLLOW`; there the earlier link check is the only guard (KI-010 until Windows CI runs). A junction planted in advance is refused since the Windows review (W-H1); one swapped in during a command is a race (KI-017). Path spellings with `\\?\` or `\\localhost\C$` are compared as text in the source-inside-case check (KI-035). A folder swapped for a link between the cleanup's check and its unlink calls could still lose files with FIA's fixed names; this needs concurrent local write access to the case. |
| T7 | Report used for XSS when opened in a browser | TB1 | All values HTML-escaped; CSP `default-src 'none'`; no scripts or remote resources; test with `<script>` content | — |
| T8 | Processing outside the authorization | TB2/TB3 | Authorization recorded at case creation (an expired one is refused); type scope and expiry checked on `add` and `analyze`; `case.json` hash bound to the `case.created` event, so an edited scope or expiry is refused | Authorization is self-declared by the examiner; it is not verified against an issuing authority. |
| T9 | Concurrent writers corrupt the case | TB2 | Exclusive lock file; every integrity check that guards a write runs under the lock; atomic writes (temp file, fsync, rename); `verify` warns when a lock is present | A crashed run leaves a lock that must be removed by hand after review (deliberate). `verify` takes no lock, since that would write to the case. |
| T10 | Evidence or case data leaks through tools or AI | TB5/TB7 | Development uses synthetic data only; agents have no case access; plugins and MCP must never receive evidence; FIA makes no network calls | Depends on discipline on the owner's machine (see the evidence handling policy). |
| T11 | Secrets committed | TB6 | No secrets used by FIA; `.gitignore` excludes local case and env files; settings deny reads of `.env` files | No automated secret scanner in CI yet (KI-007). |
| T12 | Malicious or careless dependency | TB4/TB6 | Zero runtime dependencies; CI actions pinned by SHA; third-party tools only as isolated adapters after review | — |
| T13 | Prompt injection via repository or plugin text | TB5 | Owner rules outrank skills; tool output treated as data; independent review of sensitive changes | Model behaviour cannot be fully guaranteed. |
| T14 | Misuse of FIA against people without authority | — | Authorization record required; no device-unlock, bypass or covert-collection features; capabilities with misuse potential stay out of the public repository | Open source can be forked; misuse controls are procedural. |
| T15 | Error messages leak paths or data, or crash the CLI | TB2 | CLI prints a single error line without a traceback, including for unexpected exceptions (exit 2); output that a console cannot encode is escaped instead of crashing; engine exceptions are recorded by type only; SQLite error text is capped; the environment audit keeps a tool's output only when it succeeds and replaces the home path and user name | Error lines include file paths the examiner supplied. |
| T16 | A malicious, compromised or misbehaving external tool (iLEAPP) corrupts evidence, lies in its output, hangs, floods the disk or uses the network | TB4 | Tool pinned by release and commit and refused otherwise; started only from the examiner's tools file, with an argument list and no shell; Python `-E -s -B -X utf8`; environment rebuilt with home and temp inside a private workspace and proxies pointed at a closed port; the tool gets a copy, never the working copy, and the working copy is re-hashed after the run; the process group is killed at the deadline, on cancellation and after a normal exit; the workspace size is checked about once a second and the tool stopped past the limit; FIA reads only real folders and regular files there (no link followed, no pipe or device opened, sizes bounded) and stdout and stderr through its own handles, so a tool cannot make it hang or read without end; the output is validated against the pinned LAVA schema and the row count FIA computes itself; results from a stopped run are discarded; the workspace is removed without following links, and a failed removal is reported (`tool.workspace_left`) (ADR-0008) | No operating-system sandbox: the tool can use the network, unbounded memory and CPU, and write wherever its user may (KI-028), so real evidence is analysed offline or in a network namespace. Windows stops only the tool process (KI-027); a process that leaves the group is not stopped (KI-028). The tool's output is not kept, so its hashes identify one run (KI-031). The pin check reads metadata, not file hashes (KI-029). A tool that returns plausible wrong values within the schema is not detected; its parser output is the tool's claim, labelled with its provenance. |

## Agent and engine permissions

| Actor | May | May not |
|---|---|---|
| Engine | Read the working copy it is given | Write anywhere, use the network, start processes, read the environment |
| Adapter engine | Read the working copy; copy it into a private workspace; start its pinned, examiner-configured tool there with a scrubbed environment; read the tool's output | Pass the working copy itself to the tool; use a shell; find tools on `PATH`; keep results from a stopped run |
| External tool (run by an adapter) | Read its copy of the input; write in the workspace | Nothing else is intended, but only the scrubbed environment, the copy, the size checks and the timeout enforce it (KI-028) |
| Analysis runner | Write results and custody events in the case | Modify working copies or originals |
| Verifier | Read the case and originals | Write anything |
| `fia-forensic-engineer` agent | Edit repository code and tests; run tests on synthetic data | Access real cases; approve its own sensitive changes; push |
| `fia-independent-reviewer` agent | Read and run tests | Edit files |
| `fia-license-auditor` agent | Read and fetch public sources | Edit files; install anything |
| Plugins / MCP | Operate on code and docs | Receive evidence, case details or secrets |

## Evidence handling policy (read without modifying)

1. Originals are opened read-only and only to hash and copy them; their content is never
   modified. Reading may still update the access time (atime): FIA asks Linux not to
   (`O_NOATIME`) when the file's owner runs it, and other systems may update it. Prefer
   write-blocked media or read-only mounts for real evidence. FIA's checks do not replace them.
2. All processing happens on the working copy. Its hash is verified before and after every
   engine.
3. Never open evidence with a tool that may write (a SQLite browser without read-only mode, an
   editor). Never let an AI agent or plugin read real evidence.
4. Development, tests, demos, bug reports and training use synthetic data only.
5. Keep cases outside the repository (`.gitignore` excludes `cases/` and `*.fia-case/`).
6. A hash proves the bytes are unchanged. It does not prove that collection was lawful or that a
   conclusion is right.
