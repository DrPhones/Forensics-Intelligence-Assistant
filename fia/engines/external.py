"""Running a pinned external tool for an adapter engine (ADR-0006, ADR-0008).

An adapter never imports third-party code. It runs the tool as a child process with an explicit
argument list (never a shell), in a private workspace, with a scrubbed environment whose home,
configuration and temporary folders are inside that workspace, in its own process group, and
stops the whole group when the run's deadline passes. Which tools exist on this machine, and
where, is the examiner's explicit configuration (``--tools FILE``); nothing is found on PATH.
"""

from __future__ import annotations

import json
import os
import re
import signal
import subprocess
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from ..model import FIAError

TOOLS_SCHEMA = "fia.tools/1"
TOOL_NAME = re.compile(r"[a-z][a-z0-9_]{0,31}")
TOOLS_FILE_LIMIT = 64 * 1024
COMMIT = re.compile(r"[0-9a-f]{40}")
TAIL_BYTES = 64 * 1024  # of stdout and stderr, read only to classify a failure
POLL_SECONDS = 0.05
SIZE_CHECK_POLLS = 20  # the workspace size is measured about once a second while the tool runs
EXCESSIVE_OUTPUT = "tool.excessive_output"


@dataclass(frozen=True)
class ToolInstall:
    """One configured tool: the Python interpreter of its own environment and its entry script.
    The tool's checkout is the script's folder."""

    name: str
    python: Path
    script: Path

    @property
    def root(self) -> Path:
        return self.script.parent


def load_tools(path: Path) -> dict[str, ToolInstall]:
    """Read a tools file: {"schema": "fia.tools/1", "tools": {"<name>": {"python": <absolute
    path>, "script": <absolute path>}}}. Paths only; a tools file never holds a secret."""
    try:
        if path.stat().st_size > TOOLS_FILE_LIMIT:
            raise FIAError(f"Tools file is larger than {TOOLS_FILE_LIMIT} bytes")
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError) as error:
        raise FIAError(f"Cannot read the tools file ({type(error).__name__})") from error
    if not isinstance(data, dict) or data.keys() != {"schema", "tools"} \
            or data["schema"] != TOOLS_SCHEMA or not isinstance(data["tools"], dict):
        raise FIAError(f"The tools file must be {{\"schema\": \"{TOOLS_SCHEMA}\", \"tools\": {{...}}}}")
    tools = {}
    for name, entry in data["tools"].items():
        if not isinstance(name, str) or not TOOL_NAME.fullmatch(name):
            raise FIAError(f"Invalid tool name in the tools file: {name!r}")
        if not isinstance(entry, dict) or entry.keys() != {"python", "script"} \
                or not all(isinstance(value, str) for value in entry.values()):
            raise FIAError(f"Tool {name!r} needs exactly 'python' and 'script' paths")
        paths = {key: Path(value) for key, value in entry.items()}
        if not all(item.is_absolute() for item in paths.values()):
            raise FIAError(f"Tool {name!r}: paths must be absolute")
        tools[name] = ToolInstall(name, paths["python"], paths["script"])
    return tools


def git_head(root: Path) -> str | None:
    """The commit a checkout is at, read from its .git folder without running git, or None
    when it cannot be read. A detached checkout of a tag holds the commit in HEAD."""
    git = root / ".git"
    try:
        head = (git / "HEAD").read_text(encoding="ascii").strip()
        if head.startswith("ref: "):
            ref = head[5:]
            if not re.fullmatch(r"refs/[A-Za-z0-9._/-]+", ref) or ".." in ref:
                return None
            ref_file = git / ref
            if ref_file.is_file():
                head = ref_file.read_text(encoding="ascii").strip()
            else:
                packed = (git / "packed-refs").read_text(encoding="ascii").splitlines()
                head = next((line.split()[0] for line in packed
                             if line.endswith(" " + ref)), "")
    except (OSError, UnicodeDecodeError):
        return None
    return head if COMMIT.fullmatch(head) else None


