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
| LV-006 | iLEAPP adapter on an authorized test iPhone extraction | Needs a lab device and an authorized extraction | 0.2 | Adapter ready (real run on synthetic data passed in the cloud); waiting for an authorized extraction |
| LV-007 | ALEAPP adapter on an authorized test Android extraction | Needs a lab device | 0.2 | Waiting for the adapter |
| LV-008 | USB device communication | Needs a device on USB | Later | Not started |
| LV-010 | Pinned iLEAPP on Windows: install, then run the adapter on synthetic data | Native wheels, process stopping (KI-027) and paths differ on Windows; the CI runner cannot start (KI-010) | 0.2 | Waiting |
| LV-011 | Windows case-store checks from the Windows static review | Junctions, open files, case-only renames, `\\?\` and mapped-drive paths and read-only attributes behave differently on Windows | 0.2 | Waiting |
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

The iLEAPP adapter reads one acquired `Accounts3.sqlite`
(`private/var/mobile/Library/Accounts/Accounts3.sqlite` in the extraction), not a whole
extraction archive: acquire that file as the evidence item. Run analysis offline (KI-028).

Passing: the case verifies, the working copy hash is unchanged, and every artifact carries
iLEAPP or ALEAPP provenance. A sample of results is checked by hand against the device. Real
data never leaves the owner's machine and is never committed.

## LV-010 Pinned iLEAPP on Windows (synthetic data)

Uses synthetic data only. The paths are examples; any folder outside the repository works.

```powershell
git clone https://github.com/abrignoni/iLEAPP.git C:\fia-tools\iLEAPP
git -C C:\fia-tools\iLEAPP checkout --detach v2026.5.0
git -C C:\fia-tools\iLEAPP rev-parse HEAD
py -3.11 -m venv C:\fia-tools\venv-ileapp
C:\fia-tools\venv-ileapp\Scripts\python -m pip install -r C:\fia-tools\iLEAPP\requirements.txt
C:\fia-tools\venv-ileapp\Scripts\python -m pip check
```

`rev-parse` must print `93393a62cfa1b21222252631591f6af52a6efaab`. iLEAPP's `requirements.txt`
picks its bundled Windows wheels by marker; note any package pip builds from source.

Then, from the FIA checkout, with the network disconnected:

```powershell
New-Item -ItemType Directory -Force C:\fia-lv010 | Out-Null
python -c "from pathlib import Path; from fia.synthetic import write_accounts_db; write_accounts_db(Path(r'C:\fia-lv010\Accounts3.sqlite'))"
python -m fia init --case-dir C:\fia-lv010\case --case-id LV010 --title "LV-010" --examiner "<name>" --auth-ref SYNTHETIC --auth-scope sqlite --auth-valid-until 2027-12-31
python -m fia add --case-dir C:\fia-lv010\case --source C:\fia-lv010\Accounts3.sqlite
python -m fia analyze --case-dir C:\fia-lv010\case --tools C:\fia-lv010\tools.json
python -m fia report --case-dir C:\fia-lv010\case
python -m fia verify --case-dir C:\fia-lv010\case
```

`tools.json`: `{"schema": "fia.tools/1", "tools": {"ileapp": {"python":
"C:\\fia-tools\\venv-ileapp\\Scripts\\python.exe", "script":
"C:\\fia-tools\\iLEAPP\\ileapp.py"}}}`. In JSON a single backslash starts an escape (`\t` is a
tab), so write each one twice as above, or use forward slashes (`C:/fia-tools/...`).

Passing: `pip check` is clean; `analyze` prints `fia.adapter.ileapp.account_data: ok (5
artifacts, ...)`; `verify` reports `verified: true`; the timestamps match the Linux run in
`TEST_RESULTS.md`; no `fia-tool-*` folder is left in `%TEMP%`. Also run the adapter tests
(`python -m unittest discover -s tests -p test_fia_ileapp_adapter.py`) and record which, if any,
are skipped. Also on Windows: run the adapter once on a copy of the synthetic database whose
account names are Arabic (the tool runs with `-X utf8`; check the names come back unchanged).
With the real interpreter in a copy of the timeout and cancellation tests (`test_timeout`,
`test_cancellation_stops_the_tool`), note whether `tool.workspace_left` appears or a `fia-tool-*`
folder stays in `%TEMP%` (KI-027, KI-030).

## LV-011 Windows case-store checks (synthetic data)

From the Windows static review (2026-12-02); each check has a known issue. In PowerShell, with a
case made by the vertical slice in `AGENTS.md`:
1. Junctions: `python -B -m unittest discover -s tests -p test_fia_regressions.py -k Junction`.
   The real-junction test must run, not skip, and pass (W-H1, KI-017).
2. Open report: open `reports\report.html` in a program that keeps it open, run `report`, then
   `verify` (KI-032).
3. Case-only rename: rename `results` to `Results`, run `analyze`, `report` and `verify` (KI-033).
4. Paths: a case under `\\?\C:\...`, and one on a mapped drive (`net use Y: \\localhost\C$`),
   each with SQLite evidence through `analyze` (KI-014).
5. Read-only: `attrib +R` on `custody.jsonl`, run `analyze`, then `verify` (KI-036).

Passing: each step either succeeds with `verify` reporting `verified: true`, or is refused with
a clear message and leaves the case as it was. Record each outcome in `TEST_RESULTS.md`.

## LV-008 and LV-009

These are defined when their phase starts.
