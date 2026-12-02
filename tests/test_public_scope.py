"""The public repository holds no private documents, and its internal references resolve."""

from __future__ import annotations

import importlib.util
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / "scripts" / "public_scope_check.py"
_spec = importlib.util.spec_from_file_location("public_scope_check", SCRIPT)
check = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = check  # dataclasses look the module up while it loads
_spec.loader.exec_module(check)

MARKDOWN_LINK = re.compile(r"\]\(([^)\s]+)\)")
# A backticked repository path, such as `docs/memory/ROADMAP.md` or `fia/engines/`.
CODE_PATH = re.compile(r"`((?:docs|fia|tests|scripts|\.claude|\.github)/[A-Za-z0-9_./-]+)`")


def markdown_files() -> list[Path]:
    return sorted(path for path in REPO.rglob("*.md") if ".git" not in path.relative_to(REPO).parts)


class PublicTreeTest(unittest.TestCase):
    def test_governance_holds_only_public_documents(self) -> None:
        for path in (REPO / "docs" / "governance").rglob("*"):
            if path.is_file():
                relative = path.relative_to(REPO).as_posix()
                with self.subTest(relative):
                    self.assertRegex(relative, check.GOVERNANCE_ALLOWED)

    def test_internal_links_and_paths_resolve(self) -> None:
        for document in markdown_files():
            text = document.read_text(encoding="utf-8")
            for target in MARKDOWN_LINK.findall(text):
                if target.startswith(("http://", "https://", "mailto:", "#")):
                    continue
                with self.subTest(document=document.name, link=target):
                    self.assertTrue((document.parent / target.split("#")[0]).exists())
            for target in CODE_PATH.findall(text):
                with self.subTest(document=document.name, path=target):
                    self.assertTrue((REPO / target).exists())


@unittest.skipIf(shutil.which("git") is None, "git is not installed")
class PublicScopeCheckTest(unittest.TestCase):
    def setUp(self) -> None:
        self.repo = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.repo, ignore_errors=True)
        self.git("init", "-q")
        self.commit("README.md", "public\n")
        self.base = self.git("rev-parse", "HEAD").strip()

    def git(self, *args: str, email: str = "noreply@anthropic.com") -> str:
        env = dict(os.environ, GIT_AUTHOR_NAME="Test", GIT_AUTHOR_EMAIL=email,
                   GIT_COMMITTER_NAME="Test", GIT_COMMITTER_EMAIL=email)
        return subprocess.run(["git", "-c", "commit.gpgsign=false", *args], cwd=self.repo,
                              env=env, capture_output=True, text=True, check=True).stdout

    def commit(self, name: str, content: str, email: str = "noreply@anthropic.com") -> None:
        path = self.repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        self.git("add", name)
        self.git("commit", "-q", "-m", f"add {name}", email=email)

    def run_check(self) -> subprocess.CompletedProcess[str]:
        return subprocess.run([sys.executable, "-B", str(SCRIPT), "--base", self.base],
                              cwd=self.repo, capture_output=True, text=True, timeout=120,
                              check=False)

    def test_clean_commits_pass(self) -> None:
        self.commit("docs/governance/adr/0009-example.md", "# ADR\n")
        self.commit("fia/module.py", "VALUE = 1\n")
        completed = self.run_check()
        self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
        self.assertIn("Checked 2 commit(s)", completed.stdout)

    def test_private_document_secret_and_personal_email_are_found(self) -> None:
        token = "gh" + "p_" + "A1b2C3d4" * 5  # built at runtime: not a real token
        self.commit("docs/governance/STRATEGY.md", "private plan\n")
        self.commit("config.py", f'API_TOKEN = "{token}"\n')
        self.commit("notes.txt", "public note\n", email="someone@example.com")
        self.commit("docs/governance/STRATEGY.md", "now removed\n")
        self.git("rm", "-q", "docs/governance/STRATEGY.md")
        self.git("commit", "-q", "-m", "remove it")
        completed = self.run_check()
        self.assertEqual(completed.returncode, 1, completed.stdout + completed.stderr)
        self.assertIn("docs/governance/STRATEGY.md: not an allowed public governance document",
                      completed.stdout)
        self.assertIn("config.py: possible GitHub token", completed.stdout)
        self.assertIn("author email is not a noreply address", completed.stdout)
        self.assertNotIn(token, completed.stdout)

    def test_added_line_that_looks_like_a_diff_header_is_still_scanned(self) -> None:
        key = "AKIA" + "ABCDEFGHIJKLMNOP"  # built at runtime: not a real key
        self.commit("data.txt", f"++ {key}\n")
        completed = self.run_check()
        self.assertEqual(completed.returncode, 1, completed.stdout)
        self.assertIn("data.txt: possible AWS access key", completed.stdout)

    def test_unknown_base_is_a_git_error(self) -> None:
        completed = subprocess.run([sys.executable, "-B", str(SCRIPT), "--base", "no-such-ref"],
                                   cwd=self.repo, capture_output=True, text=True, timeout=120,
                                   check=False)
        self.assertEqual(completed.returncode, 2, completed.stdout)


if __name__ == "__main__":
    unittest.main()