def scrubbed_env(workspace: Path, python: Path) -> dict[str, str]:
    """The only environment a tool sees: home, configuration, cache and temporary folders inside
    the workspace; PATH limited to the tool's own environment and the system folders; proxies
    pointed at a closed local port. This is not a network sandbox (ADR-0008)."""
    home, temp = workspace / "home", workspace / "tmp"
    env = {"HOME": str(home), "USERPROFILE": str(home), "XDG_CONFIG_HOME": str(home / ".config"),
           "XDG_CACHE_HOME": str(home / ".cache"), "XDG_DATA_HOME": str(home / ".local"),
           "APPDATA": str(home / "AppData"), "LOCALAPPDATA": str(home / "AppData"),
           "TMPDIR": str(temp), "TEMP": str(temp), "TMP": str(temp),
           "LANG": "C.UTF-8", "LC_ALL": "C.UTF-8", "PYTHONDONTWRITEBYTECODE": "1",
           "PYTHONNOUSERSITE": "1", "PYTHONIOENCODING": "utf-8",
           "HTTP_PROXY": "http://127.0.0.1:9", "HTTPS_PROXY": "http://127.0.0.1:9",
           "http_proxy": "http://127.0.0.1:9", "https_proxy": "http://127.0.0.1:9",
           "NO_PROXY": "", "no_proxy": ""}
    if sys.platform == "win32":
        root = os.environ.get("SYSTEMROOT", r"C:\Windows")
        env.update(SYSTEMROOT=root, PATH=os.pathsep.join([str(python.parent), root + r"\System32"]))
    else:
        env["PATH"] = os.pathsep.join([str(python.parent), "/usr/bin", "/bin"])
    return env


@dataclass(frozen=True)
class ToolRun:
    returncode: int | None  # None when it was stopped
    # Why it was stopped, if it was: "limit.time", "engine.cancelled" or EXCESSIVE_OUTPUT.
    stopped: str | None
    seconds: float
    stdout_tail: str
    stderr_tail: str


def _tail(path: Path) -> str:
    with path.open("rb") as stream:
        stream.seek(max(0, path.stat().st_size - TAIL_BYTES))
        return stream.read().decode("utf-8", "replace")


def _stop_group(process: subprocess.Popen) -> None:
    """Kill the tool and every process it started in its group (POSIX). On Windows only the
    tool process itself is killed (KI-027)."""
    try:
        if sys.platform == "win32":
            process.kill()
        else:
            os.killpg(process.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass


def run_tool(argv: list[str], workspace: Path, env: dict[str, str],
             stop: Callable[[], str | None], max_bytes: int) -> ToolRun:
    """Run argv (no shell) in the workspace until it exits, ``stop()`` returns a reason (the
    run's deadline passed or it was cancelled; checked every POLL_SECONDS), or the workspace
    grows past max_bytes (checked about once a second). Output goes to files in the workspace,
    so a tool that writes a lot cannot fill memory or block, and is stopped before it can fill
    the disk; between two checks it can still write what the disk accepts in a second."""
    stdout_path, stderr_path = workspace / "stdout.txt", workspace / "stderr.txt"
    options: dict = {"start_new_session": True} if sys.platform != "win32" else \
        {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP}
    started = time.monotonic()
    with stdout_path.open("wb") as out, stderr_path.open("wb") as err:
        process = subprocess.Popen(argv, cwd=workspace, env=env, stdin=subprocess.DEVNULL,
                                   stdout=out, stderr=err, shell=False, **options)
        stopped, polls = None, 0
        try:
            while True:
                try:
                    process.wait(timeout=POLL_SECONDS)
                    break
                except subprocess.TimeoutExpired:
                    polls += 1
                    stopped = stop()
                    if stopped is None and polls % SIZE_CHECK_POLLS == 0 \
                            and tree_size(workspace, max_bytes) > max_bytes:
                        stopped = EXCESSIVE_OUTPUT
                    if stopped is not None:
                        _stop_group(process)
                        process.wait()
                        break
        except BaseException:
            _stop_group(process)
            process.wait()
            raise
    return ToolRun(None if stopped else process.returncode, stopped,
                   round(time.monotonic() - started, 3), _tail(stdout_path), _tail(stderr_path))


def tree_size(root: Path, limit: int) -> int:
    """Total bytes of the regular files under root, without following links; stops counting
    once the total passes limit."""
    total = 0
    for folder, _, names in os.walk(root, followlinks=False):
        for name in names:
            try:
                total += os.lstat(os.path.join(folder, name)).st_size
            except OSError:
                continue
            if total > limit:
                return total
    return total
