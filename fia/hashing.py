"""Streaming SHA-256 for evidence files. Evidence is only ever opened for reading."""

from __future__ import annotations

import hashlib
import os
import stat
from pathlib import Path
from typing import BinaryIO

from .model import FIAError

CHUNK = 1024 * 1024
# O_BINARY stops Windows from translating line endings. O_NOFOLLOW refuses a symbolic link swapped
# in after an earlier check. O_NONBLOCK keeps a FIFO or device from blocking the open; it has no
# effect on reads from a regular file. Flags the platform lacks are 0.
_READ_FLAGS = (os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
               | getattr(os, "O_NONBLOCK", 0))
# Linux only: leave the access time unchanged. Allowed only for the file's owner or a privileged
# process, so it is retried without the flag when refused.
_NOATIME = getattr(os, "O_NOATIME", 0)


def open_regular(path: Path) -> BinaryIO:
    """Open an existing regular file read-only, or raise. Never follows a final symbolic link."""
    try:
        descriptor = os.open(path, _READ_FLAGS | _NOATIME)
    except PermissionError:
        if not _NOATIME:
            raise
        descriptor = os.open(path, _READ_FLAGS)
    try:
        if not stat.S_ISREG(os.fstat(descriptor).st_mode):
            raise FIAError(f"Not a regular file: {path}")
        return os.fdopen(descriptor, "rb")
    except BaseException:
        os.close(descriptor)
        raise


def _too_large(path: Path, limit: int) -> FIAError:
    return FIAError(f"{path.name} grew beyond the {limit}-byte limit while being read")


def sha256_file(path: Path, limit: int | None = None) -> tuple[str, int]:
    digest = hashlib.sha256()
    size = 0
    with open_regular(path) as stream:
        while chunk := stream.read(CHUNK):
            size += len(chunk)
            if limit is not None and size > limit:
                raise _too_large(path, limit)
            digest.update(chunk)
    return digest.hexdigest(), size


def copy_with_hash(source: Path, target: Path, limit: int | None = None) -> tuple[str, int]:
    """Copy source to a new target file, hashing the bytes read from the source."""
    digest = hashlib.sha256()
    size = 0
    with open_regular(source) as reader, target.open("xb") as writer:
        while chunk := reader.read(CHUNK):
            size += len(chunk)
            if limit is not None and size > limit:
                raise _too_large(source, limit)
            digest.update(chunk)
            writer.write(chunk)
        writer.flush()
        os.fsync(writer.fileno())
    return digest.hexdigest(), size
