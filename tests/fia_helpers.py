"""Shared helpers for the FIA tests. All evidence is synthetic."""

from __future__ import annotations

import hashlib
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from fia.case import init_case  # noqa: E402
from fia.model import Authorization  # noqa: E402
from fia.synthetic import write_samples  # noqa: E402

TODAY = date(2030, 1, 1)


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def make_writable(path: Path) -> None:
    os.chmod(path, stat.S_IREAD | stat.S_IWRITE)


def run_cli(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "-B", "-m", "fia", *args], cwd=REPO,
                          capture_output=True, text=True, check=False)


class CaseTestCase(unittest.TestCase):
    """Creates a temporary case and a set of synthetic source files for each test."""

    scope = ("sqlite", "plist")

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        self.sources = write_samples(self.tmp / "sources")
        self.case_dir = self.tmp / "case"
        self.case = init_case(self.case_dir, "TEST-001", "Synthetic test case", "Examiner T",
                              Authorization.create("LAB-AUTH-TEST", list(self.scope),
                                                   "2099-12-31"))
