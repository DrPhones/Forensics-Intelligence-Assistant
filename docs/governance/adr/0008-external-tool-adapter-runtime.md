# ADR-0008: External tool adapter runtime

- Status: Accepted (2026-12-02). Implements the design the owner's Phase 0.2 directive requires
  for external engines (§10). Awaiting the owner's review.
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
| Isolated environment | The tool's own virtual environment, named by the examiner. Python runs with `-E -s -B` (ignore `PYTHON*` variables, no user site-packages, no bytecode). The environment is rebuilt from nothing: home, configuration, cache and temporary folders inside the private workspace; `PATH` limited to the tool's environment and the system folders | FIA |
| Read-only working copy | FIA checks the input itself, read-only, before anything starts. The tool gets a byte copy inside the workspace, never the working copy. The runner re-hashes the working copy before and after every engine | FIA, tested with a tool that modifies its copy |
| Explicit input | `-t fs -i <folder>` with the copy at the path the parser's pattern matches, and a profile that selects that one parser. Archive input types are never used | FIA |
| Restricted output folder | `-o <workspace>/out --custom_output_folder fia_ileapp`. FIA reads only the two LAVA files there and removes the workspace afterwards | FIA for what is read; not enforced by the operating system (KI-028) |
| Execution timeout | The smaller of `Limits.max_seconds` and the manifest's 600 s. On POSIX the whole process group is killed | FIA. Windows kills only the tool process (KI-027) |
| Resource limits | The workspace size is checked about once a second while the tool runs, and the output folder after it exits. Limit: 2 × input + 2 × `max_output_bytes` + 32 MiB for the tool's own report (measured at about 10 MB), plus 16 MiB for logs. What FIA keeps is bounded by the usual row, text and output limits | FIA for disk, to within a second of writes. No memory or CPU cap (KI-028) |
| Structured output validation | LAVA schema version 2; the parser's status `Complete`; the pinned table name and column map; the database's columns; a row count no larger than the count FIA computes itself with the parser's own join | FIA |
| Provenance tracking | `upstream` (name, version, commit, URL, license). Each locator holds tool, version, commit, parser, `external-tool` method, output table and row, and the tool's source path. Stats hold the LAVA files' SHA-256, exit code, seconds, expected and returned rows | FIA. The locator names the tool's output row: LAVA does not name the source row |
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
  with its `tool.*` code. Fewer rows than expected is `partial` with a warning.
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
- The workspace is in the system temporary folder and is removed after every run, whatever
  the outcome; only a crash of FIA itself leaves it behind (KI-030).
- Remaining risks are tracked as KI-027 (Windows process tree), KI-028 (no operating-system
  sandbox), KI-029 (installed files not hash-verified) and KI-030 (workspace outside the case).
