import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "evidence_integrity.py"
ABC_SHA256 = "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"


class EvidenceIntegrityTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.evidence = Path(directory.name) / "evidence copy.bin"
        self.evidence.write_bytes(b"abc")
        self.manifest = Path(directory.name) / "manifest.json"

    def cli(self, command, manifest=None):
        return subprocess.run(
            [sys.executable, str(SCRIPT), command, str(self.evidence),
             str(self.manifest if manifest is None else manifest)],
            capture_output=True,
            text=True,
            check=False,
        )

    def test_known_digest_and_match(self):
        self.assertEqual(self.cli("record").returncode, 0)
        self.assertEqual(
            json.loads(self.manifest.read_text(encoding="utf-8")),
            {"version": 1, "sha256": ABC_SHA256, "size_bytes": 3},
        )
        result = self.cli("verify")
        self.assertEqual((result.returncode, result.stdout.strip()), (0, "Match"))

    def test_same_size_edit_is_detected(self):
        self.assertEqual(self.cli("record").returncode, 0)
        self.evidence.write_bytes(b"abd")
        self.assertEqual(self.cli("verify").returncode, 1)

    def test_existing_manifest_and_evidence_are_never_overwritten(self):
        self.manifest.write_bytes(b"existing")
        self.assertEqual(self.cli("record").returncode, 2)
        self.assertEqual(self.cli("record", self.evidence).returncode, 2)
        self.assertEqual(self.manifest.read_bytes(), b"existing")
        self.assertEqual(self.evidence.read_bytes(), b"abc")

    def test_invalid_manifest_fails_verification(self):
        for invalid in (
            b"{",
            b"[]",
            b" " * 4097,
            json.dumps({"version": True, "sha256": ABC_SHA256, "size_bytes": 3}).encode(),
            json.dumps({"version": 1, "sha256": ABC_SHA256, "size_bytes": -1}).encode(),
        ):
            with self.subTest(invalid=invalid[:100]):
                self.manifest.write_bytes(invalid)
                self.assertEqual(self.cli("verify").returncode, 2)

    def test_missing_evidence_leaves_no_manifest(self):
        self.evidence.unlink()
        self.assertEqual(self.cli("record").returncode, 2)
        self.assertFalse(self.manifest.exists())

    def test_evidence_spanning_multiple_chunks(self):
        data = b"a" * (1024 * 1024) + b"last"
        self.evidence.write_bytes(data)
        self.assertEqual(self.cli("record").returncode, 0)
        self.assertEqual(
            json.loads(self.manifest.read_text(encoding="utf-8")),
            {"version": 1, "sha256": hashlib.sha256(data).hexdigest(), "size_bytes": len(data)},
        )
