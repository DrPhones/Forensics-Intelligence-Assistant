"""The iLEAPP accountData adapter, against a stand-in tool (tests/fake_ileapp.py) that behaves
like the pinned release, and the external-tool runtime. All evidence is synthetic."""

from __future__ import annotations

import json
import os
import sqlite3
import stat
import sys
import threading
import time
import types
import unittest
from pathlib import Path
from unittest import mock

from fake_ileapp import install_fake
from fia_helpers import TODAY, CaseTestCase

from fia.analysis import analyze_case, result_path
from fia.engines import ileapp_accounts
from fia.engines.base import EngineContext, Limits
from fia.engines.external import (ToolInstall, git_head, is_real_dir, load_tools, read_tool_file,
                                  remove_tree, scrubbed_env, tree_size)
from fia.engines.ileapp_accounts import OUTPUT_COLUMNS, PINNED_COMMIT, ILeappAccountDataAdapter
from fia.evidence import add_evidence
from fia.model import FIAError
from fia.report import build_report
from fia.storage import CaseLayout
from fia.synthetic import write_accounts_db
from fia.verify import verify_case

ENGINE_ID = ILeappAccountDataAdapter.manifest.engine_id
ALLOWED_ENV = {"HOME", "USERPROFILE", "XDG_CONFIG_HOME", "XDG_CACHE_HOME", "XDG_DATA_HOME",
               "APPDATA", "LOCALAPPDATA", "TMPDIR", "TEMP", "TMP", "LANG", "LC_ALL", "PATH",
               "PYTHONDONTWRITEBYTECODE", "PYTHONNOUSERSITE", "PYTHONIOENCODING", "HTTP_PROXY",
               "HTTPS_PROXY", "http_proxy", "https_proxy", "NO_PROXY", "no_proxy", "SYSTEMROOT",
               "WINDIR", "COMSPEC", "PATHEXT", "PROCESSOR_ARCHITECTURE", "USERNAME",
               "LC_CTYPE", "__CF_USER_TEXT_ENCODING"}  # the last two are set by some platforms


class AdapterTestCase(CaseTestCase):
    scope = ("sqlite",)

    def setUp(self) -> None:
        super().setUp()
        self.entry = add_evidence(self.case_dir, write_accounts_db(self.tmp / "Accounts3.sqlite"),
                                  today=TODAY)
        self.layout = CaseLayout(self.case_dir.resolve())
        self.record = self.tmp / "record.json"

    def analyze(self, mode: str = "ok", limits: Limits = Limits(), **fake: object) -> dict:
        tool = install_fake(self.tmp / "tool", mode, self.record, **fake)
        analyze_case(self.case_dir, today=TODAY, limits=limits, tools={"ileapp": tool})
        path = result_path(self.layout, self.entry["evidence_id"], ENGINE_ID)
        return json.loads(path.read_text(encoding="utf-8"))

    def analyze_within(self, seconds: float, mode: str, **fake: object) -> dict:
        """analyze(), failing instead of hanging when it does not return in time."""
        outcome: dict = {}

        def target() -> None:
            try:
                outcome["result"] = self.analyze(mode, **fake)
            except BaseException as error:  # re-raised in the test's own thread
                outcome["error"] = error
        thread = threading.Thread(target=target, daemon=True)
        thread.start()
        thread.join(seconds)
        self.assertFalse(thread.is_alive(), f"analysis did not return within {seconds} s")
        if "error" in outcome:
            raise outcome["error"]
        return outcome["result"]

    def context(self, tool: ToolInstall, **options: object) -> EngineContext:
        return EngineContext(self.entry["evidence_id"], self.entry["original"]["sha256"],
                             self.layout.resolve(self.entry["working_copy"]),
                             options.pop("limits", Limits()), tools={"ileapp": tool}, **options)

    @staticmethod
    def codes(result: dict) -> list[str]:
        return [item["code"] for item in result["diagnostics"]]


