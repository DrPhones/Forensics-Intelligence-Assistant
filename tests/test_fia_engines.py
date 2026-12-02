"""Engine behaviour on malformed, partial and oversized synthetic input."""

from __future__ import annotations

import plistlib
import random
import sqlite3
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

from fia_helpers import TODAY, CaseTestCase, sha256

from fia.analysis import analyze_case
from fia.engines.base import EngineContext, EngineManifest, Limits
from fia.engines.plist_generic import GenericPlistEngine
from fia.engines.sqlite_messages import SyntheticMessagesEngine
from fia.evidence import add_evidence, detect_type
from fia.synthetic import MESSAGES, write_messages_db, write_settings_plist
from fia.verify import verify_case


class EngineTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)

    def run_engine(self, engine, path: Path, limits: Limits = Limits()):
        digest_before = sha256(path)
        output = engine.run(EngineContext("evidence", digest_before, path, limits))
        self.assertEqual(sha256(path), digest_before, "engines must not modify their input")
        return output


class SqliteEngineTest(EngineTestCase):
    def db(self, name: str, rows=MESSAGES) -> Path:
        return write_messages_db(self.tmp / name, rows)

    def test_corrupt_databases_report_errors_without_raising(self) -> None:
        data = self.db("good.db").read_bytes()
        variants = {"truncated": data[:5000], "header_only": data[:16] + b"x" * 84,
                    "garbage_pages": data[:8192] + b"\xff" * 4096}
        for name, blob in variants.items():
            path = self.tmp / f"{name}.db"
            path.write_bytes(blob)
            with self.subTest(name):
                output = self.run_engine(SyntheticMessagesEngine(), path)
                self.assertEqual(output.status, "error")
                self.assertEqual(output.artifacts, [])

    def test_unusual_characters_in_the_path_are_encoded(self) -> None:
        folder = self.tmp / "folder #1 %20 [x]"
        folder.mkdir()
        output = self.run_engine(SyntheticMessagesEngine(), self.db("folder #1 %20 [x]/m #%.db"))
        self.assertEqual((output.status, len(output.artifacts)), ("partial", 4))

    def test_unknown_schema_is_unsupported(self) -> None:
        path = self.tmp / "other.db"
        connection = sqlite3.connect(path)
        connection.execute("CREATE TABLE notes (id INTEGER)")
        connection.commit()
        connection.close()
        self.assertEqual(self.run_engine(SyntheticMessagesEngine(), path).status, "unsupported")
        path2 = self.tmp / "partial_schema.db"
        connection = sqlite3.connect(path2)
        connection.execute("CREATE TABLE messages (id INTEGER, body TEXT)")
        connection.commit()
        connection.close()
        output = self.run_engine(SyntheticMessagesEngine(), path2)
        self.assertEqual(output.status, "unsupported")
        self.assertIn("lacks columns", output.warnings[0])

    def test_invalid_timestamps_become_unknown_and_keep_the_raw_value(self) -> None:
        rows = [(1, "a", "b", "x", 10**15, "outgoing"), (2, "a", "b", "y", "yesterday", "incoming"),
                (3, "a", "b", "z", -5, "incoming")]
        output = self.run_engine(SyntheticMessagesEngine(), self.db("times.db", rows))
        self.assertEqual(output.status, "partial")
        self.assertEqual([e.timestamp_utc for e in output.timeline], [None, None, None])
        self.assertEqual(output.timeline[1].original["raw"], "yesterday")

    def test_row_and_text_limits(self) -> None:
        rows = [(i, "a", "b", "x" * 50, 1_700_000_000 + i, "outgoing") for i in range(1, 11)]
        output = self.run_engine(SyntheticMessagesEngine(), self.db("big.db", rows),
                                 Limits(max_rows=5, max_text_chars=10))
        self.assertEqual(len(output.artifacts), 5)
        self.assertEqual(len(output.artifacts[0].data["body"]), 10)
        self.assertEqual(output.status, "partial")
        self.assertTrue(any("Row limit" in w for w in output.warnings))

    def test_wal_mode_and_companion_files_are_noted_at_acquisition(self) -> None:
        from fia.evidence import sqlite_notes
        path = self.tmp / "wal.db"
        connection = sqlite3.connect(path)
        connection.execute("PRAGMA journal_mode = WAL")
        connection.execute("CREATE TABLE t (x)")
        connection.commit()
        notes = sqlite_notes(path)
        connection.close()
        self.assertTrue(any("WAL mode" in note for note in notes))
        (self.tmp / "wal.db-wal").write_bytes(b"x")
        self.assertTrue(any("wal.db-wal" in note for note in sqlite_notes(path)))


