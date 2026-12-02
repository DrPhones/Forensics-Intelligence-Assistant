"""The environment audit must stay read-only and must not leak environment values."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "environment_audit.py"


class EnvironmentAuditTest(unittest.TestCase):
    def test_outputs_json_without_environment_values_or_home_path(self) -> None:
        canary = "fia-canary-7f3e9b2c-not-a-real-secret"
        env = dict(os.environ, FIA_TEST_SECRET=canary)
        completed = subprocess.run([sys.executable, "-B", str(SCRIPT)], capture_output=True,
                                   text=True, env=env, timeout=300, check=False)
        self.assertEqual(completed.returncode, 0, completed.stderr)
        report = json.loads(completed.stdout)
        self.assertEqual(report["schema"], "fia.environment-audit/1")
        self.assertIn("git", report["tools"])
        self.assertNotIn(canary, completed.stdout)
        home = str(Path.home())
        if len(home) > 3:  # as text and as JSON writes it (a Windows path's \ is escaped)
            for form in (home, json.dumps(home)[1:-1]):
                self.assertNotIn(form, completed.stdout)

    @unittest.skipIf(os.name == "nt", "fake tools are POSIX shell scripts")
    def test_tool_output_is_redacted_and_failing_tools_keep_no_text(self) -> None:
        canary = "fia-canary-tool-error-5d1c"
        home = str(Path.home())
        # Upper case: paths and user names are case-insensitive on Windows.
        scripts = {"git": f'#!/bin/sh\necho "git version 9.9.9 {home.upper()}/tools"\n',
                   "docker": f'#!/bin/sh\necho "{canary} {home}" >&2\nexit 3\n'}
        with tempfile.TemporaryDirectory() as name:
            for tool, body in scripts.items():
                script = Path(name) / tool
                script.write_text(body, encoding="utf-8")
                script.chmod(0o755)
            env = dict(os.environ, PATH=name + os.pathsep + os.environ.get("PATH", ""))
            completed = subprocess.run([sys.executable, "-B", str(SCRIPT)], capture_output=True,
                                       text=True, env=env, timeout=300, check=False)
        self.assertEqual(completed.returncode, 0, completed.stderr)
        tools = json.loads(completed.stdout)["tools"]
        self.assertEqual(tools["git"]["version"], "git version 9.9.9 <home>/tools")
        self.assertEqual(tools["docker"], {"present": True, "exit_code": 3})
        self.assertNotIn(canary, completed.stdout)
        if len(home) > 3:  # as text and as JSON writes it (a Windows path's \ is escaped)
            for form in (home, json.dumps(home)[1:-1]):
                self.assertNotIn(form, completed.stdout)

    @unittest.skipIf(os.name == "nt", "fake tools are POSIX shell scripts")
    def test_tools_in_the_current_directory_are_not_run(self) -> None:
        with tempfile.TemporaryDirectory() as name:
            planted = Path(name) / "git"
            planted.write_text('#!/bin/sh\necho "planted git ran"\n', encoding="utf-8")
            planted.chmod(0o755)
            env = dict(os.environ, PATH=os.pathsep.join([".", "relative/bin"]))
            completed = subprocess.run([sys.executable, "-B", str(SCRIPT)], capture_output=True,
                                       text=True, env=env, cwd=name, timeout=300, check=False)
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(json.loads(completed.stdout)["tools"]["git"], {"present": False})
        self.assertNotIn("planted", completed.stdout)


if __name__ == "__main__":
    unittest.main()
