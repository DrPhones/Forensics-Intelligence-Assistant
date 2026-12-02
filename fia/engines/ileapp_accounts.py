"""Adapter: iLEAPP's accountData parser on an acquired iOS Accounts3.sqlite (ADR-0006, ADR-0008).

FIA checks the input itself before it starts anything, places a copy of the working copy in a
private workspace where iLEAPP's search pattern finds it, runs the pinned iLEAPP release on that
folder (``-t fs``; never an archive), and reads iLEAPP's machine-readable output (LAVA). iLEAPP
exits 0 even when a parser fails and turns SQL errors into "no data", so the adapter counts the
rows the parser should return and compares.
"""

from __future__ import annotations

import codecs
import contextlib
import hashlib
import json
import shutil
import sqlite3
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from ..model import Artifact, EngineOutput, Provenance, TimelineEvent, stable_id
from .base import (Compatibility, Diagnostic, EngineContext, EngineManifestV2, ResourcePolicy,
                   UpstreamSource, stored_size, to_utc_iso)
from .external import (EXCESSIVE_OUTPUT, ToolInstall, git_head, is_real_dir, is_regular_file,
                       open_tool_file, read_tool_file, remove_tree, run_tool, scrubbed_env,
                       tree_size)

TOOL = "ileapp"
PINNED_VERSION = "2026.5.0"
PINNED_COMMIT = "93393a62cfa1b21222252631591f6af52a6efaab"
PARSER = "accountData"
LAVA_SCHEMA_VERSION = 2
OUTPUT_FOLDER = "fia_ileapp"
OUTPUT_TABLE = "accountdata"
# LAVA column -> iLEAPP's column header, pinned for this release.
OUTPUT_COLUMNS = {"timestamp": "Timestamp", "account_desc": "Account Desc.",
                  "username": "Username", "description": "Description",
                  "identifier": "Identifier", "bundle_id": "Bundle ID"}
TEXT_FIELDS = ("account_desc", "username", "description", "identifier", "bundle_id")
# The tables and columns iLEAPP's accountData query reads (lower case), and the same join.
INPUT_COLUMNS = {"zaccount": {"z_pk", "zaccounttype", "zdate", "zusername",
                              "zaccountdescription", "zidentifier", "zowningbundleid"},
                 "zaccounttype": {"z_pk", "zaccounttypedescription"}}
EXPECTED_ROWS = "SELECT count(*) FROM zaccount, zaccounttype WHERE zaccounttype.z_pk = zaccount.zaccounttype"
# iLEAPP's pattern is '*/mobile/Library/Accounts/Accounts3.sqlite*'.
PLACEMENT = ("private", "var", "mobile", "Library", "Accounts", "Accounts3.sqlite")
JSON_LIMIT = 16 * 1024 * 1024
PROGRESS_STEPS = 10_000
# iLEAPP writes its own HTML, TSV and timeline report next to LAVA; for one parser on synthetic
# data the pinned release wrote 9,975,334 bytes in all (docs/memory/TEST_RESULTS.md).
TOOL_REPORT_ALLOWANCE = 32 * 1024 * 1024
# Beyond the input copy and the output folder's limit: stdout, stderr, profile, home, temp.
WORKSPACE_ALLOWANCE = 16 * 1024 * 1024
# Output cells are read with their type. A text or BLOB cell longer than the window (in bytes,
# :window = 4 bytes per character kept, plus one character) arrives cut inside SQLite as raw
# bytes, so one huge value never has to fit in memory; SQLite's text functions stop at a NUL,
# so the cut is made on the bytes. Shorter cells are read whole and exactly. Column names are
# constants, never taken from the tool's output.
SELECT_ROWS = ("SELECT rowid, " + ", ".join(
    f"typeof({c}), CASE WHEN typeof({c}) IN ('text', 'blob') AND length(CAST({c} AS BLOB)) > "
    f":window THEN substr(CAST({c} AS BLOB), 1, :window) ELSE {c} END" for c in OUTPUT_COLUMNS)
    + f" FROM {OUTPUT_TABLE} ORDER BY rowid LIMIT :rows")


