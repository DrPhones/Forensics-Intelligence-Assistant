"""Tampering, authorization, invalid input and path-handling tests."""

from __future__ import annotations

import json
import os
import unittest
from datetime import date
from pathlib import Path

from fia_helpers import TODAY, CaseTestCase, make_writable, sha256

from fia import custody
from fia.analysis import analyze_case
from fia.case import init_case, load_case
from fia.evidence import add_evidence, load_registry
from fia.model import Authorization, FIAError
from fia.report import build_report
from fia.storage import CaseLayout, CaseLock
from fia.verify import verify_case


def failed_checks(result: dict) -> list[str]:
    return [c["check"] for c in result["checks"] if c["status"] == "fail"]


class TamperingTest(CaseTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.layout = CaseLayout(self.case_dir.resolve())
        self.entry = add_evidence(self.case_dir, self.sources["sqlite"], today=TODAY)
        self.working = self.layout.resolve(self.entry["working_copy"])

    def test_modified_working_copy_stops_analysis_and_is_logged(self) -> None:
        make_writable(self.working)
        with self.working.open("r+b") as stream:
            stream.seek(-1, os.SEEK_END)
            stream.write(b"\x01")
        with self.assertRaisesRegex(FIAError, "no longer matches"):
            analyze_case(self.case_dir, today=TODAY)
        events = custody.read_events(self.layout.custody_file)
        self.assertEqual(events[-1]["action"], "integrity.failed")
        self.assertIn("evidence." + self.entry["evidence_id"] + ".working_copy",
                      failed_checks(verify_case(self.case_dir)))

    def test_modified_original_after_acquisition_fails_verification(self) -> None:
        with self.sources["sqlite"].open("ab") as stream:
            stream.write(b"appended later")
        self.assertIn("evidence." + self.entry["evidence_id"] + ".original",
                      failed_checks(verify_case(self.case_dir)))
        self.assertTrue(verify_case(self.case_dir, check_originals=False)["verified"])

    def test_missing_original_is_a_warning_not_a_pass(self) -> None:
        self.sources["sqlite"].unlink()
        result = verify_case(self.case_dir)
        statuses = {c["check"]: c["status"] for c in result["checks"]}
        self.assertEqual(statuses["evidence." + self.entry["evidence_id"] + ".original"], "warn")

    def test_edited_custody_event_breaks_the_chain_and_blocks_appends(self) -> None:
        lines = self.layout.custody_file.read_text(encoding="utf-8").splitlines()
        event = json.loads(lines[1])
        event["details"]["sha256"] = "0" * 64
        lines[1] = json.dumps(event, sort_keys=True)
        self.layout.custody_file.write_text("\n".join(lines) + "\n", encoding="utf-8")
        self.assertIn("custody.chain", failed_checks(verify_case(self.case_dir)))
        with self.assertRaisesRegex(FIAError, "Custody log failed verification"):
            analyze_case(self.case_dir, today=TODAY)

    def test_deleted_custody_event_is_detected(self) -> None:
        analyze_case(self.case_dir, today=TODAY)
        lines = self.layout.custody_file.read_text(encoding="utf-8").splitlines()
        del lines[1]
        self.layout.custody_file.write_text("\n".join(lines) + "\n", encoding="utf-8")
        self.assertIn("custody.chain", failed_checks(verify_case(self.case_dir)))

    def test_tampered_result_is_refused_by_report_and_verify(self) -> None:
        analyze_case(self.case_dir, today=TODAY)
        result_file = next(self.layout.results_dir.rglob("*.json"))
        data = json.loads(result_file.read_text(encoding="utf-8"))
        data["artifacts"][0]["data"]["body"] = "invented"
        result_file.write_text(json.dumps(data), encoding="utf-8")
        with self.assertRaisesRegex(FIAError, "does not match its custody record"):
            build_report(self.case_dir)
        self.assertTrue(any(c.startswith("result.") for c in failed_checks(verify_case(self.case_dir))))

    def test_tampered_report_json_fails_verification(self) -> None:
        analyze_case(self.case_dir, today=TODAY)
        paths = build_report(self.case_dir)
        report = json.loads(paths["json"].read_text(encoding="utf-8"))
        report["artifacts"][0]["provenance"]["evidence_sha256"] = "f" * 64
        paths["json"].write_text(json.dumps(report), encoding="utf-8")
        failures = failed_checks(verify_case(self.case_dir))
        self.assertIn("report.json", failures)
        self.assertIn("report.provenance", failures)

    def test_working_copy_is_read_only(self) -> None:
        self.assertFalse(self.working.stat().st_mode & 0o222)


class InputValidationTest(CaseTestCase):
    scope = ("plist",)

    def assert_refused(self, source: Path, message: str) -> None:
        with self.assertRaisesRegex(FIAError, message):
            add_evidence(self.case_dir, source, today=TODAY)
        layout, _ = load_case(self.case_dir)
        self.assertEqual(load_registry(layout), [])

    def test_type_outside_authorization_scope_is_refused(self) -> None:
        self.assert_refused(self.sources["sqlite"], "outside the authorization scope")

    def test_expired_authorization_is_refused(self) -> None:
        with self.assertRaisesRegex(FIAError, "expired"):
            add_evidence(self.case_dir, self.sources["plist"], today=date(2100, 1, 1))
        add_evidence(self.case_dir, self.sources["plist"], today=TODAY)
        with self.assertRaisesRegex(FIAError, "expired"):
            analyze_case(self.case_dir, today=date(2100, 1, 1))

    def test_unsupported_empty_and_missing_files_are_refused(self) -> None:
        text = self.tmp / "notes.txt"
        text.write_text("plain text pretending to be evidence.plist", encoding="utf-8")
        self.assert_refused(text, "Unsupported evidence format")
        empty = self.tmp / "empty.plist"
        empty.write_bytes(b"")
        self.assert_refused(empty, "empty")
        self.assert_refused(self.tmp / "missing.plist", "not found")
        self.assert_refused(self.tmp / "sources", "regular file")

    def test_size_limit_is_enforced(self) -> None:
        with self.assertRaisesRegex(FIAError, "byte limit"):
            add_evidence(self.case_dir, self.sources["plist"], today=TODAY, max_bytes=10)

    def test_symbolic_link_source_is_refused(self) -> None:
        link = self.tmp / "link.plist"
        try:
            link.symlink_to(self.sources["plist"])
        except (OSError, NotImplementedError):
            self.skipTest("symbolic links are not available here")
        self.assert_refused(link, "symbolic link")

    def test_source_inside_case_directory_is_refused(self) -> None:
        inside = self.case_dir / "planted.plist"
        inside.write_bytes(self.sources["plist"].read_bytes())
        self.assert_refused(inside, "outside the case directory")

    def test_duplicate_evidence_is_refused(self) -> None:
        add_evidence(self.case_dir, self.sources["plist"], today=TODAY)
        copy = self.tmp / "same content.plist"
        copy.write_bytes(self.sources["plist"].read_bytes())
        with self.assertRaisesRegex(FIAError, "already registered"):
            add_evidence(self.case_dir, copy, today=TODAY)

    def test_unicode_and_spaces_in_source_name(self) -> None:
        source = self.tmp / "دليل تجريبي ملف.plist"
        source.write_bytes(self.sources["plist"].read_bytes())
        entry = add_evidence(self.case_dir, source, today=TODAY)
        self.assertEqual(entry["original"]["name"], source.name)
        self.assertTrue(entry["working_copy"].endswith("working_copy.plist"))

    def test_concurrent_operation_is_refused_by_the_lock(self) -> None:
        layout, _ = load_case(self.case_dir)
        with CaseLock(layout):
            with self.assertRaisesRegex(FIAError, "locked"):
                add_evidence(self.case_dir, self.sources["plist"], today=TODAY)
        add_evidence(self.case_dir, self.sources["plist"], today=TODAY)

    def test_analysis_without_evidence_is_refused(self) -> None:
        with self.assertRaisesRegex(FIAError, "No evidence"):
            analyze_case(self.case_dir, today=TODAY)
        with self.assertRaisesRegex(FIAError, "No analysis results"):
            build_report(self.case_dir)


class CaseSetupTest(unittest.TestCase):
    def test_invalid_case_parameters_are_refused(self) -> None:
        import tempfile
        with tempfile.TemporaryDirectory() as name:
            auth = Authorization.create("REF", ["plist"], "2099-12-31")
            for case_id in ("", "../escape", "a" * 65, "bad id"):
                with self.assertRaises(FIAError):
                    init_case(Path(name) / "c", case_id, "T", "E", auth)
            with self.assertRaises(FIAError):
                init_case(Path(name) / "c", "OK-1", "T", "line\nbreak", auth)
            self.assertFalse((Path(name) / "c").exists())

    def test_invalid_authorization_is_refused(self) -> None:
        with self.assertRaises(FIAError):
            Authorization.create("REF", ["sqlite", "exe"], "2099-12-31")
        with self.assertRaises(FIAError):
            Authorization.create("REF", [], "2099-12-31")
        with self.assertRaises(FIAError):
            Authorization.create("REF", ["plist"], "31/12/2099")

    def test_stored_paths_cannot_escape_the_case(self) -> None:
        layout = CaseLayout(Path("/tmp/case-root"))
        for bad in ("../outside", "evidence/../../outside", "/etc/passwd"):
            with self.assertRaises(FIAError):
                layout.resolve(bad)


if __name__ == "__main__":
    unittest.main()
