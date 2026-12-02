"""Time budget and cancellation for the built-in engines (KI-003), and text in several scripts.
All evidence is synthetic."""

from __future__ import annotations

import json
import sqlite3
import subprocess
import sys
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from fia_helpers import TODAY, CaseTestCase

from fia.analysis import analyze_case, result_path
from fia.engines.base import EngineContext, Limits
from fia.engines.plist_generic import GenericPlistEngine
from fia.engines.sqlite_messages import SyntheticMessagesEngine
from fia.evidence import add_evidence
from fia.storage import CaseLayout
from fia.synthetic import write_messages_db, write_settings_plist
from fia.verify import verify_case

LARGE_ROWS = 100_000
NO_ROW_LIMIT = Limits(max_rows=10 * LARGE_ROWS)
# Text in several scripts: ASCII, accented Latin, CJK, Arabic with diacritics, and emoji outside
# the Basic Multilingual Plane (four bytes in UTF-8, a surrogate pair in UTF-16).
SCRIPTS = {"ascii": "Synthetic text", "latin": "Žluťoučký kůň", "cjk": "合成测试数据文本",
           "arabic": "نَصٌّ تَجْرِيبِيٌّ", "emoji": "🧪🔬📱🧾✅"}


def write_large_db(path: Path) -> Path:
    """More rows than can be read in a short time budget."""
    return write_messages_db(path, [(index, "+1-555-0100", "+1-555-0101", f"Synthetic {index}",
                                     1_700_000_000 + index, "outgoing")
                                    for index in range(1, LARGE_ROWS + 1)])


def context_for(path: Path, seconds: float | None = None, cancel: threading.Event | None = None,
                limits: Limits = Limits()) -> EngineContext:
    deadline = None if seconds is None else time.monotonic() + seconds
    return EngineContext("E-TEST", "0" * 64, path, limits, deadline=deadline, cancel=cancel)


class SqliteTimeBudgetTest(CaseTestCase):
    def test_a_long_read_stops_at_the_deadline_and_keeps_the_rows_read(self) -> None:
        path = write_large_db(self.tmp / "large.db")
        started = time.monotonic()
        output = SyntheticMessagesEngine().run(context_for(path, seconds=0.2,
                                                           limits=NO_ROW_LIMIT))
        elapsed = time.monotonic() - started
        self.assertEqual(output.status, "partial")
        read = output.stats["rows_read"]
        self.assertGreater(read, 0)
        self.assertLess(read, LARGE_ROWS)
        self.assertEqual(len(output.artifacts), read)
        self.assertIn(f"Time limit reached; only the first {read} rows were read.",
                      output.warnings)
        self.assertLess(elapsed, 2.0)  # reading every row takes several seconds

    def test_sqlite_itself_is_interrupted_not_only_checked_between_rows(self) -> None:
        path = write_messages_db(self.tmp / "m.db")
        with mock.patch("fia.engines.sqlite_messages.PROGRESS_STEPS", 1):
            output = SyntheticMessagesEngine().run(context_for(path, seconds=-1))
        self.assertEqual(output.status, "error")
        self.assertEqual(output.warnings,
                         ["Time limit reached before the 'messages' table was read."])

    def test_cancellation_stops_the_run(self) -> None:
        cancel = threading.Event()
        cancel.set()
        output = SyntheticMessagesEngine().run(
            context_for(write_messages_db(self.tmp / "m.db"), cancel=cancel))
        self.assertEqual(output.status, "partial")
        self.assertEqual(output.warnings, ["Run cancelled; only the first 0 rows were read."])

    def test_a_run_without_a_deadline_reads_everything(self) -> None:
        output = SyntheticMessagesEngine().run(context_for(write_messages_db(self.tmp / "m.db")))
        self.assertEqual(output.stats["rows_read"], 4)

    def test_the_run_limit_reaches_a_v1_engine_through_the_runner(self) -> None:
        entry = add_evidence(self.case_dir, write_large_db(self.tmp / "large.db"), today=TODAY)
        analyze_case(self.case_dir, today=TODAY,
                     limits=Limits(max_rows=NO_ROW_LIMIT.max_rows, max_seconds=0.2))
        layout = CaseLayout(self.case_dir.resolve())
        path = result_path(layout, entry["evidence_id"], SyntheticMessagesEngine.manifest.engine_id)
        result = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(result["status"], "partial")
        self.assertTrue(any(w.startswith("Time limit reached") for w in result["warnings"]))
        self.assertLess(result["elapsed_seconds"], 2.0)
        self.assertTrue(verify_case(self.case_dir)["verified"])