class PlistEngineTest(EngineTestCase):
    def test_xml_and_binary_plists_give_the_same_values(self) -> None:
        binary = self.run_engine(GenericPlistEngine(), write_settings_plist(self.tmp / "b.plist"))
        xml = self.run_engine(GenericPlistEngine(),
                              write_settings_plist(self.tmp / "x.plist", binary=False))
        self.assertEqual(binary.status, "ok")
        self.assertEqual([a.data for a in binary.artifacts], [a.data for a in xml.artifacts])
        self.assertEqual(len(binary.timeline), 3)
        self.assertEqual(detect_type(self.tmp / "x.plist"), "plist")

    def test_random_bytes_never_raise(self) -> None:
        rng = random.Random(1650)
        for index in range(200):
            path = self.tmp / f"fuzz{index}.plist"
            path.write_bytes(b"bplist00" + bytes(rng.randrange(256)
                                                 for _ in range(rng.randrange(200))))
            output = self.run_engine(GenericPlistEngine(), path)
            self.assertIn(output.status, ("ok", "partial", "error"))

    def test_xml_entity_declarations_are_rejected(self) -> None:
        path = self.tmp / "entity.plist"
        path.write_text('<?xml version="1.0"?><!DOCTYPE plist [<!ENTITY a "aaaa">]>'
                        '<plist version="1.0"><string>&a;</string></plist>', encoding="utf-8")
        self.assertEqual(self.run_engine(GenericPlistEngine(), path).status, "error")

    def test_depth_node_and_size_limits(self) -> None:
        nested: object = "leaf"
        for _ in range(20):
            nested = {"k": nested}
        deep = self.tmp / "deep.plist"
        deep.write_bytes(plistlib.dumps(nested))
        output = self.run_engine(GenericPlistEngine(), deep, Limits(max_plist_depth=5))
        self.assertEqual((output.status, output.artifacts), ("partial", []))

        wide = self.tmp / "wide.plist"
        wide.write_bytes(plistlib.dumps(list(range(100))))
        # Every node counts, containers included: the list itself plus 9 of its values.
        output = self.run_engine(GenericPlistEngine(), wide, Limits(max_plist_nodes=10))
        self.assertEqual((output.status, len(output.artifacts)), ("partial", 9))

        output = self.run_engine(GenericPlistEngine(), wide, Limits(max_plist_bytes=10))
        self.assertEqual(output.status, "unsupported")

    def test_special_values_are_preserved_safely(self) -> None:
        path = self.tmp / "special.plist"
        path.write_bytes(plistlib.dumps({"nan": float("nan"), "blob": b"\x00\x01",
                                         "old": datetime(1900, 1, 1)}, fmt=plistlib.FMT_BINARY))
        output = self.run_engine(GenericPlistEngine(), path)
        values = {a.data["key_path"]: a.data for a in output.artifacts}
        self.assertEqual(values["/nan"]["type"], "real_non_finite")
        self.assertEqual(values["/blob"], {"key_path": "/blob", "type": "data_base64",
                                           "value": "AAE="})
        self.assertIsNone(output.timeline[0].timestamp_utc)
        self.assertEqual(output.status, "partial")


class EngineBoundaryTest(CaseTestCase):
    def test_engine_crash_is_recorded_and_case_still_verifies(self) -> None:
        class Exploding:
            manifest = EngineManifest("fia.test.exploding", "Exploding", "0", ("plist",),
                                      "Apache-2.0", ())

            def run(self, context):
                raise RuntimeError("boom with /secret/path")

        add_evidence(self.case_dir, self.sources["plist"], today=TODAY)
        with mock.patch("fia.analysis.engines_for", return_value=[Exploding()]):
            summaries = analyze_case(self.case_dir, today=TODAY)
        self.assertEqual(summaries[0]["status"], "error")
        result = next((self.case_dir / "results").rglob("*.json")).read_text(encoding="utf-8")
        self.assertIn("RuntimeError", result)
        self.assertNotIn("/secret/path", result)
        verification = verify_case(self.case_dir)
        self.assertTrue(verification["verified"], verification)


if __name__ == "__main__":
    unittest.main()