def _diagnostic(status: str, code: str, message: str) -> EngineOutput:
    severity = "warning" if status == "partial" else "error"
    return EngineOutput(status, diagnostics=[Diagnostic(code, severity, message)])


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open_tool_file(path) as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _cell(kind: str, value: object, chars: int) -> tuple[object, bool]:
    """An output cell as kept: text cut to ``chars`` characters, a BLOB as its repr cut the same
    way, anything else as stored; and whether it was cut. A text cell longer than the window
    arrives as UTF-8 bytes: the window holds at least chars + 1 whole characters, so a character
    split at its end is never among those kept. Invalid UTF-8 raises UnicodeDecodeError."""
    if kind == "text":
        if isinstance(value, bytes):
            return codecs.getincrementaldecoder("utf-8")().decode(value, final=False)[:chars], True
        return value[:chars], len(value) > chars
    if kind == "blob":
        text = repr(bytes(value))
        return text[:chars], len(text) > chars
    return value, False


def _open_read_only(path: Path, context: EngineContext) -> sqlite3.Connection:
    connection = sqlite3.connect(path.resolve().as_uri() + "?mode=ro&immutable=1", uri=True)
    connection.set_progress_handler(lambda: context.stop_reason() is not None, PROGRESS_STEPS)
    connection.execute("PRAGMA query_only = ON")
    return connection


