"""Regression tests for the independent review findings (H = high, M = medium, L = low).

Each class names the finding it guards. All evidence is synthetic.
"""

from __future__ import annotations

import base64
import contextlib
import hashlib
import json
import os
import plistlib
import random
import signal
import sqlite3
import stat
import subprocess
import sys
import tempfile
import time
import tracemalloc
import types
import unittest
from pathlib import Path
from unittest import mock

from fia_helpers import REPO, TODAY, CaseTestCase, make_writable, run_cli, sha256

from fia import custody, storage
from fia.analysis import analyze_case
from fia.case import init_case, load_case
from fia.engines.base import EngineContext, EngineManifest, Limits
from fia.engines.plist_generic import GenericPlistEngine
from fia.engines.sqlite_messages import SyntheticMessagesEngine
from fia.evidence import add_evidence, load_registry
from fia.hashing import copy_with_hash, open_regular, sha256_file
from fia.model import Authorization, EngineOutput, FIAError, canonical_json, clean_label
from fia.report import build_report
from fia.storage import CaseLayout, encode_json
from fia import verify as verify_module
from fia.verify import verify_case


def failed(result: dict) -> list[str]:
    return [check["check"] for check in result["checks"] if check["status"] == "fail"]


@contextlib.contextmanager
def single_file_limit(limit: int, applies):
    """Stands in for files larger than the single-file read limit (JSON_LIMIT): any read that
    uses that limit is capped at ``limit`` bytes for the files ``applies`` selects."""
    real_read_bytes = storage.read_bytes

    def capped(path, size):
        if size == storage.JSON_LIMIT and applies(Path(path)):
            size = limit
        return real_read_bytes(path, size)

    with mock.patch("fia.storage.read_bytes", capped), mock.patch("fia.report.read_bytes", capped):
        yield


def plist_with_data_key(path: Path, key: str, refs: int, distinct: bool = False) -> None:
    """A binary plist: a list of ``refs`` references to one dictionary {<key as bytes>: 0}, or
    with ``distinct``, of ``refs`` separate dictionaries that share the one key object.
    plistlib writes only text keys, so ``key`` (ASCII) is written as text and its object marker
    is then changed from ASCII string (0x5n) to data (0x4n); the length encoding is the same."""
    items = [{key: 0} for _ in range(refs)] if distinct else [{key: 0}] * refs
    data = bytearray(plistlib.dumps(items, fmt=plistlib.FMT_BINARY))
    start = data.find(key.encode("ascii"))
    if len(key) < 15:
        marker = start - 1
    else:  # 0x5F, then an integer marker 0x1k, then 2**k length bytes
        marker = next(start - 2 - (1 << k) for k in range(4)
                      if data[start - 1 - (1 << k)] == 0x10 | k
                      and data[start - 2 - (1 << k)] == 0x5F)
    data[marker] -= 0x10
    path.write_bytes(bytes(data))
    assert [type(k) for k in plistlib.loads(bytes(data))[0]] == [bytes]


def snapshot(root: Path) -> dict:
    """Every entry under root with its bytes and modification time."""
    return {path.relative_to(root).as_posix():
            (path.read_bytes(), path.stat().st_mtime_ns) if path.is_file() else "dir"
            for path in sorted(root.rglob("*"))}


def rechain(events: list[dict]) -> None:
    """Rebuild a chain the way someone with write access could (independent of fia.custody)."""
    previous = "0" * 64
    for index, event in enumerate(events):
        event["seq"], event["prev_hash"] = index, previous
        body = {key: value for key, value in event.items() if key != "event_hash"}
        event["event_hash"] = previous = hashlib.sha256(canonical_json(body)).hexdigest()


