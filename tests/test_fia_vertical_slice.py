"""End-to-end vertical slice on synthetic evidence, from case creation to verification."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from fia_helpers import REPO, TODAY, CaseTestCase, run_cli, sha256

from fia import custody
from fia.analysis import analyze_case
from fia.evidence import add_evidence
from fia.report import build_report
from fia.storage import CaseLayout
from fia.verify import verify_case


class VerticalSliceTest(CaseTestCase):
    def test_full_workflow_preserves_originals_and_verifies(self) -> None:
        originals = {kind: (path.read_bytes(), path.stat().st_mtime_ns)
                     for kind, path in self.sources.items()}
        entries = [add_evidence(self.case_dir, self.sources[kind], today=TODAY)
                   for kind in ("sqlite", "plist")]
        for entry, kind in zip(entries, ("sqlite", "plist")):
            self.assertEqual(entry["type"], kind)
            self.assertEqual(entry["original"]["sha256"], sha256(self.sources[kind]))

        summaries = analyze_case(self.case_dir, today=TODAY)
        statuses = {s["engine_id"]: s["status"] for s in summaries}
        self.assertEqual(statuses, {"fia.sqlite.synthetic_messages": "partial",
                                    "fia.plist.generic": "ok"})

        paths = build_report(self.case_dir)
        report = json.loads(paths["json"].read_text(encoding="utf-8"))
        self.assertEqual(len(report["evidence"]), 2)
        self.assertEqual(len([a for a in report["artifacts"] if a["kind"] == "message"]), 4)
        self.assertTrue(all(a["classification"] == "extracted" for a in report["artifacts"]))

        known = {e["evidence_id"]: e["sha256"] for e in report["evidence"]}
        for artifact in report["artifacts"] + report["timeline"]:
            provenance = artifact["provenance"]
            self.assertEqual(known[provenance["evidence_id"]], provenance["evidence_sha256"])
            self.assertTrue(provenance["locator"])

        stamps = [t["timestamp_utc"] for t in report["timeline"]]
        dated = [s for s in stamps if s is not None]
        self.assertEqual(dated, sorted(dated))
        self.assertIsNone(stamps[-1], "undated events are listed last")
        self.assertIn("2023-11-14T22:13:20Z", stamps)

        html = paths["html"].read_text(encoding="utf-8")
        self.assertNotIn("<script", html)
        self.assertIn("&lt;script&gt;", html)
        self.assertIn("Content-Security-Policy", html)

        result = verify_case(self.case_dir)
        self.assertTrue(result["verified"], result)
        self.assertFalse([c for c in result["checks"] if c["status"] == "warn"], result)

        layout = CaseLayout(self.case_dir.resolve())
        events = custody.read_events(layout.custody_file)
        self.assertEqual([e["action"] for e in events],
                         ["case.created", "evidence.acquired", "evidence.acquired",
                          "analysis.completed", "analysis.completed", "report.generated"])
        self.assertEqual(custody.verify_chain(events), [])
        self.assertEqual(report["custody"]["head_hash"], events[-2]["event_hash"])

        for kind, (data, mtime) in originals.items():
            self.assertEqual(self.sources[kind].read_bytes(), data)
            self.assertEqual(self.sources[kind].stat().st_mtime_ns, mtime)

    def test_manifests_verify_with_the_original_integrity_tool(self) -> None:
        entry = add_evidence(self.case_dir, self.sources["sqlite"], today=TODAY)
        layout = CaseLayout(self.case_dir.resolve())
        completed = subprocess.run(
            [sys.executable, "-B", str(REPO / "evidence_integrity.py"), "verify",
             str(layout.resolve(entry["working_copy"])), str(layout.resolve(entry["manifest"]))],
            capture_output=True, text=True, check=False)
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(completed.stdout.strip(), "Match")

    def test_reanalysis_replaces_results_and_still_verifies(self) -> None:
        add_evidence(self.case_dir, self.sources["plist"], today=TODAY)
        analyze_case(self.case_dir, today=TODAY)
        analyze_case(self.case_dir, today=TODAY)
        build_report(self.case_dir)
        self.assertTrue(verify_case(self.case_dir)["verified"])


class CommandLineTest(unittest.TestCase):
    def test_cli_workflow_and_exit_codes(self) -> None:
        with tempfile.TemporaryDirectory() as name:
            tmp = Path(name)
            case = str(tmp / "case")
            self.assertEqual(run_cli("synthetic", "--output-dir", str(tmp / "src")).returncode, 0)
            init = run_cli("init", "--case-dir", case, "--case-id", "CLI-1", "--title", "CLI",
                           "--examiner", "Examiner C", "--auth-ref", "LAB-1",
                           "--auth-scope", "sqlite,plist", "--auth-valid-until", "2099-12-31")
            self.assertEqual(init.returncode, 0, init.stderr)
            for source in ("synthetic_messages.db", "synthetic_settings.plist"):
                added = run_cli("add", "--case-dir", case, "--source", str(tmp / "src" / source))
                self.assertEqual(added.returncode, 0, added.stderr)
            self.assertEqual(run_cli("analyze", "--case-dir", case).returncode, 0)
            self.assertEqual(run_cli("report", "--case-dir", case).returncode, 0)
            verified = run_cli("verify", "--case-dir", case)
            self.assertEqual(verified.returncode, 0, verified.stdout)
            self.assertTrue(json.loads(verified.stdout)["verified"])

            again = run_cli("init", "--case-dir", case, "--case-id", "CLI-1", "--title", "CLI",
                            "--examiner", "E", "--auth-ref", "A", "--auth-scope", "plist",
                            "--auth-valid-until", "2099-12-31")
            self.assertEqual(again.returncode, 2)
            self.assertIn("must be new or empty", again.stderr)
            self.assertNotIn("Traceback", again.stderr)

            report_html = tmp / "case" / "reports" / "report.html"
            report_html.write_text("tampered", encoding="utf-8")
            failed = run_cli("verify", "--case-dir", case)
            self.assertEqual(failed.returncode, 1)
            self.assertFalse(json.loads(failed.stdout)["verified"])


if __name__ == "__main__":
    unittest.main()