class SuccessTest(AdapterTestCase):
    def test_successful_analysis_maps_every_row_with_provenance(self) -> None:
        result = self.analyze()
        self.assertEqual((result["schema"], result["status"]), ("fia.engine-result/2", "ok"))
        self.assertEqual(self.codes(result), ["value.missing"])  # three accounts have no date
        self.assertEqual(result["engine"]["upstream"]["commit"], PINNED_COMMIT)
        accounts = {a["data"]["identifier"]: a for a in result["artifacts"]}
        self.assertEqual(set(accounts), {f"SYN-000{n}" for n in range(1, 6)})
        first = accounts["SYN-0001"]
        self.assertEqual(first["kind"], "account")
        self.assertEqual(first["data"], {"account_desc": "Synthetic Mail",
                                         "username": "synthetic.user1@example.com",
                                         "description": "Synthetic mail account",
                                         "identifier": "SYN-0001",
                                         "bundle_id": "com.example.synthetic.app"})
        locator = first["provenance"]["locator"]
        self.assertEqual((locator["tool"], locator["tool_commit"], locator["parser"],
                          locator["method"]), ("iLEAPP", PINNED_COMMIT, "accountData",
                                               "external-tool"))
        # FIA chose where the copy goes for iLEAPP's search pattern; it is not a device path,
        # so it is a run statistic, not part of each artifact's locator.
        self.assertNotIn("source_path", locator)
        self.assertEqual(result["stats"]["input_placed_by_fia"],
                         "private/var/mobile/Library/Accounts/Accounts3.sqlite")
        self.assertEqual(first["provenance"]["evidence_id"], self.entry["evidence_id"])
        # As the pinned release stores them: whole seconds, NULL, 0 left unconverted by iLEAPP,
        # and '' for distantFuture. Only the first two are times.
        times = {event["provenance"]["locator"]["output_row"]: (event["timestamp_utc"],
                                                               event["original"]["raw"])
                 for event in result["timeline"]}
        self.assertEqual(times, {1: ("2023-11-14T22:00:00Z", 1699999200),
                                 2: ("2023-11-14T23:00:00Z", 1700002800),
                                 3: (None, None), 4: (None, 0), 5: (None, "")})
        self.assertEqual((result["stats"]["expected_rows"], result["stats"]["tool_rows"]), (5, 5))
        self.assertRegex(result["stats"]["lava_sha256"], "^[0-9a-f]{64}$")
        build_report(self.case_dir)
        self.assertTrue(verify_case(self.case_dir)["verified"])

    def test_the_tool_runs_isolated_on_a_copy(self) -> None:
        self.analyze()
        record = json.loads(self.record.read_text(encoding="utf-8"))
        argv = record["argv"]
        self.assertEqual(argv[argv.index("-t") + 1], "fs")
        self.assertEqual(record["profile"], {"leapp": "ileapp", "format_version": 1,
                                             "plugins": ["accountData"]})  # one parser only
        for forbidden in ("--custom_artifacts_path", "-p", "-c", "-d"):
            self.assertNotIn(forbidden, argv)
        workspace = Path(record["cwd"])
        self.assertFalse(workspace.exists())  # removed after the run, with the copy inside
        self.assertTrue(record["ignore_environment"])  # -E
        self.assertTrue(record["no_user_site"])  # -s
        self.assertTrue(record["dont_write_bytecode"])  # -B
        self.assertTrue(record["utf8_mode"])  # -X utf8: the same encoding on Windows
        for name in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy"):
            self.assertEqual(record["env"][name], "http://127.0.0.1:9")  # a closed local port
        self.assertEqual((record["env"]["NO_PROXY"], record["env"]["no_proxy"]), ("", ""))
        self.assertTrue(set(record["env"]) <= ALLOWED_ENV, set(record["env"]) - ALLOWED_ENV)
        self.assertTrue(record["env"]["HOME"].startswith(str(workspace)))
        working_copy = str(self.layout.resolve(self.entry["working_copy"]))
        # As JSON writes it (a Windows path's backslashes are escaped there).
        self.assertNotIn(json.dumps(working_copy)[1:-1], json.dumps(record))

    def test_a_tool_that_changes_its_copy_leaves_the_evidence_intact(self) -> None:
        result = self.analyze("touch_input")
        self.assertEqual(result["status"], "ok")
        self.assertTrue(verify_case(self.case_dir)["verified"])

    def test_an_unconfigured_adapter_does_not_run(self) -> None:
        analyze_case(self.case_dir, today=TODAY)
        self.assertFalse(result_path(self.layout, self.entry["evidence_id"], ENGINE_ID).exists())