class ILeappAccountDataAdapter:
    tool = TOOL
    manifest = EngineManifestV2(
        engine_id="fia.adapter.ileapp.account_data",
        name="iLEAPP accountData (adapter)",
        version="0.2.0",
        parser_version=f"iLEAPP {PINNED_VERSION} {PARSER}",
        evidence_types=("sqlite",),
        input_schema="fia.input.ios.accounts3-sqlite/1",
        capabilities=("account",),
        resources=ResourcePolicy(limits_used=("max_rows", "max_text_chars", "max_output_bytes",
                                              "max_seconds"),
                                 timeout_seconds=600, cancellation="process-kill",
                                 partial_results="discard"),
        license="Apache-2.0",
        limitations=(
            "Runs only when the examiner configures iLEAPP with --tools; it runs the pinned "
            f"iLEAPP {PINNED_VERSION} release ({PINNED_COMMIT[:12]}) and refuses any other.",
            "Reads one acquired Accounts3.sqlite. Full extraction archives are not supported.",
            "Values and timestamp conversion are iLEAPP's; iLEAPP truncates times to whole "
            "seconds and its output does not name the source row, so locators name iLEAPP's "
            "output row, not the database row.",
            "iLEAPP's output files are not kept in the case; their recorded hashes identify "
            "that run's output only, and the pinned release's output differs between runs "
            "(KI-031).",
            "iLEAPP runs as a separate process with a scrubbed environment, but without an "
            "operating-system sandbox: no network or memory cap is enforced (ADR-0008).",
        ),
        compatibility=Compatibility(tested_with=(f"iLEAPP {PINNED_VERSION}",)),
        upstream=UpstreamSource("iLEAPP", PINNED_VERSION, PINNED_COMMIT,
                                "https://github.com/abrignoni/iLEAPP", "MIT"),
        permissions=("read:working_copy", "execute:configured_tool", "write:private_workspace"),
    )

    def run(self, context: EngineContext) -> EngineOutput:
        tool = context.tools.get(TOOL)
        if tool is None:
            return _diagnostic("error", "tool.missing", "iLEAPP is not configured.")
        expected = self._expected_rows(context)
        if isinstance(expected, EngineOutput):
            return expected
        problem = self._check_tool(tool)
        if problem is not None:
            return problem
        workspace = Path(tempfile.mkdtemp(prefix="fia-tool-"))
        try:
            output = self._run_in(workspace, tool, context, expected)
        except BaseException:
            with contextlib.suppress(OSError):
                remove_tree(workspace)
            raise
        try:
            remove_tree(workspace)
        except OSError as error:
            # The folder name is FIA's own random name, not a path; it lets the examiner find it.
            output.diagnostics.append(Diagnostic(
                "tool.workspace_left", "warning",
                f"FIA could not remove its private workspace {workspace.name} in the system "
                f"temporary folder ({type(error).__name__}). It holds a copy of the evidence; "
                "remove it by hand."))
            if output.status == "ok":
                output.status = "partial"
        return output

    @staticmethod
    def _expected_rows(context: EngineContext) -> int | EngineOutput:
        """The rows iLEAPP's query must return, computed by FIA on the working copy, or the
        output that ends the run when the input is not an Accounts3.sqlite."""
        try:
            connection = _open_read_only(context.path, context)
        except sqlite3.Error:
            return _diagnostic("error", "input.corrupt", "The database cannot be opened.")
        try:
            tables = {row[0].lower() for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'")}
            for table, needed in INPUT_COLUMNS.items():
                columns = {row[1].lower() for row in connection.execute(
                    f"PRAGMA table_info({table})")} if table in tables else set()
                if not needed <= columns:
                    return _diagnostic("unsupported", "input.unsupported",
                                       "Not an Accounts3.sqlite: the account tables or columns "
                                       "iLEAPP's accountData parser reads are missing.")
            return connection.execute(EXPECTED_ROWS).fetchone()[0]
        except sqlite3.Error as error:
            reason = context.stop_reason()
            if getattr(error, "sqlite_errorcode", None) == sqlite3.SQLITE_INTERRUPT and reason:
                return _diagnostic("error", reason, "Stopped before the input was checked.")
            return _diagnostic("error", "input.corrupt", "The database is unreadable or corrupt.")
        finally:
            connection.close()

    @staticmethod
    def _check_tool(tool: ToolInstall) -> EngineOutput | None:
        if not (tool.python.is_file() and tool.script.is_file()):
            return _diagnostic("error", "tool.missing",
                               "The configured iLEAPP interpreter or script does not exist.")
        try:
            version = json.loads(read_tool_file(tool.root / "data" / "leapp_config.json",
                                                JSON_LIMIT).decode("utf-8"))["version"]
        except (OSError, ValueError, KeyError, TypeError, UnicodeDecodeError):
            version = None
        commit = git_head(tool.root)
        if version != PINNED_VERSION or commit != PINNED_COMMIT:
            return _diagnostic("error", "tool.version_mismatch",
                               f"The configured iLEAPP is not release {PINNED_VERSION} at commit "
                               f"{PINNED_COMMIT[:12]} (found version {str(version)[:20]!r}, "
                               f"commit {str(commit)[:12]!r}).")
        return None

    def _run_in(self, workspace: Path, tool: ToolInstall, context: EngineContext,
                expected: int) -> EngineOutput:
        input_root, out = workspace / "input", workspace / "out"
        placed = input_root.joinpath(*PLACEMENT)
        for folder in (placed.parent, out, workspace / "home" / ".config", workspace / "tmp"):
            folder.mkdir(parents=True)
        shutil.copyfile(context.path, placed)
        profile = workspace / "fia.ilprofile"
        profile.write_text(json.dumps({"leapp": "ileapp", "format_version": 1,
                                       "plugins": [PARSER]}), encoding="utf-8")
        # -X utf8: the same text encoding on every platform (Windows defaults to its code page).
        argv = [str(tool.python), "-E", "-s", "-B", "-X", "utf8", str(tool.script), "-t", "fs",
                "-i", str(input_root), "-o", str(out), "-m", str(profile),
                "--custom_output_folder", OUTPUT_FOLDER, "-tz", "UTC"]
        size = placed.stat().st_size
        limit = 2 * size + 2 * context.limits.max_output_bytes + TOOL_REPORT_ALLOWANCE
        run = run_tool(argv, workspace, scrubbed_env(workspace, tool.python), context.stop_reason,
                       max_bytes=size + limit + WORKSPACE_ALLOWANCE)
        if run.stopped == EXCESSIVE_OUTPUT:
            return _diagnostic("error", "tool.excessive_output",
                               "iLEAPP kept writing past the output limit and was stopped; no "
                               "results were kept.")
        if run.stopped == "limit.time":
            return _diagnostic("error", "tool.timeout", "iLEAPP did not finish in time and was "
                               "stopped; no results were kept.")
        if run.stopped is not None:
            return _diagnostic("error", run.stopped, "The run was cancelled and iLEAPP was "
                               "stopped; no results were kept.")
        if run.returncode != 0:
            if "ModuleNotFoundError" in run.stderr_tail or "ImportError" in run.stderr_tail:
                return _diagnostic("error", "tool.missing_dependency",
                                   "iLEAPP could not start: a Python dependency is missing from "
                                   "its environment.")
            return _diagnostic("error", "tool.failed",
                               f"iLEAPP exited with code {run.returncode}.")
        folder = out / OUTPUT_FOLDER
        if not (is_real_dir(out) and is_real_dir(folder)):
            return _diagnostic("error", "tool.malformed_output",
                               "iLEAPP wrote no output folder (a link is not accepted as one).")
        if tree_size(folder, limit) > limit:
            return _diagnostic("error", "tool.excessive_output",
                               f"iLEAPP wrote more than {limit} bytes; no results were kept.")
        output = self._read_output(folder, context, expected)
        output.stats = {**output.stats, "tool": "iLEAPP", "tool_version": PINNED_VERSION,
                        "tool_commit": PINNED_COMMIT, "tool_exit_code": run.returncode,
                        "tool_seconds": run.seconds, "expected_rows": expected,
                        # Where FIA put the input copy for iLEAPP's search pattern: FIA's choice,
                        # not a path read from the device.
                        "input_placed_by_fia": "/".join(PLACEMENT)}
        return output

    def _read_output(self, folder: Path, context: EngineContext, expected: int) -> EngineOutput:
        lava_path, db_path = folder / "_lava_data.lava", folder / "_lava_artifacts.db"
        try:
            lava_bytes = read_tool_file(lava_path, JSON_LIMIT)
            lava = json.loads(lava_bytes.decode("utf-8"))
            if not isinstance(lava, dict) or lava.get("lava_schema_version") != LAVA_SCHEMA_VERSION:
                raise ValueError("unexpected LAVA schema version")
            statuses = {module.get("module_status") for module in lava["modules"]
                        if isinstance(module, dict) and PARSER in (module.get("module_name"),
                                                                   module.get("artifact_name"))}
            entries = [entry for group in lava["artifacts"].values() for entry in group
                       if isinstance(entry, dict) and entry.get("artifact_key") == PARSER]
        except (OSError, ValueError, KeyError, TypeError, AttributeError, UnicodeDecodeError):
            return _diagnostic("error", "tool.malformed_output",
                               "iLEAPP's LAVA manifest is missing or not in the expected form.")
        if "Error" in statuses:
            return _diagnostic("error", "tool.failed",
                               "iLEAPP reported an error in its accountData parser.")
        if statuses != {"Complete"}:
            return _diagnostic("error", "tool.malformed_output",
                               "iLEAPP did not report its accountData parser as complete.")
        if len(entries) > 1 or entries and (entries[0].get("tablename") != OUTPUT_TABLE
                                             or entries[0].get("column_map") != OUTPUT_COLUMNS):
            return _diagnostic("error", "tool.malformed_output",
                               "iLEAPP's accountData output does not have the pinned table and "
                               "columns.")
        rows: list[tuple] = []
        if entries:
            try:
                if not is_regular_file(db_path):
                    raise ValueError("not a regular file")
                connection = _open_read_only(db_path, context)
                try:
                    # The window below assumes UTF-8, which the pinned release writes.
                    if connection.execute("PRAGMA encoding").fetchone()[0] != "UTF-8":
                        raise ValueError("encoding")
                    columns = [row[1] for row in connection.execute(
                        f"PRAGMA table_info({OUTPUT_TABLE})")]
                    if set(columns) != set(OUTPUT_COLUMNS):
                        raise ValueError("columns")
                    tool_rows = connection.execute(
                        f"SELECT count(*) FROM {OUTPUT_TABLE}").fetchone()[0]
                    rows = connection.execute(SELECT_ROWS, {
                        "window": 4 * context.limits.max_text_chars + 4,
                        "rows": context.limits.max_rows + 1}).fetchall()
                finally:
                    connection.close()
            except sqlite3.Error as error:
                reason = context.stop_reason()
                if getattr(error, "sqlite_errorcode", None) == sqlite3.SQLITE_INTERRUPT and reason:
                    return _diagnostic("error", reason, "Stopped while iLEAPP's output was read; "
                                       "no results were kept.")
                return _diagnostic("error", "tool.malformed_output",
                                   "iLEAPP's output database does not have the pinned table.")
            except (OSError, ValueError):
                return _diagnostic("error", "tool.malformed_output",
                                   "iLEAPP's output database does not have the pinned table.")
        else:
            tool_rows = 0
        if tool_rows > expected:
            return _diagnostic("error", "tool.malformed_output",
                               f"iLEAPP returned {tool_rows} rows; the input has {expected}.")
        if tool_rows == 0 and expected > 0:
            return _diagnostic("error", "tool.empty_output",
                               f"iLEAPP returned no rows; the input has {expected}. iLEAPP does "
                               "not report its parser's SQL errors.")
        try:
            output = self._artifacts(rows, context)
        except UnicodeDecodeError:
            return _diagnostic("error", "tool.malformed_output",
                               "iLEAPP's output holds text that is not valid UTF-8.")
        if tool_rows < expected:
            output.diagnostics.append(Diagnostic(
                "tool.partial_output", "warning", f"iLEAPP returned {tool_rows} of {expected} rows."))
        if any(item.severity != "info" for item in output.diagnostics):
            output.status = "partial"
        try:
            output.stats = {"tool_rows": tool_rows,
                            "lava_sha256": hashlib.sha256(lava_bytes).hexdigest(),
                            "artifacts_db_sha256": _sha256(db_path) if entries else None}
        except OSError:
            return _diagnostic("error", "tool.malformed_output",
                               "iLEAPP's output database could not be read again.")
        return output

    def _artifacts(self, rows: list[tuple], context: EngineContext) -> EngineOutput:
        output = EngineOutput("ok")
        limits, budget = context.limits, context.limits.max_output_bytes
        cut = undated = 0
        for row in rows:
            if len(output.artifacts) == limits.max_rows:
                output.diagnostics.append(Diagnostic(
                    "limit.rows", "warning", f"Only the first {limits.max_rows} rows were read."))
                break
            rowid, cells = row[0], dict(zip(OUTPUT_COLUMNS, zip(row[1::2], row[2::2])))
            data = {}
            for name in TEXT_FIELDS:
                data[name], was_cut = _cell(*cells[name], limits.max_text_chars)
                cut += was_cut
            locator = {"tool": "iLEAPP", "tool_version": PINNED_VERSION,
                       "tool_commit": PINNED_COMMIT, "parser": PARSER, "method": "external-tool",
                       "output_table": OUTPUT_TABLE, "output_row": rowid}
            provenance = Provenance(context.evidence_id, context.evidence_sha256,
                                    self.manifest.engine_id, self.manifest.version, locator)
            artifact_id = stable_id(context.evidence_sha256, self.manifest.engine_id, rowid)
            artifact = Artifact(artifact_id, "account", data, provenance)
            raw, was_cut = _cell(*cells["timestamp"], limits.max_text_chars)
            cut += was_cut
            timestamp = None
            if type(raw) is int and raw != 0:
                try:
                    timestamp = to_utc_iso(datetime.fromtimestamp(raw, tz=timezone.utc))
                except (OverflowError, OSError, ValueError):
                    timestamp = None
            undated += timestamp is None
            event = TimelineEvent(stable_id(artifact_id, "timestamp"), timestamp,
                                  {"field": "Timestamp", "raw": raw if isinstance(raw, (int, str))
                                   or raw is None else repr(raw),
                                   "format": "unix_seconds_utc (iLEAPP)"},
                                  "Account timestamp (iLEAPP accountData)", artifact_id, provenance)
            cost = stored_size(artifact) + stored_size(event)
            if cost > budget:
                output.diagnostics.append(Diagnostic(
                    "limit.output", "warning",
                    f"Output limit of {limits.max_output_bytes} bytes reached."))
                break
            budget -= cost
            output.artifacts.append(artifact)
            output.timeline.append(event)
        if cut:
            output.diagnostics.append(Diagnostic("limit.text", "warning",
                                                 f"{cut} values were cut to the text limit."))
        if undated:
            output.diagnostics.append(Diagnostic("value.missing", "info",
                                                 f"{undated} accounts have no timestamp."))
        return output