class CaseFixture(CaseTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.layout = CaseLayout(self.case_dir.resolve())

    def events(self) -> list[dict]:
        return custody.read_events(self.layout.custody_file)

    def report_case(self) -> dict:
        entry = add_evidence(self.case_dir, self.sources["plist"], today=TODAY)
        analyze_case(self.case_dir, today=TODAY)
        build_report(self.case_dir)
        return entry

    def write_events(self, events: list[dict]) -> None:
        self.layout.custody_file.write_text(
            "".join(json.dumps(event, sort_keys=True) + "\n" for event in events),
            encoding="utf-8")

    def working_copy(self, entry: dict) -> Path:
        return self.layout.resolve(entry["working_copy"])

    def tamper(self, entry: dict) -> bytes:
        path = self.working_copy(entry)
        original = path.read_bytes()
        make_writable(path)
        path.write_bytes(original + b"\x00")
        return original

    def restore(self, entry: dict, data: bytes) -> None:
        path = self.working_copy(entry)
        path.write_bytes(data)
        os.chmod(path, stat.S_IREAD)


class H1RegistryValidationTest(CaseFixture):
    def setUp(self) -> None:
        super().setUp()
        add_evidence(self.case_dir, self.sources["plist"], today=TODAY)
        self.registry_text = self.layout.registry_file.read_text(encoding="utf-8")

    def edit_registry(self, change) -> None:
        data = json.loads(self.registry_text)
        change(data["items"])
        self.layout.registry_file.write_text(json.dumps(data), encoding="utf-8")

    def test_traversal_in_evidence_id_writes_nothing_outside_the_case(self) -> None:
        self.edit_registry(lambda items: items[0].update(evidence_id="../../../escaped"))
        target = (self.layout.results_dir / "../../../escaped").resolve()
        before = snapshot(self.tmp)
        with self.assertRaisesRegex(FIAError, "registry entry 0 is invalid"):
            analyze_case(self.case_dir, today=TODAY)
        self.assertFalse(target.exists())
        self.assertEqual(snapshot(self.tmp), before)

    def test_malformed_entries_are_refused_by_every_command(self) -> None:
        changes = {"empty": lambda items: items.__setitem__(0, {}),
                   "foreign path": lambda items: items[0].update(working_copy="../x.plist"),
                   "duplicate": lambda items: items.append(dict(items[0])),
                   "bad hash": lambda items: items[0]["original"].update(sha256="zz")}
        for name, change in changes.items():
            self.edit_registry(change)
            for command in ("analyze", "report", "verify"):
                with self.subTest(name, command=command):
                    completed = run_cli(command, "--case-dir", str(self.case_dir))
                    self.assertEqual(completed.returncode, 2, completed.stderr)
                    self.assertIn("registry entry", completed.stderr)
                    self.assertNotIn("Traceback", completed.stderr)

    def test_result_folder_linked_outside_the_case_is_refused(self) -> None:
        outside = self.tmp / "outside"
        outside.mkdir()
        evidence_id = load_registry(self.layout)[0]["evidence_id"]
        try:
            (self.layout.results_dir / evidence_id).symlink_to(outside, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("symbolic links are not available here")
        with self.assertRaisesRegex(FIAError, "escapes the case directory"):
            analyze_case(self.case_dir, today=TODAY)
        self.assertEqual(list(outside.iterdir()), [])

    def test_case_directory_replaced_by_a_link_is_refused(self) -> None:
        moved = self.tmp / "reports-elsewhere"
        self.layout.reports_dir.rename(moved)
        try:
            self.layout.reports_dir.symlink_to(moved, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("symbolic links are not available here")
        with self.assertRaisesRegex(FIAError, "structure is incomplete or altered"):
            load_case(self.case_dir)


class JunctionTest(CaseFixture):
    """Windows directory junctions (review W-H1): Path.is_symlink() is false for one, while
    is_dir(), open() and os.replace() follow it, and creating one needs no privilege. Elsewhere
    a symbolic link stands in, with FIA's lstat check patched to miss it the way is_symlink()
    misses a junction, so the real-path check behind it is what is tested."""

    def other_case_reports(self) -> Path:
        other = self.tmp / "other-case-reports"
        other.mkdir()
        (other / "report.json").write_text("the other case's report", encoding="utf-8")
        return other

    def link_reports_to(self, target: Path) -> None:
        self.layout.reports_dir.rename(self.tmp / "reports-moved")
        try:
            self.layout.reports_dir.symlink_to(target, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("symbolic links are not available here")

    def test_a_reports_folder_leading_outside_the_case_is_refused_by_its_real_path(self) -> None:
        self.report_case()
        other = self.other_case_reports()
        self.link_reports_to(other)
        with mock.patch("fia.case.is_link", return_value=False):
            with self.assertRaisesRegex(FIAError, "escapes the case directory"):
                load_case(self.case_dir)
            with self.assertRaises(FIAError):
                build_report(self.case_dir)
        self.assertEqual(sorted(p.name for p in other.iterdir()), ["report.json"])
        self.assertEqual((other / "report.json").read_text(encoding="utf-8"),
                         "the other case's report")

    def test_a_reports_folder_swapped_after_opening_is_not_written_through(self) -> None:
        self.report_case()
        other = self.other_case_reports()

        def load_then_swap(case_dir: Path) -> object:
            opened = load_case(case_dir)
            self.link_reports_to(other)
            return opened
        with mock.patch("fia.report.load_case", load_then_swap), \
                self.assertRaisesRegex(FIAError, "escapes the case directory"):
            build_report(self.case_dir)
        self.assertEqual(sorted(p.name for p in other.iterdir()), ["report.json"])
        self.assertEqual((other / "report.json").read_text(encoding="utf-8"),
                         "the other case's report")

    def test_a_linked_folder_inside_the_case_is_listed_and_fails_verification(self) -> None:
        """os.walk files a link to a folder under folders, so it was never listed, and on
        Windows it enters a junction. A link is listed as an entry and never entered."""
        self.report_case()
        outside = self.tmp / "outside-folder"
        outside.mkdir()
        (outside / "x.json").write_text("{}", encoding="utf-8")
        try:
            (self.layout.results_dir / "linked").symlink_to(outside, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("symbolic links are not available here")
        result = verify_case(self.case_dir)
        self.assertIn("case.unrecorded_files", failed(result))
        self.assertEqual(listed(result, "case.unrecorded_files"), ["results/linked"])

    def test_only_name_surrogate_reparse_points_count_as_links(self) -> None:
        directory = stat.S_IFDIR | 0o755
        for tag, expected in ((0xA0000003, True),    # junction (mount point)
                              (0xA000000C, True),    # symbolic link
                              (0x9000001A, False),   # OneDrive placeholder
                              (0x80000013, False),   # deduplicated file
                              (0, False)):
            with self.subTest(hex(tag)):
                info = types.SimpleNamespace(st_mode=directory, st_reparse_tag=tag)
                self.assertEqual(storage.is_link_status(info), expected)
        self.assertTrue(storage.is_link_status(types.SimpleNamespace(st_mode=stat.S_IFLNK)))

    @unittest.skipUnless(sys.platform == "win32", "directory junctions exist only on Windows")
    def test_a_real_junction_is_refused(self) -> None:
        import _winapi
        self.report_case()
        other = self.other_case_reports()
        self.layout.reports_dir.rename(self.tmp / "reports-moved")
        _winapi.CreateJunction(str(other), str(self.layout.reports_dir))
        self.assertTrue(storage.is_link(self.layout.reports_dir))
        with self.assertRaises(FIAError):
            load_case(self.case_dir)
        with self.assertRaises(FIAError):
            build_report(self.case_dir)
        self.assertEqual(sorted(p.name for p in other.iterdir()), ["report.json"])


class OriginalAccessTest(CaseFixture):
    def test_an_original_that_cannot_be_checked_is_a_warning_not_an_abort(self) -> None:
        # Review W-L10: a folder without access makes even exists() raise PermissionError.
        entry = self.report_case()
        original = Path(entry["original"]["path"])
        real_exists, real_is_symlink = Path.exists, Path.is_symlink

        def denied(real):
            def check(path: Path, *args: object, **kwargs: object) -> bool:
                if path == original:
                    raise PermissionError(13, "Permission denied")
                return real(path, *args, **kwargs)
            return check
        with mock.patch.object(Path, "exists", denied(real_exists)), \
                mock.patch.object(Path, "is_symlink", denied(real_is_symlink)):
            result = verify_case(self.case_dir)
        check = next(item for item in result["checks"]
                     if item["check"] == f"evidence.{entry['evidence_id']}.original")
        self.assertEqual(check["status"], "warn")
        self.assertTrue(result["verified"])


class H2PlistSharedReferenceTest(unittest.TestCase):
    def test_shared_reference_structure_is_bounded_by_the_node_limit(self) -> None:
        last: list = []
        for _ in range(60):
            last = [last, last]  # 2**61 nodes when expanded, a few hundred bytes on disk
        with tempfile.TemporaryDirectory() as name:
            path = Path(name) / "dag.plist"
            path.write_bytes(plistlib.dumps(last, fmt=plistlib.FMT_BINARY))
            self.assertLess(path.stat().st_size, 2048)
            started = time.monotonic()
            output = GenericPlistEngine().run(EngineContext("e", sha256(path), path, Limits()))
        self.assertLess(time.monotonic() - started, 60)
        self.assertEqual(output.status, "partial")
        self.assertEqual(output.stats["nodes_visited"], Limits().max_plist_nodes)
        self.assertTrue(any("Node limit" in warning for warning in output.warnings))


class H3UnusualValuesTest(CaseFixture):
    def odd_database(self, name: str = "odd.db", body: bytes = b"\x01\x02") -> Path:
        path = self.tmp / name
        connection = sqlite3.connect(path)
        connection.execute("CREATE TABLE messages (id, sender, recipient, body, sent_at, direction)")
        connection.execute("INSERT INTO messages VALUES (?, 'a', 'b', ?, ?, 'incoming')",
                           (b"\x00\xff", body, float("inf")))
        connection.execute("INSERT INTO messages VALUES "
                           "(2, 'a', 'b', CAST(X'61FF62' AS TEXT), 1700000000, 'outgoing')")
        connection.commit()
        connection.close()
        return path

    def test_blob_infinity_and_invalid_utf8_are_kept_and_the_run_continues(self) -> None:
        add_evidence(self.case_dir, self.odd_database(), today=TODAY)
        add_evidence(self.case_dir, self.sources["plist"], today=TODAY)
        statuses = {s["engine_id"]: s["status"] for s in analyze_case(self.case_dir, today=TODAY)}
        self.assertEqual(statuses, {"fia.sqlite.synthetic_messages": "partial",
                                    "fia.plist.generic": "ok"})
        build_report(self.case_dir)
        self.assertTrue(verify_case(self.case_dir)["verified"])
        result = json.loads(next(self.layout.results_dir.glob(
            "*/fia.sqlite.synthetic_messages.json")).read_text(encoding="utf-8"))
        first, second = (artifact["data"] for artifact in result["artifacts"])
        self.assertEqual(first["message_id"], {"blob_base64": "AP8="})
        self.assertEqual(first["body"], {"blob_base64": "AQI="})
        self.assertEqual(second["body"], {"undecodable_text_base64": "Yf9i"})
        self.assertEqual(result["timeline"][0]["original"]["raw"], {"real_non_finite": "inf"})
        self.assertIsNone(result["timeline"][0]["timestamp_utc"])

    def test_large_blob_is_cut_and_reported(self) -> None:
        path = self.odd_database("big.db", body=b"\xaa" * 5000)
        output = SyntheticMessagesEngine().run(
            EngineContext("e", sha256(path), path, Limits(max_text_chars=10)))
        self.assertEqual(output.artifacts[0].data["body"], {"blob_base64": "qqqqqqqqqqqqqg=="})
        self.assertIn("rowid 1: 'body' truncated.", output.warnings)
        encode_json([artifact.to_dict() for artifact in output.artifacts])

    def test_huge_cell_is_cut_before_python(self) -> None:
        # SQLite itself still reads the whole cell into its own memory (KI-021); what is
        # tested is that the cell is cut before it reaches Python, for BLOB and for TEXT.
        for kind, body in (("blob", b"\xbb" * (32 * 1024 * 1024)), ("text", "t" * (32 * 1024 * 1024))):
            with self.subTest(kind):
                path = self.odd_database(f"huge_{kind}.db", body=body)
                tracemalloc.start()
                try:
                    output = SyntheticMessagesEngine().run(
                        EngineContext("e", "0" * 64, path, Limits(max_text_chars=1000)))
                    peak = tracemalloc.get_traced_memory()[1]
                finally:
                    tracemalloc.stop()
                self.assertIn("rowid 1: 'body' truncated.", output.warnings)
                self.assertLess(peak, 4 * 1024 * 1024, "the 32 MiB cell must be cut in SQLite")

    def test_engine_output_that_cannot_be_stored_becomes_an_error(self) -> None:
        class Unencodable:
            manifest = EngineManifest("fia.test.unencodable", "U", "0", ("plist",),
                                      "Apache-2.0", ())

            def run(self, context):
                return EngineOutput("ok", stats={"nan": float("nan"), "raw": b"\x00"})

        class UnknownStatus:
            manifest = EngineManifest("fia.test.unknown_status", "S", "0", ("plist",),
                                      "Apache-2.0", ())

            def run(self, context):
                return EngineOutput("finished")

        add_evidence(self.case_dir, self.sources["plist"], today=TODAY)
        with mock.patch("fia.analysis.engines_for", return_value=[Unencodable(), UnknownStatus()]):
            summaries = analyze_case(self.case_dir, today=TODAY)
        self.assertEqual([s["status"] for s in summaries], ["error", "error"])
        self.assertTrue(verify_case(self.case_dir)["verified"])


class H4CustodyTruncationTest(CaseFixture):
    def setUp(self) -> None:
        super().setUp()
        self.entry = add_evidence(self.case_dir, self.sources["plist"], today=TODAY)
        analyze_case(self.case_dir, today=TODAY)
        build_report(self.case_dir)

    def test_removing_the_last_event_leaves_unrecorded_files(self) -> None:
        self.write_events(self.events()[:-1])
        failures = failed(verify_case(self.case_dir))
        self.assertNotIn("custody.chain", failures)  # a shorter chain is still a valid chain
        self.assertIn("case.unrecorded_files", failures)

    def test_expected_head_detects_removed_events_that_left_no_files(self) -> None:
        earlier_head = verify_case(self.case_dir)["custody_head_hash"]
        original = self.tamper(self.entry)
        with self.assertRaisesRegex(FIAError, "no longer matches"):
            build_report(self.case_dir)
        later_head = verify_case(self.case_dir)["custody_head_hash"]
        self.restore(self.entry, original)
        self.write_events(self.events()[:-1])  # remove the integrity.failed event

        self.assertTrue(verify_case(self.case_dir)["verified"], "documented limitation")
        self.assertTrue(verify_case(self.case_dir, expected_head=earlier_head)["verified"])
        self.assertIn("custody.expected_head",
                      failed(verify_case(self.case_dir, expected_head=later_head)))
        cli = run_cli("verify", "--case-dir", str(self.case_dir), "--expected-head", later_head)
        self.assertEqual(cli.returncode, 1, cli.stdout)
        bad = run_cli("verify", "--case-dir", str(self.case_dir), "--expected-head", "123")
        self.assertEqual(bad.returncode, 2)

    def test_deleted_custody_log_blocks_every_write(self) -> None:
        self.layout.custody_file.unlink()
        for call in (lambda: add_evidence(self.case_dir, self.sources["sqlite"], today=TODAY),
                     lambda: analyze_case(self.case_dir, today=TODAY),
                     lambda: build_report(self.case_dir)):
            with self.assertRaisesRegex(FIAError, "Custody log failed verification"):
                call()
        self.assertFalse(self.layout.custody_file.exists())
        self.assertIn("custody.chain", failed(verify_case(self.case_dir)))

    def test_rebuilt_chain_with_a_false_report_head_is_detected(self) -> None:
        events = self.events()
        events[-1]["details"]["custody_head_at_generation"] = "f" * 64
        rechain(events)
        self.write_events(events)
        failures = failed(verify_case(self.case_dir))
        self.assertNotIn("custody.chain", failures)
        self.assertIn("report.custody_head", failures)

    def test_planted_files_fail_verification(self) -> None:
        (self.layout.results_dir / "planted.json").write_text("{}", encoding="utf-8")
        result = verify_case(self.case_dir)
        self.assertIn("case.unrecorded_files", failed(result))
        detail = next(c["detail"] for c in result["checks"] if c["check"] == "case.unrecorded_files")
        self.assertIn("results/planted.json", detail)

    def test_only_case_creation_can_start_a_log(self) -> None:
        with self.assertRaises(FIAError):
            custody.append_event(self.tmp / "new.jsonl", "evidence.acquired", "x", {})
        with self.assertRaises(FIAError):
            custody.append_event(self.layout.custody_file, "case.created", "x", {}, create=True)


class H5CaseFileIntegrityTest(CaseFixture):
    scope = ("plist",)

    def test_edited_authorization_scope_is_refused(self) -> None:
        data = json.loads(self.layout.case_file.read_text(encoding="utf-8"))
        data["authorization"]["scope"] = ["plist", "sqlite"]
        self.layout.case_file.write_text(json.dumps(data), encoding="utf-8")
        with self.assertRaisesRegex(FIAError, "does not match the hash recorded"):
            add_evidence(self.case_dir, self.sources["sqlite"], today=TODAY)
        result = verify_case(self.case_dir)
        self.assertIn("case.file", failed(result))
        detail = next(c["detail"] for c in result["checks"] if c["check"] == "case.file")
        self.assertEqual(detail, "case.json does not match its creation record")


class M1WriteGuardTest(CaseFixture):
    def test_broken_chain_stops_writes_before_any_file_changes(self) -> None:
        add_evidence(self.case_dir, self.sources["plist"], today=TODAY)
        events = self.events()
        events[1]["details"]["sha256"] = "0" * 64
        self.write_events(events)
        before = snapshot(self.case_dir)
        calls = {"add": lambda: add_evidence(self.case_dir, self.sources["sqlite"], today=TODAY),
                 "analyze": lambda: analyze_case(self.case_dir, today=TODAY),
                 "report": lambda: build_report(self.case_dir)}
        for name, call in calls.items():
            with self.subTest(name):
                with self.assertRaisesRegex(FIAError, "Custody log failed verification"):
                    call()
                self.assertEqual(snapshot(self.case_dir), before)


class M2CommandLineRobustnessTest(CaseFixture):
    def test_deeply_nested_json_gives_exit_code_2(self) -> None:
        depth = 100_000
        self.layout.registry_file.write_text(
            '{"schema": "fia.evidence-registry/1", "items": ' + "[" * depth + "]" * depth + "}",
            encoding="utf-8")
        completed = run_cli("analyze", "--case-dir", str(self.case_dir))
        self.assertEqual(completed.returncode, 2, completed.stderr)
        self.assertIn("nested too deeply", completed.stderr)
        self.assertNotIn("Traceback", completed.stderr)

    def test_unprintable_names_on_stdout_are_escaped_not_fatal(self) -> None:
        # stderr already escapes by default; stdout is strict unless the CLI relaxes it.
        output_dir = self.tmp / "دليل"
        completed = subprocess.run(
            [sys.executable, "-B", "-m", "fia", "synthetic", "--output-dir", str(output_dir)],
            cwd=REPO, capture_output=True, text=True,
            env=dict(os.environ, PYTHONIOENCODING="ascii"), check=False)
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertIn("\\u062f", completed.stdout)


class M3ReportIntegrityTest(CaseFixture):
    def test_report_refuses_a_modified_working_copy_and_discloses_past_failures(self) -> None:
        entry = add_evidence(self.case_dir, self.sources["plist"], today=TODAY)
        analyze_case(self.case_dir, today=TODAY)
        original = self.tamper(entry)
        with self.assertRaisesRegex(FIAError, "no longer matches"):
            build_report(self.case_dir)
        self.assertEqual(self.events()[-1]["details"]["stage"], "report")
        self.assertFalse((self.layout.reports_dir / "report.json").exists())

        self.restore(entry, original)
        paths = build_report(self.case_dir)
        report = json.loads(paths["json"].read_text(encoding="utf-8"))
        self.assertEqual(len(report["integrity_events"]), 1)
        self.assertIn("Integrity events", paths["html"].read_text(encoding="utf-8"))
        self.assertTrue(verify_case(self.case_dir)["verified"])


class M4PlistKeyPathTest(unittest.TestCase):
    def test_keys_containing_a_slash_do_not_collide(self) -> None:
        with tempfile.TemporaryDirectory() as name:
            path = Path(name) / "keys.plist"
            path.write_bytes(plistlib.dumps({"a/b": 1, "a": {"b": 2}}))
            output = GenericPlistEngine().run(EngineContext("e", sha256(path), path, Limits()))
        self.assertEqual(len({artifact.artifact_id for artifact in output.artifacts}), 2)
        self.assertEqual(sorted(a.provenance.locator["key_path"] for a in output.artifacts),
                         [["a", "b"], ["a/b"]])


class LowSeverityFixesTest(CaseFixture):
    def test_missing_working_copy_is_logged_as_an_integrity_failure(self) -> None:
        entry = add_evidence(self.case_dir, self.sources["plist"], today=TODAY)
        working = self.working_copy(entry)
        make_writable(working)
        working.unlink()
        with self.assertRaisesRegex(FIAError, "cannot be read"):
            analyze_case(self.case_dir, today=TODAY)
        details = self.events()[-1]["details"]
        self.assertEqual((details["actual_sha256"], details["reason"]),
                         (None, "cannot be read (FileNotFoundError)"))

    def test_source_changed_during_copy_is_logged_and_nothing_is_registered(self) -> None:
        source = self.sources["plist"]

        def copy_then_change(src, target, limit=None):
            result = copy_with_hash(src, target, limit)
            with source.open("ab") as stream:
                stream.write(b"later")
            return result

        with mock.patch("fia.evidence.copy_with_hash", copy_then_change):
            with self.assertRaisesRegex(FIAError, "Source changed"):
                add_evidence(self.case_dir, source, today=TODAY)
        self.assertEqual(self.events()[-1]["action"], "evidence.acquisition_aborted")
        self.assertEqual(load_registry(self.layout), [])
        self.assertEqual(sorted(p.name for p in self.layout.evidence_dir.iterdir()),
                         ["registry.json"])
        self.assertTrue(verify_case(self.case_dir)["verified"])

    def test_verification_writes_nothing(self) -> None:
        add_evidence(self.case_dir, self.sources["plist"], today=TODAY)
        analyze_case(self.case_dir, today=TODAY)
        build_report(self.case_dir)
        (self.layout.reports_dir / "report.html").write_text("tampered", encoding="utf-8")
        before = snapshot(self.tmp)
        self.assertFalse(verify_case(self.case_dir)["verified"])
        self.assertEqual(snapshot(self.tmp), before)

    def test_expired_authorization_cannot_create_a_case(self) -> None:
        auth = Authorization.create("REF", ["plist"], "2029-12-31")
        with self.assertRaisesRegex(FIAError, "expired"):
            init_case(self.tmp / "new", "NEW-1", "T", "E", auth, today=TODAY)
        self.assertFalse((self.tmp / "new").exists())

    def test_labels_refuse_direction_overrides_and_controls_but_keep_zwnj(self) -> None:
        for bad in ("Ali‮evil", "a⁦b", "x\x7fy", "x\x85y", "line sep"):
            with self.subTest(repr(bad)), self.assertRaises(FIAError):
                clean_label("Examiner", bad)
        self.assertEqual(clean_label("Examiner", "مي‌را"), "مي‌را")

    def test_open_regular_refuses_links_and_hashing_stops_at_the_limit(self) -> None:
        with self.assertRaisesRegex(FIAError, "grew beyond"):
            sha256_file(self.sources["plist"], limit=5)
        link = self.tmp / "link.plist"
        try:
            link.symlink_to(self.sources["plist"])
        except (OSError, NotImplementedError):
            self.skipTest("symbolic links are not available here")
        if not getattr(os, "O_NOFOLLOW", 0):
            self.skipTest("O_NOFOLLOW is not available here")
        with self.assertRaises(OSError):
            open_regular(link)

    @unittest.skipUnless(hasattr(os, "mkfifo"), "FIFOs are POSIX only")
    def test_open_regular_does_not_block_on_a_fifo(self) -> None:
        fifo = self.tmp / "pipe"
        os.mkfifo(fifo)
        with self.assertRaisesRegex(FIAError, "Not a regular file"):
            open_regular(fifo)



class ReReviewSqliteTextTest(unittest.TestCase):
    """N1: SQLite text functions stop at NUL; text must be read as bytes in the database's
    encoding."""

    def database(self, encoding: str, rows: list[tuple]) -> Path:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        path = Path(self._tmp.name) / "text.db"
        connection = sqlite3.connect(path)
        connection.execute(f"PRAGMA encoding = '{encoding}'")
        connection.execute("CREATE TABLE messages (id, sender, recipient, body, sent_at, direction)")
        connection.executemany("INSERT INTO messages VALUES (?, ?, ?, ?, ?, ?)", rows)
        connection.commit()
        connection.close()
        return path

    def run_on(self, path: Path, limits: Limits = Limits()) -> EngineOutput:
        return SyntheticMessagesEngine().run(EngineContext("e", sha256(path), path, limits))

    def test_text_with_nul_is_kept_whole_in_utf8_and_utf16(self) -> None:
        row = (1, "alice\x00(hidden)", "b", "hello\x00world مرحبا", 1700000000, "incoming")
        for encoding in ("UTF-8", "UTF-16le", "UTF-16be"):
            with self.subTest(encoding):
                output = self.run_on(self.database(encoding, [row]))
                data = output.artifacts[0].data
                self.assertEqual((data["sender"], data["body"]), (row[1], row[3]))
                self.assertEqual((output.status, output.warnings), ("ok", []))

    def test_text_is_cut_by_characters_without_splitting_one(self) -> None:
        text = "مرحبا بالعالم"  # two bytes per letter in UTF-8
        output = self.run_on(self.database("UTF-8", [(1, "a", "b", text, 1700000000, "in")]),
                             Limits(max_text_chars=5))
        self.assertEqual(output.artifacts[0].data["body"], text[:5])
        self.assertIn("rowid 1: 'body' truncated.", output.warnings)


class ReReviewOutputBudgetTest(CaseFixture):
    """H2 (partial in the first round): one large value reached through shared references."""

    def test_shared_large_value_is_bounded_by_the_output_limit(self) -> None:
        value: object = b"\x00" * 4096
        for _ in range(18):
            value = [value, value]
        path = self.tmp / "amplify.plist"
        path.write_bytes(plistlib.dumps(value, fmt=plistlib.FMT_BINARY))
        self.assertLess(path.stat().st_size, 8192)
        limits = Limits()
        output = GenericPlistEngine().run(EngineContext("e", sha256(path), path, limits))
        self.assertEqual(output.status, "partial")
        self.assertLessEqual(output.stats["output_bytes"], limits.max_output_bytes)
        self.assertTrue(any("Output limit" in warning for warning in output.warnings))
        self.assertLess(len(encode_json([a.to_dict() for a in output.artifacts])),
                        64 * 1024 * 1024)

    def test_result_larger_than_the_limit_becomes_an_error(self) -> None:
        add_evidence(self.case_dir, self.sources["plist"], today=TODAY)
        with mock.patch("fia.analysis.RESULT_LIMIT", 1000):
            summaries = analyze_case(self.case_dir, today=TODAY)
        self.assertEqual(summaries[0]["status"], "error")
        result = next(self.layout.results_dir.rglob("*.json")).read_text(encoding="utf-8")
        self.assertIn("result limit", result)
        self.assertTrue(verify_case(self.case_dir)["verified"])


class ReReviewVerifierPolicyTest(CaseFixture):
    def setUp(self) -> None:
        super().setUp()
        self.entry = add_evidence(self.case_dir, self.sources["plist"], today=TODAY)
        analyze_case(self.case_dir, today=TODAY)
        build_report(self.case_dir)

    def test_desktop_metadata_and_crash_leftovers_warn_instead_of_failing(self) -> None:  # N2
        (self.layout.reports_dir / ".DS_Store").write_bytes(b"\x00")
        # The same call write_bytes_atomic makes, so the name is a real interrupted write's.
        descriptor, temp_name = tempfile.mkstemp(dir=self.layout.reports_dir,
                                                 prefix=".report.json.", suffix=".tmp")
        os.close(descriptor)
        result = verify_case(self.case_dir)
        self.assertTrue(result["verified"], result)
        warning = next(c for c in result["checks"] if c["check"] == "case.leftover_files")
        self.assertIn("reports/.DS_Store", warning["detail"])
        self.assertIn(f"reports/{Path(temp_name).name}", warning["detail"])

    def test_result_path_through_a_link_is_refused(self) -> None:  # N3
        result_file = next(self.layout.results_dir.rglob("*.json"))
        result_file.unlink()
        try:
            result_file.symlink_to(self.layout.root / self.entry["manifest"])
        except (OSError, NotImplementedError):
            self.skipTest("symbolic links are not available here")
        events_before = len(self.events())
        with self.assertRaisesRegex(FIAError, "goes through a link"):
            analyze_case(self.case_dir, today=TODAY)
        self.assertEqual(len(self.events()), events_before)

    def test_case_written_under_older_label_rules_still_opens(self) -> None:  # N4
        data = json.loads(self.layout.case_file.read_text(encoding="utf-8"))
        data["authorization"]["reference"] = "LAB\x7f-7"
        raw = (json.dumps(data, indent=2, sort_keys=True, ensure_ascii=False) + "\n").encode()
        self.layout.case_file.write_bytes(raw)
        events = self.events()
        events[0]["details"]["case_file_sha256"] = hashlib.sha256(raw).hexdigest()
        rechain(events)
        self.write_events(events)
        result = verify_case(self.case_dir)
        self.assertNotIn("case.file", failed(result))
        analyze_case(self.case_dir, today=TODAY)

    def test_verify_warns_when_another_operation_holds_the_lock(self) -> None:  # N5
        self.layout.lock_file.write_text("pid=1\n", encoding="utf-8")
        result = verify_case(self.case_dir)
        statuses = {c["check"]: c["status"] for c in result["checks"]}
        self.assertEqual(statuses["case.lock"], "warn")


class ReReviewAbortLoggingTest(CaseFixture):
    """Every acquisition failure after the source is first read is logged."""

    def test_source_growing_during_the_first_hash_is_logged(self) -> None:
        def grows(path, limit=None):
            raise FIAError(f"{path.name} grew beyond the {limit}-byte limit while being read")

        with mock.patch("fia.evidence.sha256_file", grows):
            with self.assertRaisesRegex(FIAError, "grew beyond"):
                add_evidence(self.case_dir, self.sources["plist"], today=TODAY)
        event = self.events()[-1]
        self.assertEqual(event["action"], "evidence.acquisition_aborted")
        self.assertIsNone(event["details"]["sha256_before_copy"])

    def test_leftover_folder_is_explained_and_logged(self) -> None:
        digest = sha256(self.sources["plist"])
        from fia.model import stable_id
        (self.layout.evidence_dir / stable_id("TEST-001", digest)).mkdir()
        with self.assertRaisesRegex(FIAError, "left by an interrupted run"):
            add_evidence(self.case_dir, self.sources["plist"], today=TODAY)
        self.assertEqual(self.events()[-1]["action"], "evidence.acquisition_aborted")
        self.assertEqual(load_registry(self.layout), [])

    def test_failed_registry_write_removes_the_copy(self) -> None:
        with mock.patch("fia.evidence.write_json_atomic", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                add_evidence(self.case_dir, self.sources["plist"], today=TODAY)
        self.assertEqual(sorted(p.name for p in self.layout.evidence_dir.iterdir()),
                         ["registry.json"])
        self.assertEqual(self.events()[-1]["details"]["reason"], "OSError")
        self.assertTrue(verify_case(self.case_dir)["verified"])



class EngineFixture(unittest.TestCase):
    """Runs the engines directly on synthetic files written to a temporary folder."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)

    def database(self, rows: list[tuple], encoding: str = "UTF-8", sql: str = "") -> Path:
        path = self.tmp / f"db{len(list(self.tmp.iterdir()))}.sqlite"
        connection = sqlite3.connect(path)
        connection.execute(f"PRAGMA encoding = '{encoding}'")
        connection.execute("CREATE TABLE messages (id, sender, recipient, body, sent_at, direction)")
        connection.executemany("INSERT INTO messages VALUES (?, ?, ?, ?, ?, ?)", rows)
        if sql:
            connection.execute(sql)
        connection.commit()
        connection.close()
        return path

    def sqlite(self, path: Path, limits: Limits = Limits()) -> EngineOutput:
        return SyntheticMessagesEngine().run(EngineContext("e", sha256(path), path, limits))

    def plist(self, value: object, limits: Limits = Limits()) -> EngineOutput:
        path = self.tmp / "value.plist"
        path.write_bytes(plistlib.dumps(value, fmt=plistlib.FMT_BINARY))
        return GenericPlistEngine().run(EngineContext("e", sha256(path), path, limits))

    @staticmethod
    def stored(output: EngineOutput) -> int:
        """Bytes the output takes as JSON, measured independently of the engine's budget."""
        return len(encode_json({"artifacts": [a.to_dict() for a in output.artifacts],
                                "timeline": [e.to_dict() for e in output.timeline],
                                "warnings": output.warnings}))


class ThirdReviewEngineTest(EngineFixture):
    """Third review: empty cells, the output budget in stored bytes, and value cutting."""

    def test_empty_text_and_blob_cells_are_kept_in_every_encoding(self) -> None:
        for encoding in ("UTF-8", "UTF-16le", "UTF-16be"):
            with self.subTest(encoding):
                output = self.sqlite(self.database(
                    [(1, "", "b", b"", 1700000000, ""), (2, "a", "b", "c", 1700000000, "in")],
                    encoding))
                self.assertEqual(output.status, "ok")
                self.assertEqual(len(output.artifacts), 2)
                data = output.artifacts[0].data
                self.assertEqual((data["sender"], data["body"], data["direction"]),
                                 ("", {"blob_base64": ""}, ""))
                self.assertEqual(output.stats["text_encoding"], encoding)

    def test_long_nested_keys_count_against_the_output_budget(self) -> None:
        value: object = list(range(300))
        for depth in range(60):
            value = {f"k{depth}-" + "x" * 1000: value}
        limits = Limits(max_output_bytes=200_000)
        output = self.plist(value, limits)
        self.assertEqual(output.status, "partial")
        self.assertTrue(any("Output limit" in warning for warning in output.warnings))
        self.assertLessEqual(self.stored(output), limits.max_output_bytes)

    def test_json_escapes_count_against_the_output_budget(self) -> None:
        rows = [(i, "\x01" * 1000, "\x00" * 500, "b", 1700000000, "in") for i in range(100)]
        limits = Limits(max_output_bytes=100_000)
        output = self.sqlite(self.database(rows), limits)
        self.assertEqual(output.status, "partial")
        self.assertGreater(len(output.artifacts), 0)
        self.assertLessEqual(self.stored(output), limits.max_output_bytes)

    def test_large_data_value_is_cut_and_the_run_continues(self) -> None:
        output = self.plist({"items": list(range(50)), "thumb": b"\x89PNG" + b"\x00" * 200_000},
                            Limits(max_text_chars=1000))
        self.assertEqual(len(output.artifacts), 51)
        thumb = next(a.data for a in output.artifacts if a.data["key_path"] == "/thumb")
        self.assertEqual(len(base64.b64decode(thumb["value"])), 1000)
        self.assertIn("/thumb: value truncated.", output.warnings)

    def test_invalid_bytes_past_the_kept_characters_do_not_mark_text_undecodable(self) -> None:
        path = self.database([], sql="INSERT INTO messages VALUES (1, CAST(X'68656C6C6FFF' AS "
                                     "TEXT), CAST(X'68FF656C6C6F' AS TEXT), 'b', 1700000000, 'in')")
        data = self.sqlite(path, Limits(max_text_chars=3)).artifacts[0].data
        self.assertEqual(data["sender"], "hel")  # the invalid byte lies past the cut
        # The whole cell fits in the bytes read for three characters, so all of it is kept.
        self.assertEqual(data["recipient"], {"undecodable_text_base64": "aP9lbGxv"})


class FourthReviewEngineTest(EngineFixture):
    """Fourth review: per-value memory of plist key paths, branch-local limits, undecodable text."""

    def test_long_key_path_skips_only_its_branch(self) -> None:
        key, inner = "k" * 100, {"v": 63}
        for level in reversed(range(63)):
            inner = {key: inner, "v": level}
        limits = Limits(max_text_chars=1000)
        output = self.plist({"a_first": 1, "m_deep": inner, "z_last": 2}, limits)
        paths = [artifact.data["key_path"] for artifact in output.artifacts]
        # "/m_deep" is 7 characters and each level adds 101: levels 0 to 9 fit in 1000. Keys
        # are sorted, so the deeper values (under "kkk...") come before each level's "v".
        expected = ["/m_deep" + f"/{key}" * level + "/v" for level in reversed(range(10))]
        self.assertEqual(paths, ["/a_first"] + expected + ["/z_last"])
        self.assertEqual(output.status, "partial")
        self.assertEqual(output.warnings, ["Skipped 1 branches under a key path longer than 1000 "
                                           "characters; the other values were read."])

    def test_long_key_reused_at_every_level_stays_small_in_memory(self) -> None:
        inner: object = plistlib.UID(1)
        for _ in range(63):
            inner = {"\x01" * 20_000: inner}  # JSON writes each as a 6-character escape
        tracemalloc.start()
        try:
            output = self.plist({"a_first": 1, "m_deep": inner, "z_last": 2})
            peak = tracemalloc.get_traced_memory()[1]
        finally:
            tracemalloc.stop()
        self.assertLess(peak, 4 * 1024 * 1024)
        self.assertEqual([a.data["key_path"] for a in output.artifacts], ["/a_first", "/z_last"])

    def test_depth_limit_skips_only_the_deep_branch(self) -> None:
        deep: object = 1
        for _ in range(20):
            deep = {"next": deep}
        output = self.plist({"a": deep, "z": 2}, Limits(max_plist_depth=5))
        self.assertEqual([a.data["key_path"] for a in output.artifacts], ["/z"])
        self.assertIn("Skipped 1 branches nested deeper than 5 levels", output.warnings[0])

    def test_skipped_branches_count_against_the_node_limit(self) -> None:
        output = self.plist({"d": {f"k{i}": [i] for i in range(200)}},
                            Limits(max_plist_depth=1, max_plist_nodes=50))
        self.assertIn("Node limit 50 reached; rest skipped.", output.warnings)

    def test_undecodable_text_keeps_the_invalid_bytes(self) -> None:
        # "éé" then an invalid byte: two characters decode, fewer than the three kept, so the
        # value is undecodable, and the stored bytes must include the invalid one.
        path = self.database([], sql="INSERT INTO messages VALUES (1, CAST(X'C3A9C3A9FF' AS "
                                     "TEXT), CAST(X'FF' || hex(zeroblob(20)) AS TEXT), 'b', "
                                     "1700000000, 'in')")
        output = self.sqlite(path, Limits(max_text_chars=3))
        data = output.artifacts[0].data
        self.assertEqual(base64.b64decode(data["sender"]["undecodable_text_base64"]),
                         b"\xc3\xa9\xc3\xa9\xff")
        kept = base64.b64decode(data["recipient"]["undecodable_text_base64"])
        self.assertEqual(kept, b"\xff" + b"0" * 11)  # the 12 bytes read for three characters
        self.assertNotIn("rowid 1: 'sender' truncated.", output.warnings)
        self.assertIn("rowid 1: 'recipient' truncated.", output.warnings)


class ThirdReviewCaseTest(CaseFixture):
    """Third review: combined report size, leftover rule, links, '..', acquisition cleanup."""

    def test_report_larger_than_the_single_file_limit_still_verifies(self) -> None:
        self.report_case()
        self.assertGreater((self.layout.reports_dir / "report.json").stat().st_size, 1000)
        with single_file_limit(1000, lambda path: path.name == "report.json"):
            result = verify_case(self.case_dir)
        self.assertTrue(result["verified"], failed(result))

    def test_leftover_rule_does_not_cover_forged_names_or_links(self) -> None:
        self.report_case()
        reports = self.layout.reports_dir
        (reports / ".report.json.FORGED.tmp").write_text("{}", encoding="utf-8")
        (reports / "._missing.html").write_bytes(b"x")
        (reports / "._report.html").write_bytes(b"x")  # metadata for a file that exists
        (self.layout.evidence_dir / ".working_copy.partial").write_bytes(b"x")
        outside = self.tmp / "outside.txt"
        outside.write_text("not case data", encoding="utf-8")
        try:
            (reports / ".DS_Store").symlink_to(outside)
        except (OSError, NotImplementedError):
            self.skipTest("symbolic links are not available here")
        result = verify_case(self.case_dir)
        checks = {c["check"]: c for c in result["checks"]}
        self.assertEqual(checks["case.unrecorded_files"]["status"], "fail")
        for name in ("reports/.report.json.FORGED.tmp", "reports/._missing.html",
                     "reports/.DS_Store", "evidence/.working_copy.partial"):
            self.assertIn(name, checks["case.unrecorded_files"]["detail"])
        self.assertIn("reports/._report.html", checks["case.leftover_files"]["detail"])

    def test_a_linked_result_is_a_failed_check_not_an_abort(self) -> None:
        self.report_case()
        result_file = next(self.layout.results_dir.rglob("*.json"))
        copy = self.tmp / "copy.json"
        copy.write_bytes(result_file.read_bytes())
        result_file.unlink()
        try:
            result_file.symlink_to(copy)
        except (OSError, NotImplementedError):
            self.skipTest("symbolic links are not available here")
        relative = result_file.relative_to(self.layout.root).as_posix()
        self.assertIn(f"result.{relative}", failed(verify_case(self.case_dir)))

    def test_dot_dot_in_a_stored_path_is_refused(self) -> None:
        with self.assertRaisesRegex(FIAError, "'..'"):
            self.layout.resolve("results/../results/x.json")

    def failing_manifest_write(self, plant):
        """A manifest write that first lets ``plant`` change the evidence folder, then fails."""
        def write(path, data):
            plant(path.parent)
            raise OSError("simulated failure")
        return mock.patch("fia.evidence.write_bytes_atomic", write)

    def test_cleanup_never_follows_a_swapped_folder(self) -> None:
        originals = self.tmp / "originals"
        originals.mkdir()
        for name in ("manifest.json", "keep.txt"):
            (originals / name).write_text("original", encoding="utf-8")

        def swap(folder: Path) -> None:
            folder.rename(self.tmp / "moved")
            folder.symlink_to(originals, target_is_directory=True)

        try:
            (self.tmp / "probe").symlink_to(originals, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("symbolic links are not available here")
        with self.failing_manifest_write(swap), self.assertRaises(OSError) as raised:
            add_evidence(self.case_dir, self.sources["plist"], today=TODAY)
        self.assertEqual(sorted(p.name for p in originals.iterdir()), ["keep.txt", "manifest.json"])
        self.assertIn("no longer the folder this run created", "\n".join(raised.exception.__notes__))
        self.assertEqual(self.events()[-1]["action"], "evidence.acquisition_aborted")

    def test_cleanup_does_not_change_files_through_a_planted_link(self) -> None:
        target = self.tmp / "read_only.txt"
        target.write_text("original", encoding="utf-8")
        os.chmod(target, stat.S_IREAD)
        self.addCleanup(make_writable, target)

        def plant(folder: Path) -> None:
            (folder / "manifest.json").symlink_to(target)

        try:
            (self.tmp / "probe").symlink_to(target)
        except (OSError, NotImplementedError):
            self.skipTest("symbolic links are not available here")
        with self.failing_manifest_write(plant), self.assertRaises(OSError):
            add_evidence(self.case_dir, self.sources["plist"], today=TODAY)
        self.assertFalse(target.stat().st_mode & stat.S_IWRITE)  # Windows reports 0o444
        self.assertEqual(target.read_text(encoding="utf-8"), "original")
        # What this run did not create is left in place as a sign of tampering, not removed.
        folder = next(p for p in self.layout.evidence_dir.iterdir() if p.is_dir())
        self.assertTrue((folder / "manifest.json").is_symlink())

    @unittest.skipUnless(sys.platform.startswith("linux"), "needs file names that are not UTF-8")
    def test_source_path_that_is_not_utf8_is_refused_clearly(self) -> None:
        source = Path(os.fsdecode(bytes(self.tmp) + b"/\xe4\xe5.plist"))
        source.write_bytes(self.sources["plist"].read_bytes())
        with self.assertRaisesRegex(FIAError, "not valid UTF-8"):
            add_evidence(self.case_dir, source, today=TODAY)
        self.assertEqual(load_registry(self.layout), [])

    def test_failure_to_log_an_abort_keeps_the_original_error(self) -> None:
        def copy_fails(*args, **kwargs):
            raise FIAError("simulated copy failure")

        real_append = custody.append_event

        def append(path, action, *args, **kwargs):
            if action == "evidence.acquisition_aborted":
                raise ValueError("simulated logging failure")
            return real_append(path, action, *args, **kwargs)

        with mock.patch("fia.evidence.copy_with_hash", copy_fails), \
                mock.patch("fia.evidence.custody.append_event", append):
            with self.assertRaisesRegex(FIAError, "simulated copy failure") as raised:
                add_evidence(self.case_dir, self.sources["plist"], today=TODAY)
        self.assertIn("could not be logged", "\n".join(raised.exception.__notes__))


def listed(result: dict, check: str) -> list[str]:
    """The file names a case check lists after its colon."""
    detail = next(c["detail"] for c in result["checks"] if c["check"] == check)
    return sorted(detail.split(": ", 1)[1].split(", "))


class FourthReviewCaseTest(CaseFixture):
    """Fourth review: recorded results read at their own size, desktop metadata names."""

    def test_results_larger_than_the_single_file_limit_report_and_verify(self) -> None:
        add_evidence(self.case_dir, self.sources["plist"], today=TODAY)
        analyze_case(self.case_dir, today=TODAY)
        results = self.layout.results_dir
        self.assertGreater(next(results.rglob("*.json")).stat().st_size, 1000)
        # Stands in for a result written before the single-file limit existed.
        with single_file_limit(1000, lambda path: results in path.parents):
            build_report(self.case_dir)
            result = verify_case(self.case_dir)
        self.assertTrue(result["verified"], failed(result))

    def test_unreadable_recorded_result_is_a_failed_check_not_an_abort(self) -> None:
        add_evidence(self.case_dir, self.sources["plist"], today=TODAY)
        analyze_case(self.case_dir, today=TODAY)
        result_file = next(self.layout.results_dir.rglob("*.json"))
        real_read_bytes = storage.read_bytes

        def unreadable(path, size):
            if path == result_file:
                raise OSError("simulated read failure after the hash matched")
            return real_read_bytes(path, size)

        with mock.patch("fia.report.read_bytes", unreadable):
            result = verify_case(self.case_dir)
        relative = result_file.relative_to(self.layout.root).as_posix()
        self.assertIn(f"result.{relative}", failed(result))

    def test_metadata_for_a_folder_and_names_in_any_case_only_warn(self) -> None:
        entry = self.report_case()
        folder_metadata = f"evidence/._{entry['evidence_id']}"  # macOS metadata for a folder
        (self.layout.root / folder_metadata).write_bytes(b"x")
        (self.layout.reports_dir / "Desktop.ini").write_bytes(b"x")
        (self.layout.reports_dir / "THUMBS.DB").write_bytes(b"x")
        result = verify_case(self.case_dir)
        self.assertTrue(result["verified"], failed(result))
        self.assertEqual(listed(result, "case.leftover_files"),
                         sorted([folder_metadata, "reports/Desktop.ini", "reports/THUMBS.DB"]))

    def test_metadata_names_without_a_real_neighbour_fail(self) -> None:
        self.report_case()
        # The folder itself, its parent, a name Windows would read as "report.html", and
        # desktop names spelled with non-ASCII look-alike letters (long s, Kelvin sign).
        names = ["._", "._.", "._..", "._report.html.", "thumb\u017f.db", "des\u212atop.ini"]
        for name in names:
            (self.layout.reports_dir / name).write_bytes(b"x")
        result = verify_case(self.case_dir)
        self.assertIn("case.unrecorded_files", failed(result))
        self.assertEqual(listed(result, "case.unrecorded_files"),
                         sorted(f"reports/{name}" for name in names))



class FifthReviewEngineTest(EngineFixture):
    """Fifth review: work per visit of a shared dictionary, the exact key-path bound, non-text
    keys and UTF-16 undecodable text."""

    def run_file(self, path: Path, limits: Limits = Limits()) -> EngineOutput:
        return GenericPlistEngine().run(EngineContext("e", sha256(path), path, limits))

    def test_key_path_of_exactly_the_limit_is_kept(self) -> None:
        output = self.plist({"abcdefghi": 1, "abcdefghij": 2}, Limits(max_text_chars=10))
        self.assertEqual([a.data["key_path"] for a in output.artifacts], ["/abcdefghi"])
        self.assertEqual(output.warnings, ["Skipped 1 branches under a key path longer than 10 "
                                           "characters; the other values were read."])

    def test_huge_non_text_key_is_never_converted_to_text(self) -> None:
        # The text of a 4 MB data key is a 16 MB repr, which cannot fit in a key path anyway.
        path = self.tmp / "huge_key.plist"
        plist_with_data_key(path, "\x01" * 4_000_000, 1)
        tracemalloc.start()
        try:
            output = self.run_file(path)
            peak = tracemalloc.get_traced_memory()[1]
        finally:
            tracemalloc.stop()
        self.assertLess(peak, 12 * 1024 * 1024)
        self.assertEqual((output.status, output.artifacts), ("partial", []))
        self.assertIn("Skipped 1 branches under a key path longer than 65536 characters; the "
                      "other values were read.", output.warnings)

    def test_shared_dictionary_is_not_reworked_on_every_visit(self) -> None:
        # One dictionary referenced 25,000 times, whose 65,533-byte data key has a 262 KB repr.
        # Building it again on every visit took seconds; a 1 MB key took minutes before keys
        # that cannot fit were left unconverted.
        path = self.tmp / "shared.plist"
        plist_with_data_key(path, "\x01" * 65_533, 25_000)
        started = time.process_time()
        output = self.run_file(path)
        self.assertLess(time.process_time() - started, 2)
        self.assertEqual((output.status, output.artifacts), ("partial", []))
        self.assertIn("Node limit 50000 reached; rest skipped.", output.warnings)

    def test_non_text_keys_are_shown_as_text_with_a_warning(self) -> None:
        path = self.tmp / "bytes_key.plist"
        plist_with_data_key(path, "ab", 1)
        output = self.run_file(path)
        self.assertEqual([a.provenance.locator["key_path"] for a in output.artifacts],
                         [[0, "b'ab'"]])
        self.assertIn("Some dictionary keys were not text and were converted to text; such "
                      "keys can collide.", output.warnings)

    def test_undecodable_utf16_text_keeps_its_bytes(self) -> None:
        # A lone low surrogate (U+DC00) then "a", in a UTF-16LE database.
        path = self.database([], "UTF-16le", sql="INSERT INTO messages VALUES (1, "
                             "CAST(X'00DC6100' AS TEXT), 'r', 'b', 1700000000, 'in')")
        output = self.sqlite(path, Limits(max_text_chars=3))
        sender = output.artifacts[0].data["sender"]
        self.assertEqual(base64.b64decode(sender["undecodable_text_base64"]), b"\x00\xdc\x61\x00")
        self.assertNotIn("rowid 1: 'sender' truncated.", output.warnings)


class FifthReviewCaseTest(CaseFixture):
    """Fifth review: a recorded file is hashed before it is loaded, and the bytes parsed are
    the bytes hashed."""

    def test_reads_are_sized_by_the_file_and_follow_a_file_that_grows(self) -> None:
        path = self.tmp / "growing.json"
        path.write_bytes(b"x" * 100)
        real_fstat = os.fstat

        def size_seen_before_growth(descriptor):
            info = real_fstat(descriptor)
            return mock.Mock(st_size=10, st_mode=info.st_mode)

        with mock.patch("fia.storage.os.fstat", size_seen_before_growth):
            self.assertEqual(storage.read_bytes(path, 1000), b"x" * 100)
            with self.assertRaisesRegex(FIAError, "exceeds 50 bytes"):
                storage.read_bytes(path, 50)

    def test_replaced_result_is_refused_without_loading_it(self) -> None:
        add_evidence(self.case_dir, self.sources["plist"], today=TODAY)
        analyze_case(self.case_dir, today=TODAY)
        result_file = next(self.layout.results_dir.rglob("*.json"))
        make_writable(result_file)
        result_file.write_bytes(b"\x00" * 8 * 1024 * 1024)
        tracemalloc.start()
        try:
            with self.assertRaisesRegex(FIAError, "does not match its custody record"):
                build_report(self.case_dir)
            peak = tracemalloc.get_traced_memory()[1]
        finally:
            tracemalloc.stop()
        self.assertLess(peak, 4 * 1024 * 1024)

    def test_bytes_parsed_are_the_bytes_hashed(self) -> None:
        add_evidence(self.case_dir, self.sources["plist"], today=TODAY)
        analyze_case(self.case_dir, today=TODAY)
        result_file = next(self.layout.results_dir.rglob("*.json"))
        recorded = sha256(result_file)
        make_writable(result_file)
        result_file.write_text(json.dumps({"forged": True}), encoding="utf-8")

        def hash_before_the_swap(path, limit=None):
            # The file is swapped after it is hashed: the hash seen is the recorded one.
            if path == result_file:
                return recorded, path.stat().st_size
            return sha256_file(path, limit)

        with mock.patch("fia.report.sha256_file", hash_before_the_swap):
            with self.assertRaisesRegex(FIAError, "does not match its custody record"):
                build_report(self.case_dir)
            result = verify_case(self.case_dir)
        relative = result_file.relative_to(self.layout.root).as_posix()
        self.assertIn(f"result.{relative}", failed(result))


class SixthReviewEngineTest(EngineFixture):
    """Sixth review: the text of a shared key is kept once, and a data key is measured by its
    text, not by the bound used to avoid converting it."""

    def run_file(self, path: Path, limits: Limits = Limits()) -> EngineOutput:
        return GenericPlistEngine().run(EngineContext("e", sha256(path), path, limits))

    def test_distinct_dictionaries_sharing_a_key_keep_one_copy_of_its_text(self) -> None:
        # 2,000 dictionaries share one 65,533-byte printable data key, whose 65,536-character
        # text fits but whose key path does not. A copy per dictionary peaked at 126 MiB; the
        # 24,999 the node limit allows took 1.6 GB for a 340 KB file.
        path = self.tmp / "shared_key.plist"
        plist_with_data_key(path, "a" * 65_533, 2_000, distinct=True)
        tracemalloc.start()
        try:
            output = self.run_file(path)
            peak = tracemalloc.get_traced_memory()[1]
        finally:
            tracemalloc.stop()
        self.assertLess(peak, 16 * 1024 * 1024)
        self.assertEqual((output.status, output.artifacts), ("partial", []))
        self.assertIn("Skipped 2000 branches under a key path longer than 65536 characters; "
                      "the other values were read.", output.warnings)

    def test_printable_data_key_is_measured_by_its_text(self) -> None:
        # The text b'aaa...' is 43 characters; four characters per byte (163) would not fit.
        path = self.tmp / "printable_key.plist"
        plist_with_data_key(path, "a" * 40, 1)
        output = self.run_file(path, Limits(max_text_chars=100))
        self.assertEqual([a.provenance.locator["key_path"] for a in output.artifacts],
                         [[0, "b'" + "a" * 40 + "'"]])


class SixthReviewCaseTest(CaseFixture):
    """Sixth review: a malformed result record is a failed check, reads never block on a FIFO,
    and each folder is listed once when leftovers are checked."""

    def result_event(self) -> tuple[list[dict], dict]:
        add_evidence(self.case_dir, self.sources["plist"], today=TODAY)
        analyze_case(self.case_dir, today=TODAY)
        events = self.events()
        return events, next(e for e in events if e["action"] == "analysis.completed")

    def test_result_record_without_its_hash_is_a_failed_check(self) -> None:
        events, event = self.result_event()
        del event["details"]["result_sha256"]
        rechain(events)
        self.write_events(events)
        self.assertIn(f"result.{event['details']['result_file']}",
                      failed(verify_case(self.case_dir)))

    def test_result_with_a_list_as_evidence_id_is_a_failed_check(self) -> None:
        events, event = self.result_event()
        result_file = self.layout.resolve(event["details"]["result_file"])
        make_writable(result_file)
        result_file.write_text(json.dumps({"evidence_id": [1], "evidence_sha256": "0" * 64}),
                               encoding="utf-8")
        event["details"]["result_sha256"] = sha256(result_file)
        rechain(events)
        self.write_events(events)
        self.assertIn(f"result.{event['details']['result_file']}",
                      failed(verify_case(self.case_dir)))

    @unittest.skipUnless(hasattr(os, "mkfifo") and hasattr(signal, "alarm"), "POSIX only")
    def test_read_does_not_block_on_a_fifo_swapped_in_after_the_check(self) -> None:
        fifo = self.tmp / "pipe"
        os.mkfifo(fifo)

        def blocked(signum, frame):
            raise TimeoutError("read_bytes blocked on a FIFO")

        previous = signal.signal(signal.SIGALRM, blocked)
        signal.alarm(5)
        try:
            # The FIFO replaces the file after the regular-file check.
            with mock.patch.object(Path, "is_file", return_value=True):
                with self.assertRaisesRegex(FIAError, "Not a regular file"):
                    storage.read_bytes(fifo, 100)
        finally:
            signal.alarm(0)
            signal.signal(signal.SIGALRM, previous)

    def test_each_folder_is_listed_once_for_appledouble_names(self) -> None:
        self.report_case()
        for index in range(30):
            (self.layout.reports_dir / f"._m{index}").write_bytes(b"")
        real_listdir = os.listdir
        with mock.patch("fia.verify.os.listdir", side_effect=real_listdir) as listdir:
            result = verify_case(self.case_dir)
        self.assertIn("case.unrecorded_files", failed(result))
        self.assertEqual(listdir.call_count, 1)


class SeventhReviewEngineTest(EngineFixture):
    """Seventh review: a shared dictionary is sorted once, however often it is referenced."""

    def test_shared_dictionary_of_long_two_byte_keys_is_sorted_once(self) -> None:
        # 32 keys of 65,535 CJK characters that differ only at the end, in random order: each
        # fits, but their key paths do not, so nothing stops the walk before the node limit.
        # Python compares such keys one character at a time; sorting them again on each of the
        # 1,516 visits took about 4.4 s, against 0.02 s when sorted once.
        keys = ["\u4e00" * 65_534 + chr(0x4e01 + index) for index in range(32)]
        random.Random(7).shuffle(keys)
        path = self.tmp / "cjk_keys.plist"
        path.write_bytes(plistlib.dumps([{key: 0 for key in keys}] * 1_516,
                                        fmt=plistlib.FMT_BINARY, sort_keys=False))
        started = time.process_time()
        output = GenericPlistEngine().run(EngineContext("e", sha256(path), path, Limits()))
        self.assertLess(time.process_time() - started, 1)
        self.assertEqual((output.status, output.artifacts), ("partial", []))


if __name__ == "__main__":
    unittest.main()