class FailureTest(AdapterTestCase):
    def test_missing_engine(self) -> None:
        missing = ToolInstall("ileapp", self.tmp / "no-python", self.tmp / "no" / "ileapp.py")
        analyze_case(self.case_dir, today=TODAY, tools={"ileapp": missing})
        result = json.loads(result_path(self.layout, self.entry["evidence_id"], ENGINE_ID)
                            .read_text(encoding="utf-8"))
        self.assertEqual(self.codes(result), ["tool.missing"])

    def test_a_tool_that_is_not_the_pinned_release_is_refused(self) -> None:
        for fake in ({"version": "2026.5.1-dev"}, {"commit": "0" * 40}):
            with self.subTest(fake):
                result = self.analyze(**fake)
                self.assertEqual(self.codes(result), ["tool.version_mismatch"])
                self.assertFalse(self.record.exists())  # never started
                self.case_dir_reset()

    def case_dir_reset(self) -> None:
        self.record.unlink(missing_ok=True)

    def test_missing_dependency(self) -> None:
        self.assertEqual(self.codes(self.analyze("missing_dependency")),
                         ["tool.missing_dependency"])

    def test_tool_failure_exit_code(self) -> None:
        self.assertEqual(self.codes(self.analyze("crash")), ["tool.failed"])

    def test_parser_error_reported_by_the_tool(self) -> None:
        self.assertEqual(self.codes(self.analyze("module_error")), ["tool.failed"])

    def test_a_parser_the_tool_did_not_complete_is_not_trusted(self) -> None:
        for status in ("No files found", None):  # None: the parser is missing from the manifest
            with self.subTest(status=status):
                self.assertEqual(self.codes(self.analyze("ok", module_status=status or "absent")),
                                 ["tool.malformed_output"])

    def test_timeout(self) -> None:
        started = time.monotonic()
        result = self.analyze("sleep", Limits(max_seconds=1))
        self.assertEqual((result["status"], self.codes(result)), ("error", ["tool.timeout"]))
        self.assertLess(time.monotonic() - started, 15)

    @unittest.skipIf(sys.platform == "win32", "Windows kills only the tool process (KI-027)")
    def test_timeout_stops_every_process_the_tool_started(self) -> None:
        marker = self.tmp / "child-marker"
        self.analyze("spawn_child", Limits(max_seconds=0.5), marker=str(marker))
        time.sleep(2.5)
        self.assertFalse(marker.exists())

    def test_cancellation_stops_the_tool(self) -> None:
        tool = install_fake(self.tmp / "tool", "sleep", self.record)
        cancel = threading.Event()
        threading.Timer(0.5, cancel.set).start()
        output = ILeappAccountDataAdapter().run(self.context(tool, cancel=cancel))
        self.assertEqual([d.code for d in output.diagnostics], ["engine.cancelled"])

    def test_a_stop_while_the_output_is_read_is_reported_as_a_stop(self) -> None:
        tool = install_fake(self.tmp / "tool", "ok", self.record)
        cancel, real_run_tool = threading.Event(), ileapp_accounts.run_tool

        def run_then_cancel(*args: object, **kwargs: object) -> object:
            run = real_run_tool(*args, **kwargs)  # the tool finishes first
            cancel.set()
            return run
        # SQLite checks for a stop every step, so the first output query is interrupted.
        with mock.patch.object(ileapp_accounts, "run_tool", run_then_cancel), \
                mock.patch.object(ileapp_accounts, "PROGRESS_STEPS", 1):
            output = ILeappAccountDataAdapter().run(self.context(tool, cancel=cancel))
        self.assertEqual(([d.code for d in output.diagnostics], output.artifacts),
                         (["engine.cancelled"], []))

    def test_malformed_output(self) -> None:
        self.assertEqual(self.codes(self.analyze("bad_lava")), ["tool.malformed_output"])

    def test_invalid_schema(self) -> None:
        for mode, fake in (("ok", {"lava_version": 1}), ("ok", {"lava_extra_column": True}),
                           ("wrong_columns", {})):
            with self.subTest(mode=mode, **fake):
                self.assertEqual(self.codes(self.analyze(mode, **fake)),
                                 ["tool.malformed_output"])

    def test_more_rows_than_the_input_has(self) -> None:
        self.assertEqual(self.codes(self.analyze("extra_row")), ["tool.malformed_output"])

    def test_empty_output(self) -> None:
        result = self.analyze("empty")
        self.assertEqual((result["status"], self.codes(result)), ("error", ["tool.empty_output"]))

    def test_partial_output(self) -> None:
        result = self.analyze("drop_last")
        self.assertEqual(result["status"], "partial")
        self.assertIn("tool.partial_output", self.codes(result))
        self.assertEqual(len(result["artifacts"]), 4)  # of 5

    def test_excessive_output(self) -> None:
        result = self.analyze("huge", Limits(max_output_bytes=1024 * 1024),
                              huge_bytes=64 * 1024 * 1024)
        self.assertEqual(self.codes(result), ["tool.excessive_output"])

    def test_a_tool_that_keeps_writing_is_stopped_before_it_finishes(self) -> None:
        started = time.monotonic()
        result = self.analyze("flood", Limits(max_output_bytes=1024 * 1024),
                              huge_bytes=128 * 1024 * 1024)
        self.assertEqual(self.codes(result), ["tool.excessive_output"])
        self.assertIn("kept writing", result["diagnostics"][0]["message"])
        self.assertLess(time.monotonic() - started, 15)  # not the fake's 60 s, not max_seconds

    def test_long_values_are_cut(self) -> None:
        result = self.analyze("long_text", Limits(max_text_chars=10))
        self.assertEqual(result["status"], "partial")
        self.assertIn("limit.text", self.codes(result))
        self.assertTrue(all(len(a["data"]["username"]) == 10 for a in result["artifacts"]))

    def test_a_large_tool_report_within_the_allowance_is_accepted(self) -> None:
        # The real release writes about 10 MB of report files for a few rows (TEST_RESULTS.md).
        result = self.analyze("huge", Limits(max_output_bytes=1024 * 1024),
                              huge_bytes=10 * 1024 * 1024)
        self.assertEqual(result["status"], "ok")

    def test_an_oversized_manifest_is_refused(self) -> None:
        with mock.patch.object(ileapp_accounts, "JSON_LIMIT", 256):  # the fake's is about 1 KB
            self.assertEqual(self.codes(self.analyze()), ["tool.malformed_output"])

    def test_a_manifest_with_two_entries_or_another_table_is_refused(self) -> None:
        for fake in ({"duplicate_entry": True}, {"tablename": "other"}):
            with self.subTest(**fake):
                self.assertEqual(self.codes(self.analyze(**fake)), ["tool.malformed_output"])

    def test_an_output_database_not_in_utf8_is_refused(self) -> None:
        self.assertEqual(self.codes(self.analyze(utf16=True)), ["tool.malformed_output"])


