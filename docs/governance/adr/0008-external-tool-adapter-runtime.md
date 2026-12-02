# ADR-0008: External tool adapter runtime

- Status: Accepted (2026-12-02). Implements the design the owner's Phase 0.2 directive requires
  for external engines (§10). Amended the same day after two independent AI reviews (adapter
  0.2.0; `docs/memory/TEST_RESULTS.md`). Awaiting the owner's review.
- Builds on: ADR-0006 (third-party engines as isolated adapters).

## Context

ADR-0006 decided that third-party parsers run as subprocesses behind FIA adapter engines. The
first adapter runs iLEAPP's `accountData` parser. The pinned iLEAPP release has properties that
shape the runtime:

- It exits 0 when a parser fails, and turns a parser's SQL errors into "no data".
- Besides its machine-readable LAVA output (`_lava_data.lava`, `_lava_artifacts.db`) it writes an
  HTML, TSV and timeline report: 9,975,334 bytes for one parser and five synthetic rows.
- It needs about 30 Python packages, several built from source.
- It is Python, so it reads `PYTHON*` variables and user site-packages unless told not to.

## Decision

`fia/engines/external.py` is the tool-agnostic runtime; each adapter supplies the command line,
the pin, where the input copy goes and how the output is read. The adapter for iLEAPP is
`fia/engines/ileapp_accounts.py`.

| Required (directive §10) | Implementation | Enforced by |
|---|---|---|
| Separate process | `subprocess.Popen` with an argument list, `shell=False`, `stdin` closed, its own session (POSIX) or process group (Windows) | FIA |
| Isolated environment | The tool's own virtual environment, named by the examiner. Python runs with `-E -s -B -X utf8` (ignore `PYTHON*` variables, no user site-packages, no bytecode, UTF-8 text on every platform). The environment is rebuilt from nothing: home, configuration, cache and temporary folders inside the private workspace; `PATH` limited to the tool's environment and the system folders; on Windows the system variables Python needs and a fixed `USERNAME`, never the examiner's. A batch file is refused as the interpreter | FIA |
| Read-only working copy | FIA checks the input itself, read-only, before anything starts. The tool gets a byte copy inside the workspace, never the working copy. The runner re-hashes the working copy before and after every engine | FIA, tested with a tool that modifies its copy |
| Explicit input | `-t fs -i <folder>` with the copy at the path the parser's pattern matches, and a profile that selects that one parser. Archive input types are never used | FIA |
| Restricted output folder | `-o <workspace>/out --custom_output_folder fia_ileapp`. FIA reads only the two LAVA files there, after checking that both folders are real folders and both files regular files: no link is followed (a junction counts as a link), no pipe or device is opened, and the manifest is read only up to its size limit. stdout and stderr are read back through FIA's own handles, never reopened by name. Afterwards FIA removes the workspace, first giving the owner access to read-only folders without following links; a removal that fails is reported as `tool.workspace_left` and the result is kept (KI-030) | FIA for what is read; not enforced by the operating system (KI-028) |
| Execution timeout | The smaller of `Limits.max_seconds` and the manifest's 600 s. On POSIX the whole process group is killed, and also after a normal exit, so nothing the tool started keeps running; the exited tool is left unreaped until then so its group ID cannot be reused. A stop while FIA reads the output is reported as that stop, not as malformed output | FIA. Windows kills only the tool process (KI-027); a process that leaves the group is not stopped (KI-028) |
| Resource limits | The workspace size is checked about once a second while the tool runs, and the output folder after it exits, by a walk that never enters a link or junction. Limit: 2 × input + 2 × `max_output_bytes` + 32 MiB for the tool's own report (measured at about 10 MB), plus 16 MiB for logs. What FIA keeps is bounded by the usual row, text and output limits; a text or BLOB cell longer than 4 bytes per character kept is cut inside SQLite, as bytes, before Python receives it | FIA for disk, to within a second of writes. No memory or CPU cap (KI-028) |
| Structured output validation | LAVA schema version 2; the parser's status `Complete`; exactly one entry, with the pinned table name and column map; the database's UTF-8 encoding and columns; valid UTF-8 text; a row count no larger than the count FIA computes itself with the parser's own join | FIA |
| Provenance tracking | `upstream` (name, version, commit, URL, license). Each locator holds tool, version, commit, parser, `external-tool` method, output table and row. Stats hold the LAVA files' SHA-256, exit code, seconds, expected and returned rows, and where FIA placed the input copy for the tool's search pattern (`input_placed_by_fia`: FIA's choice, not a path read from the device; 0.1.0 put it in each locator as `source_path`) | FIA. The locator names the tool's output row: LAVA does not name the source row. The output files are not kept, so their hashes identify that run only (KI-031) |
| Dependency isolation | The tool is never imported; FIA stays standard-library only. Before starting, FIA checks the release in `data/leapp_config.json` and the commit in the checkout's `.git` against the pin, without running git | FIA. The check proves which release is installed, not that its files are unmodified (KI-029) |
| Network disabled where feasible | Proxy variables point at a closed local port, which stops tools that honour them. The standard library cannot remove network access portably, so FIA does not claim to. The examiner runs analysis on an offline machine or in a network namespace (`unshare --net` on Linux); the recorded real run did | The examiner (KI-028) |

Further rules:

- Which tools exist, and where, is the examiner's explicit configuration: `analyze --tools FILE`
  (`fia.tools/1`, absolute paths only, no other keys, never a secret). Nothing is found on
  `PATH`. An adapter whose tool is not configured does not run and writes no result.
- Results from a stopped run are discarded (`partial_results: "discard"`): a timeout, a
  cancellation or excessive output leaves an error result with no artifacts.
- The exit code is never trusted alone. A parser error, a missing or incomplete status, a
  schema mismatch, more rows than the input has, or no rows when the input has some, is reported
  with its `tool.*` code. Fewer rows than expected is `partial` with a `tool.partial_output`
  warning.
- Timestamps are the tool's. FIA records the raw stored value and converts only what LAVA defines
  as Unix seconds. Values iLEAPP leaves unconverted (0) or blanks (distant past and future) are
  kept raw with `timestamp_utc: null` and an `info` `value.missing` diagnostic.

## Reuse

ALEAPP writes the same LAVA output and needs only a new adapter module: pin, placement, parser
and column map. Plaso and ExifTool need an output reader of their own, and ExifTool is a Perl
program, not a Python script: `ToolInstall` would gain a plain command form. The runtime (stop on
deadline, cancellation or size; scrubbed environment; tools file; version check) is shared.

## Consequences

- Tests run against a stand-in (`tests/fake_ileapp.py`) that mirrors the pinned release's command
  line, LAVA layout, column types and value conversion. The real release was run through the
  adapter on synthetic data and its output compared with the stand-in
  (`docs/memory/TEST_RESULTS.md`). A new release needs a new pin, a new real run and a new
  adapter version.
- The workspace is in the system temporary folder and is removed after every run. A removal
  that fails (on Windows a process can still hold a file; removal retries for 2 seconds there)
  keeps the result and reports `tool.workspace_left`; a crash of FIA itself also leaves the
  workspace behind (KI-030). The first version claimed removal "whatever the outcome"; the
  independent review showed read-only folders left by iLEAPP defeated it.
- Remaining risks are tracked as KI-027 (Windows process tree), KI-028 (no operating-system
  sandbox), KI-029 (installed files not hash-verified), KI-030 (workspace outside the case) and
  KI-031 (the tool's output is not kept).
