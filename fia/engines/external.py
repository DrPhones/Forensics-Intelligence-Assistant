"""Running a pinned external tool for an adapter engine (ADR-0006, ADR-0008).

An adapter never imports third-party code. It runs the tool as a child process with an explicit
argument list (never a shell), in a private workspace, with a scrubbed environment whose home,
configuration and temporary folders are inside that workspace, in its own process group, and
stops the whole group when the run's deadline passes. Which tools exist on this machine, and
where, is the examiner's explicit configuration (``--tools FILE``); nothing is found on PATH.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import shutil
import signal
import stat
import subprocess
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO

from ..model import FIAError
from ..storage import is_link_status as _is_link

TOOLS_SCHEMA = "fia.tools/1"
TOOL_NAME = re.compile(r"[a-z][a-z0-9_]{0,31}")
TOOLS_FILE_LIMIT = 64 * 1024
COMMIT = re.compile(r"[0-9a-f]{40}")
TAIL_BYTES = 64 * 1024  # of stdout and stderr, read only to classify a failure
POLL_SECONDS = 0.05
SIZE_CHECK_POLLS = 20  # the workspace size is measured about once a second while the tool runs
EXCESSIVE_OUTPUT = "tool.excessive_output"
# Windows: a process the tool started can still hold a workspace file for a moment after the
# tool is stopped (the venv launcher ends its interpreter asynchronously), so removal retries.
REMOVE_ATTEMPTS = 10
REMOVE_RETRY_SECONDS = 0.2
BATCH_SUFFIXES = (".bat", ".cmd")  # run through cmd.exe without escaping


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
        data = json.loads(path.read_text(encoding="utf-8-sig"))  # Notepad may add a BOM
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
        if paths["python"].suffix.lower() in BATCH_SUFFIXES:
            raise FIAError(f"Tool {name!r}: the interpreter must be a program, not a batch file")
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
    pointed at a closed local port. This is not a network sandbox (ADR-0008). The PYTHON*
    variables are ignored by the tool itself (-E) and kept for any Python it starts."""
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
        env.update(SYSTEMROOT=root, WINDIR=root, COMSPEC=root + r"\System32\cmd.exe",
                   PATHEXT=".COM;.EXE;.BAT;.CMD",
                   PROCESSOR_ARCHITECTURE=os.environ.get("PROCESSOR_ARCHITECTURE", "AMD64"),
                   # A fixed name, not the examiner's: getpass.getuser() needs one on Windows.
                   USERNAME="fia-tool",
                   PATH=os.pathsep.join([str(python.parent), root + r"\System32"]))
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


def _tail(stream: BinaryIO) -> str:
    """The end of an output file, read through FIA's own handle, never reopened by name: a tool
    that replaces the file with a pipe, a link or a device cannot make FIA block or read without
    end."""
    size = stream.seek(0, os.SEEK_END)
    stream.seek(max(0, size - TAIL_BYTES))
    return stream.read(TAIL_BYTES).decode("utf-8", "replace")


def _has_exited(process: subprocess.Popen) -> bool:
    """Whether the tool has exited. On POSIX the exited tool is left unreaped (WNOWAIT), so its
    process-group ID cannot be given to another process before the group is stopped. Without
    os.waitid (macOS before Python 3.13) poll() reaps it; the group ID then stays reserved only
    while another process of the group is alive, which is when it matters."""
    if sys.platform != "win32" and hasattr(os, "waitid"):
        try:
            info = os.waitid(os.P_PID, process.pid, os.WEXITED | os.WNOHANG | os.WNOWAIT)
        except ChildProcessError:
            return True
        return info is not None and info.si_pid != 0
    return process.poll() is not None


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
    the disk; between two checks it can still write what the disk accepts in a second. The
    tool's process group is stopped however the run ends, so on POSIX nothing the tool started
    keeps running after it, except a process that left the group (KI-028)."""
    stdout_path, stderr_path = workspace / "stdout.txt", workspace / "stderr.txt"
    options: dict = {"start_new_session": True} if sys.platform != "win32" else \
        {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP}
    started = time.monotonic()
    with stdout_path.open("w+b") as out, stderr_path.open("w+b") as err:
        process = subprocess.Popen(argv, cwd=workspace, env=env, stdin=subprocess.DEVNULL,
                                   stdout=out, stderr=err, shell=False, **options)
        stopped, polls = None, 0
        try:
            while not _has_exited(process):
                polls += 1
                stopped = stop()
                if stopped is None and polls % SIZE_CHECK_POLLS == 0 \
                        and tree_size(workspace, max_bytes) > max_bytes:
                    stopped = EXCESSIVE_OUTPUT
                if stopped is not None:
                    break
                time.sleep(POLL_SECONDS)
        finally:
            _stop_group(process)
            process.wait()
        return ToolRun(None if stopped else process.returncode, stopped,
                       round(time.monotonic() - started, 3), _tail(out), _tail(err))


# Reading what a tool wrote. The tool controls every name in its workspace, so FIA checks what
# a name is before it uses it: a link is never followed, and a pipe or device is never opened
# for reading. On Windows, where os.open cannot refuse a link, the regular-file check still
# applies to whatever the name points to.
_READ_FLAGS = (os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
               | getattr(os, "O_BINARY", 0))


def _lstat_unless_link(path: Path | str) -> os.stat_result | None:
    """path's own status, or None when it is missing or a link."""
    try:
        info = os.lstat(path)
    except OSError:
        return None
    return None if _is_link(info) else info