class LimitsTest(AdapterTestCase):
    def test_the_row_limit_keeps_the_first_rows_and_says_so(self) -> None:
        result = self.analyze(limits=Limits(max_rows=2))
        self.assertEqual(result["status"], "partial")
        self.assertIn("limit.rows", self.codes(result))
        self.assertEqual([a["provenance"]["locator"]["output_row"] for a in result["artifacts"]],
                         [1, 2])

    def test_the_output_budget_keeps_what_fits_and_says_so(self) -> None:
        # One account and its event take about 1,700 bytes, so two fit in 4,000.
        result = self.analyze(limits=Limits(max_output_bytes=4000))
        self.assertEqual(result["status"], "partial")
        self.assertIn("limit.output", self.codes(result))
        self.assertEqual((len(result["artifacts"]), len(result["timeline"])), (2, 2))

    def test_a_blob_value_is_kept_as_its_repr(self) -> None:
        result = self.analyze(blob_username="00ff")
        self.assertEqual({a["data"]["username"] for a in result["artifacts"]}, {"b'\\x00\\xff'"})

    def test_long_values_are_cut_inside_sqlite_whatever_the_script(self) -> None:
        # 30 characters keeps every synthetic field (27 at most) whole, so only the username
        # can be cut. Cells longer than the window (4 bytes per character kept, plus one
        # character: 124 bytes) arrive cut as UTF-8 bytes; shorter cells are read whole. A NUL
        # is kept, not taken as the end of the text.
        limits, arabic, cjk = Limits(max_text_chars=30), "\u062d\u0633\u0627\u0628", "\u8d26\u6237"
        for name, value, kept, cut in (
                ("ascii_window", "a" * 200, "a" * 30, True),
                ("ascii_whole_cut", "b" * 31, "b" * 30, True),
                ("ascii_at_limit", "c" * 30, "c" * 30, False),
                ("arabic", arabic * 50, (arabic * 8)[:30], True),
                ("cjk", cjk * 100, cjk * 15, True),
                ("emoji", "\U0001F600" * 60, "\U0001F600" * 30, True),
                ("nul_window", "x" * 5 + "\x00" + "y" * 200, "xxxxx\x00" + "y" * 24, True),
                ("nul_whole", "a\x00b", "a\x00b", False)):
            with self.subTest(name):
                result = self.analyze(limits=limits, username=value)
                self.assertEqual({a["data"]["username"] for a in result["artifacts"]}, {kept})
                self.assertEqual("limit.text" in self.codes(result), cut)


