"""Case directory layout, atomic writes and the single-writer case lock."""

from __future__ import annotations

import json
import os
import stat
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .hashing import open_regular
from .model import FIAError

JSON_LIMIT = 64 * 1024 * 1024  # also the largest result file analysis may write


@dataclass(frozen=True)
class CaseLayout:
    root: Path

    @property
    def case_file(self) -> Path:
        return self.root / "case.json"

    @property
    def custody_file(self) -> Path:
        return self.root / "custody.jsonl"

    @property
    def lock_file(self) -> Path:
        return self.root / "case.lock"

    @property
    def evidence_dir(self) -> Path:
        return self.root / "evidence"

    @property
    def registry_file(self) -> Path:
        return self.evidence_dir / "registry.json"

    @property
    def results_dir(self) -> Path:
        return self.root / "results"

    @property
    def reports_dir(self) -> Path:
        return self.root / "reports"

    def _checked(self, textual: Path, shown: object) -> Path:
        """A case path must stay inside the case and must not pass through a link or '..'.

        A link would let FIA record one path while reading or writing another, and would make
        O_NOFOLLOW useless because the link is already resolved.
        """
        if ".." in textual.parts:
            raise FIAError(f"Path inside the case goes through a link or '..': {shown}")
        root = self.root.resolve()
        resolved = textual.resolve()
        if resolved != root and root not in resolved.parents:
            raise FIAError(f"Path escapes the case directory: {shown}")
        if resolved != Path(os.path.abspath(textual)):
            raise FIAError(f"Path inside the case goes through a link or '..': {shown}")
        return resolved

    def relative(self, path: Path) -> str:
        """Store a path as text relative to the case."""
        return self._checked(path, path).relative_to(self.root.resolve()).as_posix()

    def resolve(self, relative: str) -> Path:
        """Turn a stored relative path back into a path inside the case."""
        return self._checked(self.root.resolve() / relative, repr(relative))


# Windows IsReparseTagNameSurrogate: the reparse points that name another file or folder
# (symbolic links and junctions), not those that store data (OneDrive placeholders, dedup).
NAME_SURROGATE = 0x20000000


def is_link_status(info: os.stat_result) -> bool:
    """True for the status (from lstat) of a symbolic link, or on Windows of a junction or other
    name-surrogate reparse point: Path.is_symlink() is false for a junction, and is_dir(),
    open() and os.replace() all follow one."""
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info, "st_reparse_tag", 0) & NAME_SURROGATE)


def is_link(path: Path) -> bool:
    """True when path itself is a link (see is_link_status); False when it is missing."""
    try:
        return is_link_status(os.lstat(path))
    except OSError:
        return False


def _reject_constant(name: str) -> None:
    raise ValueError(f"Non-finite number {name} is not allowed")


def read_bytes(path: Path, limit: int) -> bytes:
    if path.is_symlink() or not path.is_file():
        raise FIAError(f"Expected a regular file: {path}")
    # open_regular refuses a link or FIFO swapped in after this check, without blocking.
    with open_regular(path) as stream:
        # A read of n bytes reserves n bytes first, so size it by the file, not the limit.
        size = os.fstat(stream.fileno()).st_size
        data = stream.read(min(size, limit) + 1)
        if len(data) > size:  # the file grew while it was read
            data += stream.read(limit + 1 - len(data))
    if len(data) > limit:
        raise FIAError(f"{path.name} exceeds {limit} bytes")
    return data


def parse_json(data: bytes, name: str) -> Any:
    try:
        return json.loads(data.decode("utf-8"), parse_constant=_reject_constant)
    except RecursionError as error:
        raise FIAError(f"{name} is nested too deeply to read") from error
    except (UnicodeDecodeError, ValueError) as error:
        raise FIAError(f"{name} is not valid JSON: {error}") from error


def read_json(path: Path, limit: int = JSON_LIMIT) -> Any:
    return parse_json(read_bytes(path, limit), path.name)


def write_bytes_atomic(path: Path, data: bytes) -> None:
    """Write next to the target, flush to disk, then rename over it in one step."""
    descriptor, temp_name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp_name, path)
    except BaseException:
        Path(temp_name).unlink(missing_ok=True)
        raise


def encode_json(value: Any) -> bytes:
    """The one encoding for stored JSON. Raises TypeError or ValueError for values JSON cannot
    hold exactly (bytes, NaN, infinity, mixed-type keys, unpaired surrogates)."""
    return (json.dumps(value, indent=2, sort_keys=True, ensure_ascii=False, allow_nan=False)
            + "\n").encode("utf-8")


def write_json_atomic(path: Path, value: Any) -> bytes:
    data = encode_json(value)
    write_bytes_atomic(path, data)
    return data


class CaseLock:
    """Exclusive lock file; a crashed run leaves it behind on purpose for the examiner to review."""

    def __init__(self, layout: CaseLayout) -> None:
        self._path = layout.lock_file
        self._held = False

    def __enter__(self) -> CaseLock:
        try:
            descriptor = os.open(self._path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        except FileExistsError as error:
            raise FIAError(
                f"The case is locked by another operation ({self._path}). If no other FIA "
                "process is running, review the case and remove the lock file manually."
            ) from error
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            stream.write(f"pid={os.getpid()}\n")
        self._held = True
        return self

    def __exit__(self, *exc: object) -> None:
        if self._held:
            self._path.unlink(missing_ok=True)
            self._held = False
