"""Check every commit about to be pushed for private documents, secrets and personal emails.

Usage: python scripts/public_scope_check.py --base origin/main

It reads Git history only and changes nothing. Findings name the commit, the path and the kind of
problem, never the matched value, so a leaked secret is not copied into logs.
Exit codes: 0 no finding, 1 findings, 2 usage or Git error.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from dataclasses import dataclass

# The only documents allowed under docs/governance/. Everything else there is private.
GOVERNANCE_ALLOWED = re.compile(
    r"docs/governance/(CONSTITUTION\.md|PUBLIC_SCOPE\.md|adr/\d{4}-[a-z0-9-]+\.md)")
SECRET_PATTERNS = {
    "private key": re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    "AWS access key": re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    "GitHub token": re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{36,}|github_pat_[A-Za-z0-9_]{22,})"),
    "Anthropic key": re.compile(r"\bsk-ant-[A-Za-z0-9_-]{20,}"),
    "OpenAI-style key": re.compile(r"\bsk-(?:proj-)?[A-Za-z0-9]{32,}"),
    "Slack token": re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}"),
    "Google API key": re.compile(r"\bAIza[0-9A-Za-z_-]{35}"),
    "assigned secret": re.compile(
        r"(?i)\b(?:password|passwd|secret|api[_-]?key|access[_-]?token)\b\s*[:=]\s*"
        r"['\"][^'\"\s]{8,}['\"]"),
}
ALLOWED_EMAIL = re.compile(r"(?i)noreply@[a-z0-9.-]+|[a-z0-9+._-]+@users\.noreply\.github\.com")
LARGE_FILE_BYTES = 1024 * 1024


class GitError(Exception):
    pass


@dataclass(frozen=True)
class Finding:
    commit: str
    path: str
    kind: str

    def __str__(self) -> str:
        return f"{self.commit[:12]} {self.path}: {self.kind}"


def git(*args: str) -> str:
    completed = subprocess.run(["git", "-c", "core.quotepath=off", *args],
                               capture_output=True, check=False)
    if completed.returncode != 0:
        raise GitError(completed.stderr.decode("utf-8", "replace").strip())
    return completed.stdout.decode("utf-8", "replace")


def changed_paths(commit: str, parent: str | None) -> list[tuple[str, str]]:
    """(status, path) for every path the commit adds, changes, renames or copies."""
    args = ["diff", "--name-status", "-z", "-M", parent, commit] if parent else \
        ["diff-tree", "--root", "--no-commit-id", "-r", "--name-status", "-z", commit]
    fields = git(*args).split("\0")
    result, i = [], 0
    while i < len(fields) - 1:
        status = fields[i]
        if status[:1] in ("R", "C"):
            result.append((status[:1], fields[i + 2]))
            i += 3
        else:
            result.append((status[:1], fields[i + 1]))
            i += 2
    return [(status, path) for status, path in result if status != "D"]


def check_commit(commit: str) -> list[Finding]:
    findings: list[Finding] = []
    author_email, committer_email = git(
        "show", "-s", "--format=%ae%x00%ce", commit).rstrip("\n").split("\0")
    for role, email in (("author", author_email), ("committer", committer_email)):
        if not ALLOWED_EMAIL.fullmatch(email):
            findings.append(Finding(commit, "-", f"{role} email is not a noreply address"))
    parents = git("show", "-s", "--format=%P", commit).split()
    parent = parents[0] if parents else None
    for _, path in changed_paths(commit, parent):
        if path.startswith("docs/governance/") and not GOVERNANCE_ALLOWED.fullmatch(path):
            findings.append(Finding(commit, path, "not an allowed public governance document"))
        size = int(git("cat-file", "-s", f"{commit}:{path}").strip())
        if size > LARGE_FILE_BYTES:
            findings.append(Finding(commit, path, f"large file ({size} bytes), review it"))
    numstat = git("show", "--format=", "--numstat", "-z", commit) if parent is None else \
        git("diff", "--numstat", "-z", parent, commit)
    for record in numstat.split("\0"):
        if record.startswith("-\t-\t"):
            findings.append(Finding(commit, record[4:] or "(renamed)", "binary file, review it"))
    patch = git("show", "--format=", "--unified=0", "--no-color", "--no-ext-diff", commit) \
        if parent is None else git("diff", "--unified=0", "--no-color", "--no-ext-diff",
                                   parent, commit)
    current, in_header = "-", False
    for line in patch.splitlines():
        if line.startswith("diff --git "):
            in_header = True
        elif in_header and line.startswith("@@"):
            in_header = False
        elif in_header and line.startswith("+++ "):
            current = line[6:] if line.startswith("+++ b/") else line[4:]
        elif not in_header and line.startswith("+"):
            for kind, pattern in SECRET_PATTERNS.items():
                if pattern.search(line):
                    findings.append(Finding(commit, current, f"possible {kind}"))
    return findings


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--base", required=True,
                        help="the remote branch the push extends, such as origin/main")
    parser.add_argument("--head", default="HEAD")
    args = parser.parse_args(argv)
    try:
        commits = git("rev-list", "--reverse", f"{args.base}..{args.head}").split()
        findings = [finding for commit in commits for finding in check_commit(commit)]
    except GitError as error:
        print(f"git error: {error}", file=sys.stderr)
        return 2
    print(f"Checked {len(commits)} commit(s) in {args.base}..{args.head}.")
    for finding in findings:
        print(finding)
    print("No finding." if not findings else f"{len(findings)} finding(s): do not push.")
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