class CellWindowTest(unittest.TestCase):
    def test_a_long_cell_leaves_sqlite_already_cut(self) -> None:
        # The memory bound itself: what Python receives for a 1 MB cell is the window, as bytes.
        connection = sqlite3.connect(":memory:")
        connection.execute("CREATE TABLE accountdata (" + ", ".join(OUTPUT_COLUMNS) + ")")
        connection.execute("INSERT INTO accountdata VALUES (1, 'a', ?, 'd', 'i', ?)",
                           ("u" * 1_000_000, b"\x00" * 1_000_000))
        row = connection.execute(ileapp_accounts.SELECT_ROWS, {"window": 44, "rows": 1}).fetchone()
        cells = dict(zip(OUTPUT_COLUMNS, zip(row[1::2], row[2::2])))
        self.assertEqual(cells["username"], ("text", b"u" * 44))
        self.assertEqual(cells["bundle_id"], ("blob", b"\x00" * 44))
        self.assertEqual((cells["timestamp"], cells["account_desc"]),
                         (("integer", 1), ("text", "a")))


class RuntimeSafetyTest(AdapterTestCase):
    """What a tool can do to its own workspace. Folder modes only stop a process that is not
    root, so the read-only case proves its point on CI runners and as a normal user; as root it
    passes either way (TEST_RESULTS.md records a run as an unprivileged user)."""

    def test_read_only_folders_are_removed_and_link_targets_are_not_touched(self) -> None:
        outside, outside_dir = self.tmp / "outside.txt", self.tmp / "outside-dir"
        outside.write_text("not the tool's", encoding="utf-8")
        outside.chmod(0o644)
        outside_dir.mkdir()
        outside_dir.chmod(0o555)  # FIA would add owner write if it followed the link
        before = [stat.S_IMODE(path.stat().st_mode) for path in (outside, outside_dir)]
        result = self.analyze("readonly", outside=str(outside), outside_dir=str(outside_dir))
        self.assertEqual(result["status"], "ok")
        self.assertFalse(Path(json.loads(self.record.read_text(encoding="utf-8"))["cwd"]).exists())
        self.assertEqual([stat.S_IMODE(path.stat().st_mode) for path in (outside, outside_dir)],
                         before)

    def test_a_workspace_that_cannot_be_removed_is_reported_and_the_results_kept(self) -> None:
        with mock.patch.object(ileapp_accounts, "remove_tree", side_effect=PermissionError):
            result = self.analyze()
        workspace = Path(json.loads(self.record.read_text(encoding="utf-8"))["cwd"])
        self.addCleanup(remove_tree, workspace)
        self.assertEqual(result["status"], "partial")
        self.assertEqual(self.codes(result), ["value.missing", "tool.workspace_left"])
        self.assertIn(workspace.name, result["diagnostics"][-1]["message"])
        self.assertNotIn(str(workspace.parent), json.dumps(result))  # the name, not the path
        self.assertEqual(len(result["artifacts"]), 5)

    def test_the_workspace_is_refused_when_the_tool_replaced_it_with_a_link(self) -> None:
        target = self.tmp / "elsewhere"
        target.mkdir()
        (target / "keep.txt").write_text("keep", encoding="utf-8")
        (target / "sub").mkdir()
        (target / "sub").chmod(0o555)  # FIA would add owner write if it walked the link
        self.addCleanup((target / "sub").chmod, 0o755)
        link = self.tmp / "workspace-link"
        try:
            link.symlink_to(target, target_is_directory=True)
        except OSError:
            self.skipTest("symbolic links are not available to this user")
        with self.assertRaises(OSError):
            remove_tree(link)
        self.assertTrue((target / "keep.txt").exists())
        self.assertEqual(stat.S_IMODE((target / "sub").stat().st_mode), 0o555)
        self.assertGreater(tree_size(link, 10), 10)  # not walked: counts as over the limit

    def test_a_junction_is_neither_walked_counted_nor_opened_up(self) -> None:
        """os.lstat reports a Windows junction as a folder whose reparse tag is a name surrogate
        (IO_REPARSE_TAG_MOUNT_POINT). Linux has no junctions, so that status is simulated for one
        real folder; the Windows-only test in test_fia_regressions.py uses a real one."""
        root = self.tmp / "workspace"
        junction = root / "junction"
        junction.mkdir(parents=True)
        (junction / "big.bin").write_bytes(b"x" * 100)
        real_lstat, real_chmod, opened_up = os.lstat, os.chmod, []

        def lstat(path, *args, **kwargs):
            info = real_lstat(path, *args, **kwargs)
            if not args and not kwargs and os.fspath(path) == str(junction):
                return types.SimpleNamespace(
                    st_mode=info.st_mode, st_size=info.st_size, st_reparse_tag=0xA0000003,
                    st_file_attributes=getattr(info, "st_file_attributes", 0) | 0x400)
            return info

        def chmod(path, *args, **kwargs):
            opened_up.append(os.fspath(path))
            return real_chmod(path, *args, **kwargs)

        with mock.patch("os.lstat", lstat), mock.patch("os.chmod", chmod):
            self.assertFalse(is_real_dir(junction))
            self.assertEqual(tree_size(root, 1000), 0)  # big.bin is behind the junction
            remove_tree(root)
        self.assertNotIn(str(junction), opened_up)
        self.assertFalse(root.exists())

    @unittest.skipIf(sys.platform == "win32", "needs POSIX pipes and /dev/zero")
    def test_a_tool_that_replaces_its_output_files_cannot_make_fia_hang(self) -> None:
        for mode in ("fifo_stdout", "zero_stdout"):
            with self.subTest(mode):
                self.assertEqual(self.analyze_within(30, mode)["status"], "ok")

    @unittest.skipIf(sys.platform == "win32", "needs POSIX pipes and symbolic links")
    def test_output_files_that_are_not_regular_files_are_refused(self) -> None:
        for mode in ("fifo_lava", "fifo_db", "link_lava", "link_folder"):
            with self.subTest(mode):
                result = self.analyze_within(30, mode, outside=str(self.tmp / f"outside-{mode}"))
                self.assertEqual(self.codes(result), ["tool.malformed_output"])

    @unittest.skipIf(sys.platform == "win32", "Windows kills only the tool process (KI-027)")
    def test_a_tool_that_exits_normally_leaves_no_process_behind(self) -> None:
        marker = self.tmp / "orphan-marker"
        self.assertEqual(self.analyze("orphan", marker=str(marker))["status"], "ok")
        time.sleep(1.5)  # the left-behind process would write after 0.5 s
        self.assertFalse(marker.exists())


