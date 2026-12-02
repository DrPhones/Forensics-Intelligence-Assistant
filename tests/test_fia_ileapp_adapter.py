"""The iLEAPP accountData adapter, against a stand-in tool (tests/fake_ileapp.py) that behaves
like the pinned release, and the external-tool runtime. All evidence is synthetic."""

from __future__ import annotations

import json
import os
import sys
import threading
import time
import unittest
from pathlib import Path

from fake_ileapp import install_fake
from fia_helpers import TODAY, CaseTestCase

from fia.analysis import analyze_case, result_path
from fia.engines.base import EngineContext, Limits
from fia.engines.external import ToolInstall, git_head, load_tools
from fia.engines.ileapp_accounts import PINNED_COMMIT, ILeappAccountDataAdapter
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
        self.assertEqual(locator["source_path"],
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
        self.assertTrue(record["ignore_environment"])
        self.assertTrue(set(record["env"]) <= ALLOWED_ENV, set(record["env"]) - ALLOWED_ENV)
        self.assertTrue(record["env"]["HOME"].startswith(str(workspace)))
        working_copy = str(self.layout.resolve(self.entry["working_copy"]))
        self.assertNotIn(working_copy, json.dumps(record))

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
        context = EngineContext(self.entry["evidence_id"], self.entry["original"]["sha256"],
                                self.layout.resolve(self.entry["working_copy"]), Limits(),
                                cancel=cancel, tools={"ileapp": tool})
        output = ILeappAccountDataAdapter().run(context)
        self.assertEqual([d.code for d in output.diagnostics], ["engine.cancelled"])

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
        self.assertIn("tool.failed", self.codes(result))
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
