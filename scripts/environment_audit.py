"""Read-only development environment audit for FIA. Standard library only.

It only queries versions and capacity. It changes nothing and contacts no network service.
It keeps a tool's version line only when the tool exits successfully, and replaces the home
directory and user name in it with placeholders, so error text cannot leak paths or names.
Output is JSON on stdout.

    python scripts/environment_audit.py > environment.json
"""

from __future__ import annotations

import ctypes
import getpass
import json
import os
import platform
import re
import shutil
import subprocess
import sys
from pathlib import Path

TOOLS = {
    "git": ["--version"],
    "docker": ["--version"],
    "ollama": ["--version"],
    "node": ["--version"],
    "rustc": ["--version"],
    "cargo": ["--version"],
    "uv": ["--version"],
    "gh": ["--version"],
    "claude": ["--version"],
    "pwsh": ["-NoProfile", "-NonInteractive", "-Command", "$PSVersionTable.PSVersion.ToString()"],
    "nvidia-smi": ["--query-gpu=name,driver_version,memory.total", "--format=csv,noheader"],
}
PRESENCE_ONLY = ("wsl", "powershell", "python3.11", "python3.12", "python3.13")
TIMEOUT_SECONDS = 15


def total_memory_bytes() -> int | None:
    system = platform.system()
    try:
        if system == "Linux":
            with open("/proc/meminfo", encoding="ascii") as stream:
                for line in stream:
                    if line.startswith("MemTotal:"):
                        return int(line.split()[1]) * 1024
        if system == "Windows":
            class MemoryStatus(ctypes.Structure):
                _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                            ("ullTotalPhys", ctypes.c_ulonglong),
                            ("ullAvailPhys", ctypes.c_ulonglong),
                            ("ullTotalPageFile", ctypes.c_ulonglong),
                            ("ullAvailPageFile", ctypes.c_ulonglong),
                            ("ullTotalVirtual", ctypes.c_ulonglong),
                            ("ullAvailVirtual", ctypes.c_ulonglong),
                            ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]
            status = MemoryStatus()
            status.dwLength = ctypes.sizeof(MemoryStatus)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
                return int(status.ullTotalPhys)
        if system == "Darwin":
            output = subprocess.run(["sysctl", "-n", "hw.memsize"], capture_output=True,
                                    text=True, timeout=TIMEOUT_SECONDS, check=False)
            return int(output.stdout.strip())
    except (OSError, ValueError, AttributeError, subprocess.SubprocessError):
        return None
    return None


def redactions() -> list[tuple[str, str]]:
    """Values replaced in tool output: the home directory first, then the user name."""
    pairs = []
    home = str(Path.home())
    if len(home) > 3:
        pairs.append((home, "<home>"))
    try:
        user = getpass.getuser()
    except (OSError, KeyError, ImportError):  # no user name can be determined
        user = ""
    if len(user) >= 3:
        pairs.append((user, "<user>"))
    return pairs


def find_tool(name: str) -> str | None:
    """Like shutil.which, but only in absolute PATH entries. On Windows shutil.which also
    searches the current directory first, so running the audit from a folder holding a planted
    git.bat would run it."""
    extensions = [""]
    if os.name == "nt":
        extensions = os.environ.get("PATHEXT", ".COM;.EXE;.BAT;.CMD").split(os.pathsep)
    for directory in os.environ.get("PATH", "").split(os.pathsep):
        if not directory or not os.path.isabs(directory):
            continue
        for extension in extensions:
            candidate = os.path.join(directory, name + extension)
            if os.path.isfile(candidate) and os.access(candidate, os.X_OK):
                return candidate
    return None


def tool_version(name: str, args: list[str], replace: list[tuple[str, str]]) -> dict:
    path = find_tool(name)
    if path is None:
        return {"present": False}
    try:
        completed = subprocess.run([path, *args], capture_output=True, text=True,
                                   errors="replace", timeout=TIMEOUT_SECONDS, check=False,
                                   stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError) as error:
        return {"present": True, "error": type(error).__name__}
    result = {"present": True, "exit_code": completed.returncode}
    if completed.returncode == 0:
        lines = (completed.stdout or completed.stderr).strip().splitlines()
        text = lines[0][:200] if lines else ""
        for value, placeholder in replace:  # paths and names are case-insensitive on Windows
            text = re.sub(re.escape(value), placeholder, text, flags=re.IGNORECASE)
        result["version"] = text
    return result


def gib(value: int | None) -> float | None:
    return None if value is None else round(value / 1024 ** 3, 1)


def audit() -> dict:
    release = platform.release()
    disk = shutil.disk_usage(os.getcwd())
    replace = redactions()
    return {
        "schema": "fia.environment-audit/1",
        "os": {"system": platform.system(), "release": release, "machine": platform.machine(),
               "wsl": platform.system() == "Linux" and "microsoft" in release.lower()},
        "python": {"version": platform.python_version(),
                   "implementation": platform.python_implementation()},
        "cpu": {"logical_cores": os.cpu_count(), "processor": platform.processor()[:120]},
        "memory_gib": gib(total_memory_bytes()),
        "disk_gib": {"total": gib(disk.total), "free": gib(disk.free)},
        "tools": {name: tool_version(name, args, replace) for name, args in TOOLS.items()},
        "present_only": {name: find_tool(name) is not None for name in PRESENCE_ONLY},
        "note": "Read-only audit. No settings were changed and no data was sent anywhere.",
    }


if __name__ == "__main__":
    json.dump(audit(), sys.stdout, indent=2)
    sys.stdout.write("\n")