class UnsupportedInputTest(CaseTestCase):
    scope = ("sqlite",)

    def test_a_database_that_is_not_accounts3_is_not_given_to_the_tool(self) -> None:
        entry = add_evidence(self.case_dir, self.sources["sqlite"], today=TODAY)
        record = self.tmp / "record.json"
        tool = install_fake(self.tmp / "tool", "ok", record)
        analyze_case(self.case_dir, today=TODAY, tools={"ileapp": tool})
        layout = CaseLayout(self.case_dir.resolve())
        result = json.loads(result_path(layout, entry["evidence_id"], ENGINE_ID)
                            .read_text(encoding="utf-8"))
        self.assertEqual((result["status"], [d["code"] for d in result["diagnostics"]]),
                         ("unsupported", ["input.unsupported"]))
        self.assertFalse(record.exists())


class ToolsFileTest(CaseTestCase):
    def write(self, data: object) -> Path:
        path = self.tmp / "tools.json"
        path.write_text(json.dumps(data), encoding="utf-8")
        return path

    def test_a_valid_tools_file(self) -> None:
        python, script = str(self.tmp / "py"), str(self.tmp / "ileapp.py")
        tools = load_tools(self.write({"schema": "fia.tools/1",
                                       "tools": {"ileapp": {"python": python, "script": script}}}))
        self.assertEqual(tools["ileapp"].script, Path(script))
        self.assertEqual(tools["ileapp"].root, self.tmp)

    def test_a_tool_file_is_read_whole_up_to_its_limit_and_refused_past_it(self) -> None:
        # The adapter test above cannot show this: a manifest cut at the limit fails to parse.
        path = self.tmp / "output.bin"
        path.write_bytes(b"0123456789")
        self.assertEqual(read_tool_file(path, 10), b"0123456789")
        with self.assertRaises(ValueError):
            read_tool_file(path, 9)

    def test_a_tools_file_saved_with_a_byte_order_mark_is_read(self) -> None:
        path = self.write({"schema": "fia.tools/1", "tools": {}})
        path.write_bytes(b"\xef\xbb\xbf" + path.read_bytes())
        self.assertEqual(load_tools(path), {})

    def test_a_batch_file_is_refused_as_the_interpreter(self) -> None:
        for suffix in (".bat", ".CMD"):
            with self.subTest(suffix), self.assertRaises(FIAError):
                load_tools(self.write({"schema": "fia.tools/1", "tools": {"ileapp": {
                    "python": str(self.tmp / f"python{suffix}"),
                    "script": str(self.tmp / "ileapp.py")}}}))

    def test_the_windows_environment_names_the_system_but_not_the_examiner(self) -> None:
        with mock.patch.object(sys, "platform", "win32"), \
                mock.patch.dict(os.environ, {"SYSTEMROOT": "C:\\Windows", "USERNAME": "examiner"}):
            env = scrubbed_env(self.tmp, self.tmp / "python.exe")
        self.assertTrue({"SYSTEMROOT", "WINDIR", "COMSPEC", "PATHEXT",
                         "PROCESSOR_ARCHITECTURE"} <= set(env))
        self.assertEqual(env["USERNAME"], "fia-tool")
        self.assertNotIn("examiner", json.dumps(env))
        self.assertTrue(set(env) <= ALLOWED_ENV, set(env) - ALLOWED_ENV)

    def test_invalid_tools_files_are_refused(self) -> None:
        absolute = str(self.tmp / "x")
        for data in ({"tools": {}}, {"schema": "fia.tools/2", "tools": {}},
                     {"schema": "fia.tools/1", "tools": {"Bad Name": {"python": absolute,
                                                                      "script": absolute}}},
                     {"schema": "fia.tools/1", "tools": {"ileapp": {"python": "py",
                                                                    "script": absolute}}},
                     {"schema": "fia.tools/1", "tools": {"ileapp": {"python": absolute,
                                                                    "script": absolute,
                                                                    "token": absolute}}},
                     ["not", "an", "object"]):
            with self.subTest(data), self.assertRaises(FIAError):
                load_tools(self.write(data))

    def test_git_head_reads_detached_ref_and_packed_checkouts(self) -> None:
        commit = "a" * 40
        for name, files in (("detached", {"HEAD": commit}),
                            ("ref", {"HEAD": "ref: refs/heads/main", "refs/heads/main": commit}),
                            ("packed", {"HEAD": "ref: refs/tags/v1",
                                        "packed-refs": f"# pack-refs\n{commit} refs/tags/v1"}),
                            # A ref outside .git is refused even when it holds a commit.
                            ("escape", {"HEAD": "ref: refs/../../outside", "../outside": commit,
                                        "refs/heads/main": commit}),
                            ("garbage", {"HEAD": "not a commit"})):
            with self.subTest(name):
                git = self.tmp / name / ".git"
                for relative, text in files.items():
                    (git / relative).parent.mkdir(parents=True, exist_ok=True)
                    (git / relative).write_text(text + "\n", encoding="ascii")
                expected = commit if name in ("detached", "ref", "packed") else None
                self.assertEqual(git_head(self.tmp / name), expected)
        self.assertIsNone(git_head(self.tmp / "no-checkout"))


if __name__ == "__main__":
    unittest.main()