class RowidTest(CaseTestCase):
    """Locators and artifact IDs use SQLite's real row id even when a column hides one of its
    names, and a table without a readable row id is refused."""

    def make(self, columns: str, without_rowid: bool = False) -> Path:
        path = self.tmp / "rowid.db"
        connection = sqlite3.connect(path)
        with connection:
            connection.execute(f"CREATE TABLE messages ({columns})"
                               + (" WITHOUT ROWID" if without_rowid else ""))
            connection.executemany(
                "INSERT INTO messages (id, sender, recipient, body, sent_at, direction) "
                "VALUES (?, 'a', 'b', ?, 1700000000, 'incoming')", [(1, "first"), (2, "second")])
            if "rowid" in columns.lower() or "oid" in columns.lower():
                connection.execute("UPDATE messages SET " + ", ".join(
                    f"{name} = 7" for name in ("rowid", "_rowid_", "oid")
                    if f"{name} " in columns.lower()))
        connection.close()
        return path

    BASE = "id INTEGER, sender TEXT, recipient TEXT, body TEXT, sent_at INTEGER, direction TEXT"

    def test_a_column_named_rowid_does_not_replace_the_real_row_id(self) -> None:
        for hidden in ("rowid INTEGER, ", "ROWID INTEGER, ", "rowid INTEGER, _rowid_ INTEGER, "):
            with self.subTest(hidden):
                path = self.make(hidden + self.BASE)
                output = SyntheticMessagesEngine().run(context_for(path))
                self.assertEqual(output.status, "ok", output.warnings)
                self.assertEqual([a.provenance.locator["rowid"] for a in output.artifacts], [1, 2])
                self.assertEqual(len({a.artifact_id for a in output.artifacts}), 2)
                path.unlink()

    def test_every_row_id_name_hidden_or_without_rowid_is_unsupported(self) -> None:
        for columns, without_rowid in (
                ("rowid INTEGER, _rowid_ INTEGER, oid INTEGER, " + self.BASE, False),
                (self.BASE.replace("id INTEGER", "id INTEGER PRIMARY KEY"), True)):
            with self.subTest(without_rowid=without_rowid):
                output = SyntheticMessagesEngine().run(context_for(self.make(columns,
                                                                             without_rowid)))
                self.assertEqual(output.status, "unsupported")
                self.assertIn("no readable row id", output.warnings[0])
                (self.tmp / "rowid.db").unlink()


class PlistTimeBudgetTest(CaseTestCase):
    def test_a_passed_deadline_stops_the_walk(self) -> None:
        path = write_settings_plist(self.tmp / "s.plist")
        output = GenericPlistEngine().run(context_for(path, seconds=-1))
        self.assertEqual(output.status, "partial")
        self.assertEqual(output.artifacts, [])
        self.assertIn("Time limit reached; rest skipped.", output.warnings)

    def test_cancellation_stops_the_walk(self) -> None:
        cancel = threading.Event()
        cancel.set()
        output = GenericPlistEngine().run(
            context_for(write_settings_plist(self.tmp / "s.plist"), cancel=cancel))
        self.assertIn("Run cancelled; rest skipped.", output.warnings)


class ScriptsTest(CaseTestCase):
    """Values in each script are kept whole, and cut at the text limit without splitting a
    character, in UTF-8 and UTF-16 databases and in plists."""

    def test_sqlite_text_in_each_script_and_encoding(self) -> None:
        for encoding in ("UTF-8", "UTF-16le", "UTF-16be"):
            for name, text in SCRIPTS.items():
                with self.subTest(encoding=encoding, script=name):
                    path = self.tmp / f"{name}-{encoding}.db"
                    connection = sqlite3.connect(path)
                    with connection:
                        connection.execute(f"PRAGMA encoding = '{encoding}'")
                        connection.execute("CREATE TABLE messages (id INTEGER PRIMARY KEY, "
                                           "sender TEXT, recipient TEXT, body TEXT, "
                                           "sent_at INTEGER, direction TEXT)")
                        connection.execute("INSERT INTO messages VALUES (1, ?, ?, ?, ?, ?)",
                                           (text, text, text, 1_700_000_000, "incoming"))
                    connection.close()
                    whole = SyntheticMessagesEngine().run(context_for(path))
                    self.assertEqual(whole.status, "ok", whole.warnings)
                    self.assertEqual(whole.artifacts[0].data["body"], text)
                    cut = SyntheticMessagesEngine().run(
                        context_for(path, limits=Limits(max_text_chars=3)))
                    self.assertEqual(cut.artifacts[0].data["body"], text[:3])

    def test_plist_text_in_each_script(self) -> None:
        # One-character keys, so a three-character text limit cuts the values, not key paths.
        data = {str(index): text for index, text in enumerate(SCRIPTS.values())}
        for binary in (True, False):
            for limit, expected in ((Limits().max_text_chars, data),
                                    (3, {key: text[:3] for key, text in data.items()})):
                with self.subTest(binary=binary, limit=limit):
                    path = self.tmp / f"scripts-{binary}-{limit}.plist"
                    write_settings_plist(path, binary=binary, data=data)
                    output = GenericPlistEngine().run(
                        context_for(path, limits=Limits(max_text_chars=limit)))
                    values = {a.data["key_path"]: a.data["value"] for a in output.artifacts}
                    self.assertEqual(values, {f"/{key}": text for key, text in expected.items()})


class BenchmarkScriptTest(unittest.TestCase):
    def test_benchmark_runs_every_script_and_engine(self) -> None:
        script = Path(__file__).resolve().parents[1] / "scripts" / "benchmark_engines.py"
        completed = subprocess.run([sys.executable, "-B", str(script), "--rows", "5",
                                    "--chars", "10"], capture_output=True, text=True,
                                   timeout=300, check=False)
        self.assertEqual(completed.returncode, 0, completed.stderr)
        report = json.loads(completed.stdout)
        self.assertEqual(report["schema"], "fia.engine-benchmark/1")
        self.assertEqual({(run["script"], run["engine"]) for run in report["runs"]},
                         {(name, engine) for name in SCRIPTS
                          for engine in ("fia.sqlite.synthetic_messages", "fia.plist.generic")})
        for run in report["runs"]:
            self.assertEqual((run["status"], run["values"]), ("ok", 5), run)