def _real_entries(root: Path):
    """(path, own status) of every entry under root. Only real folders are entered: a link is
    listed but never followed (os.walk enters junctions on Windows). An entry is yielded before
    its folder is listed, so the caller can open the folder up first."""
    stack = [str(root)]
    while stack:
        folder = stack.pop()
        try:
            names = os.listdir(folder)
        except OSError:
            continue
        for name in names:
            path = os.path.join(folder, name)
            try:
                info = os.lstat(path)
            except OSError:
                continue
            yield path, info
            if stat.S_ISDIR(info.st_mode) and not _is_link(info):
                stack.append(path)


def is_real_dir(path: Path) -> bool:
    """True when path is a folder itself, not a link to one."""
    info = _lstat_unless_link(path)
    return info is not None and stat.S_ISDIR(info.st_mode)


def is_regular_file(path: Path) -> bool:
    """True when path is a regular file itself, not a link, pipe or device."""
    info = _lstat_unless_link(path)
    return info is not None and stat.S_ISREG(info.st_mode)


def open_tool_file(path: Path) -> BinaryIO:
    """Open a file the tool wrote for reading, only if it is a regular file (OSError if not)."""
    descriptor = os.open(path, _READ_FLAGS)
    try:
        if not stat.S_ISREG(os.fstat(descriptor).st_mode):
            raise OSError("not a regular file")
        return os.fdopen(descriptor, "rb")
    except BaseException:
        os.close(descriptor)
        raise


def read_tool_file(path: Path, limit: int) -> bytes:
    """All of a regular file the tool wrote; ValueError when it is larger than limit bytes."""
    with open_tool_file(path) as stream:
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise ValueError("larger than the limit")
    return data


def _add_owner_access(path: Path) -> None:
    """Give the owner read, write and search access to path, unless it is a link: os.chmod would
    change the link's target, which can be outside the workspace. Only a process racing FIA
    could swap the entry between the lstat and the chmod; on POSIX none of the tool's processes
    is alive by then, and any such process already runs as the examiner."""
    info = _lstat_unless_link(path)
    if info is not None:
        os.chmod(path, stat.S_IMODE(info.st_mode) | stat.S_IRWXU)


def remove_tree(root: Path) -> None:
    """Remove a private workspace and everything the tool left in it, including folders and
    files it made read-only (iLEAPP copies folder modes from its own checkout, so a read-only
    checkout leaves read-only output folders). Links inside are removed, never followed, and
    their targets are never changed. Raises OSError when the workspace cannot be removed."""
    if not os.path.lexists(root):
        return
    if not is_real_dir(root):
        raise OSError("the workspace is no longer a folder")
    for attempt in range(REMOVE_ATTEMPTS):
        try:
            _remove_once(root)
            return
        except PermissionError:
            if sys.platform != "win32" or attempt == REMOVE_ATTEMPTS - 1:
                raise
            time.sleep(REMOVE_RETRY_SECONDS)


def _remove_once(root: Path) -> None:
    _add_owner_access(root)
    for path, info in _real_entries(root):
        if stat.S_ISDIR(info.st_mode) and not _is_link(info):
            with contextlib.suppress(OSError):  # opened up before it is listed
                os.chmod(path, stat.S_IMODE(info.st_mode) | stat.S_IRWXU)

    def retry(function, name, error) -> None:  # Windows: a file the tool marked read-only
        if function not in (os.unlink, os.rmdir, os.remove):
            raise error if isinstance(error, BaseException) else error[1]
        _add_owner_access(Path(name))
        function(name)
    if sys.version_info >= (3, 12):
        shutil.rmtree(root, onexc=retry)
    else:
        shutil.rmtree(root, onerror=retry)


def tree_size(root: Path, limit: int) -> int:
    """Total bytes of the regular files under root, without following links; stops counting
    once the total passes limit. A root that is not a real folder counts as over the limit."""
    if not is_real_dir(root):
        return limit + 1
    total = 0
    for _, info in _real_entries(root):
        if stat.S_ISREG(info.st_mode):
            total += info.st_size
            if total > limit:
                return total
    return total
