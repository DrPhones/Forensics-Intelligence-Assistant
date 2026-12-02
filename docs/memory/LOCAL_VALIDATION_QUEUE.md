# Local Validation Queue

FIA is developed in a cloud session connected to GitHub, with GitHub Actions for Linux and
Windows tests. Work that needs the owner's own machine, a real device or local hardware waits
here. It never blocks cloud work on synthetic data. The cloud session cannot reach the owner's
machine and cannot install plugins, skills or MCP servers on it. Every item below is run by the
owner, or by an agent working on the owner's machine with the owner's approval.

Each item lists why it needs a local machine, the steps, and what counts as passing. Record the
result in `TEST_RESULTS.md` with the date, machine, versions and output.

| ID | Item | Why local | Phase | Status |
|---|---|---|---|---|
| LV-001 | Environment audit | Needs the owner's machine | 0.1 | Waiting (KI-002) |
| LV-002 | Install the vetted plugins and MCP servers | Installs happen on the owner's machine | 0.1 | Waiting (KI-004) |
| LV-003 | Full suite and demo on the owner's Windows machine | Real NTFS, antivirus, OneDrive and long-path settings differ from CI runners | 0.2 | Waiting |
| LV-004 | Offline run | Network can only be cut on a machine the owner controls | 0.2 | Waiting |
| LV-005 | Memory and time on a 16 GB machine | Budgets must hold on the target hardware | 0.2 | Waiting |
| LV-006 | iLEAPP adapter on an authorized test iPhone extraction | Needs a lab device and an authorized extraction | 0.2 | Waiting for the adapter |
| LV-007 | ALEAPP adapter on an authorized test Android extraction | Needs a lab device | 0.2 | Waiting for the adapter |
| LV-008 | USB device communication | Needs a device on USB | Later | Not started |
| LV-009 | Local models (Ollama) and GPU | Needs local hardware | Later | Not started |

## LV-001 Environment audit

Steps, from the repository root in a terminal:
1. `python scripts/environment_audit.py > environment_audit.json`
2. Read the file before sharing it. It must hold no environment values, user name or home path.
3. Share the file with the cloud session (upload it), not its secrets.

Passing: the script exits 0, writes JSON with `"schema": "fia.environment-audit/1"`, and the
owner confirms no private value is in it.

## LV-002 Plugins and MCP servers

Steps: follow the install commands and conditions in `docs/registries/TOOLING_REGISTRY.md`,
in Claude Code on the owner's machine. Read each plugin's row first. Tokens go into the operating
system's environment or credential store, never into the repository or a chat.

Passing: `/plugin` lists each installed plugin. Each MCP server answers one read-only request.
`git status` in the repository shows no new file holding a token.

## LV-003 Windows machine

Steps, in PowerShell from a clone of the public branch:
1. `py -3.11 -B -m unittest discover -s tests -v`, and the same with `py -3.13` if installed.
2. Run the vertical slice in `AGENTS.md` in a folder with an Arabic name, then in a folder under
   OneDrive, then in a path longer than 260 characters.
3. Run `verify` while an antivirus scan is running on the case folder.

Passing: every test passes, every `verify` exits 0, and any difference from CI is recorded as a
known issue with its cause.

## LV-004 Offline run

Steps: disconnect the network, then run the full suite and the vertical slice.

Passing: every test and command gives the same result as online. FIA makes no network call.

## LV-005 Memory and time on 16 GB

Steps: run the slice on the synthetic worst-case files described in `TEST_RESULTS.md`. Record
the peak memory (Task Manager, peak working set).

Passing: peaks stay inside the budgets in `docs/security/THREAT_MODEL.md`, and the machine stays
responsive.

## LV-006 and LV-007 Real authorized extractions

Only on lab devices the owner owns or is authorized to examine, and only with an extraction made
by an authorized, lawful method. FIA never bypasses a device lock or protection.

Steps: add the extraction to a new case with its authorization record, run the adapter, then
`report` and `verify`.

Passing: the case verifies, the working copy hash is unchanged, and every artifact carries
iLEAPP or ALEAPP provenance. A sample of results is checked by hand against the device. Real
data never leaves the owner's machine and is never committed.

## LV-008 and LV-009

These are defined when their phase starts.
