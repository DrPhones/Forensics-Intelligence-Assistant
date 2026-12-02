"""Acquire a source file into the case as a hashed, read-only working copy.

The source is only ever opened for reading. Its SHA-256 is taken before the copy, again from the
bytes read during the copy, and compared with a fresh hash of the working copy. Any difference,
or a change to the source's size or modification time while copying, aborts the acquisition.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import stat
from datetime import date
from pathlib import Path

from . import custody
from .case import load_case, verified_case
from .hashing import copy_with_hash, open_regular, sha256_file
from .model import EVIDENCE_SCHEMA, EVIDENCE_TYPES, Case, FIAError, stable_id, utc_now
from .storage import (CaseLayout, CaseLock, is_link, read_json, write_bytes_atomic,
                      write_json_atomic)

SQLITE_MAGIC = b"SQLite format 3\x00"
DEFAULT_MAX_BYTES = 4 * 1024 * 1024 * 1024
EXTENSIONS = {"sqlite": ".sqlite", "plist": ".plist"}
TEMP_COPY = ".working_copy.partial"
EVIDENCE_ID = re.compile(r"[0-9a-f]{32}")
SHA256 = re.compile(r"[0-9a-f]{64}")


def detect_type(path: Path) -> str | None:
    """Identify the format from its content, never from the file name."""
    with open_regular(path) as stream:
        head = stream.read(1024)
    if head.startswith(SQLITE_MAGIC):
        return "sqlite"
    if head.startswith(b"bplist00"):
        return "plist"
    text = head.lstrip(b"\xef\xbb\xbf \t\r\n")
    if text.startswith(b"<plist") or (text.startswith(b"<?xml") and b"<plist" in head):
        return "plist"
    return None


def sqlite_notes(source: Path) -> list[str]:
    """Warn about state that a single-file copy does not capture."""
    notes = []
    with open_regular(source) as stream:
        header = stream.read(100)
    if len(header) >= 20 and (header[18] == 2 or header[19] == 2):
        notes.append("Source database header indicates WAL mode; pages still in a separate "
                     "-wal file are not part of this acquisition.")
    for suffix in ("-wal", "-journal", "-shm"):
        companion = source.with_name(source.name + suffix)
        if companion.exists():
            notes.append(f"Companion file {companion.name} exists next to the source and was "
                         "not acquired.")
    return notes


def working_copy_path(evidence_id: str, evidence_type: str) -> str:
    return f"evidence/{evidence_id}/working_copy{EXTENSIONS[evidence_type]}"


def manifest_path(evidence_id: str) -> str:
    return f"evidence/{evidence_id}/manifest.json"


def _item_problem(item: object) -> str | None:
    """Why a registry entry cannot be trusted, or None. Stored paths must equal the fixed
    layout, so an entry cannot point a read or a write anywhere else."""
    if not isinstance(item, dict):
        return "not an object"
    evidence_id, evidence_type = item.get("evidence_id"), item.get("type")
    if not isinstance(evidence_id, str) or not EVIDENCE_ID.fullmatch(evidence_id):
        return "evidence_id is not 32 lowercase hex characters"
    if not isinstance(evidence_type, str) or evidence_type not in EVIDENCE_TYPES:
        return "unknown evidence type"
    if item.get("working_copy") != working_copy_path(evidence_id, evidence_type) \
            or item.get("manifest") != manifest_path(evidence_id):
        return "stored paths do not match the case layout"
    original = item.get("original")
    if not (isinstance(original, dict) and isinstance(original.get("sha256"), str)
            and SHA256.fullmatch(original["sha256"])
            and type(original.get("size_bytes")) is int and original["size_bytes"] > 0
            and isinstance(original.get("path"), str) and isinstance(original.get("name"), str)):
        return "original record is incomplete"
    notes = item.get("notes")
    if not isinstance(notes, list) or not all(isinstance(note, str) for note in notes):
        return "notes must be a list of text"
    return None


def load_registry(layout: CaseLayout) -> list[dict]:
    data = read_json(layout.registry_file)
    if not isinstance(data, dict) or data.get("schema") != EVIDENCE_SCHEMA \
            or not isinstance(data.get("items"), list):
        raise FIAError("Evidence registry is missing or has an unsupported schema")
    seen: set[str] = set()
    for index, item in enumerate(data["items"]):
        problem = _item_problem(item)
        if problem is None and item["evidence_id"] in seen:
            problem = "duplicate evidence_id"
        if problem:
            raise FIAError(f"Evidence registry entry {index} is invalid: {problem}")
        seen.add(item["evidence_id"])
    return data["items"]


def check_working_copy(layout: CaseLayout, item: dict, actor: str, stage: str) -> None:
    """Re-hash a working copy. A mismatch, a missing file or an unreadable file is logged as
    integrity.failed and stops the operation."""
    try:
        actual: str | None = sha256_file(layout.resolve(item["working_copy"]))[0]
        reason = "hash mismatch"
    except (OSError, FIAError) as error:
        actual, reason = None, f"cannot be read ({type(error).__name__})"
    if actual != item["original"]["sha256"]:
        custody.append_event(layout.custody_file, "integrity.failed", actor, {
            "evidence_id": item["evidence_id"], "stage": stage, "reason": reason,
            "expected_sha256": item["original"]["sha256"], "actual_sha256": actual})
        raise FIAError(f"Working copy of {item['evidence_id']} no longer matches its acquisition "
                       f"hash ({stage}: {reason}); operation stopped")


def _fingerprint(path: Path) -> tuple[int, int]:
    info = path.lstat()
    return info.st_size, info.st_mtime_ns


def _log_abort(layout: CaseLayout, case: Case, source: Path, sha256: str | None,
               error: BaseException) -> None:
    reason = str(error)[:300] if isinstance(error, FIAError) else type(error).__name__
    try:
        custody.append_event(layout.custody_file, "evidence.acquisition_aborted", case.examiner, {
            "source_path": str(source), "sha256_before_copy": sha256, "reason": reason,
            "registered": False})
    except Exception as log_error:  # best effort: never replace the error being reported
        error.add_note(f"The aborted acquisition could not be logged: {log_error!r}")


def _remove_folder(folder: Path, names: tuple[str, ...]) -> None:
    """Undo a failed acquisition: the files this run creates, by name, then the empty folder.
    Nothing is followed through a link and nothing else is removed; anything unexpected is left
    in place and reported."""
    if is_link(folder) or not folder.is_dir():
        raise OSError(f"evidence/{folder.name} is no longer the folder this run created")
    for name in names:
        child = folder / name
        try:
            info = child.lstat()
        except FileNotFoundError:
            continue
        if not stat.S_ISREG(info.st_mode):
            raise OSError(f"{name} is not a regular file; left in place")
        if os.name == "nt":  # Windows refuses to delete a read-only file
            os.chmod(child, stat.S_IREAD | stat.S_IWRITE)
        child.unlink()
    folder.rmdir()


def add_evidence(case_dir: Path, source: Path, today: date | None = None,
                 max_bytes: int = DEFAULT_MAX_BYTES) -> dict:
    layout, _ = load_case(case_dir)
    if source.is_symlink():
        raise FIAError("Refusing a symbolic link as evidence; give the path of the file itself")
    if not source.exists():
        raise FIAError(f"Evidence source not found: {source}")
    if not stat.S_ISREG(source.lstat().st_mode):
        raise FIAError(f"Evidence source must be a regular file: {source}")
    source = source.resolve()
    try:
        str(source).encode("utf-8")
    except UnicodeEncodeError:
        raise FIAError("Evidence source path is not valid UTF-8 and cannot be recorded; copy the "
                       "file to a path with a UTF-8 name, note the original path, and add the "
                       "copy") from None
    if layout.root == source or layout.root in source.parents:
        raise FIAError("Evidence source must be outside the case directory")
    size_before = _fingerprint(source)
    if size_before[0] == 0:
        raise FIAError("Evidence source is empty")
    if size_before[0] > max_bytes:
        raise FIAError(f"Evidence source exceeds the {max_bytes}-byte limit")
    evidence_type = detect_type(source)
    if evidence_type is None:
        raise FIAError("Unsupported evidence format (supported: SQLite database, property list)")

    with CaseLock(layout):
        case = verified_case(layout)
        case.authorization.check(evidence_type, today or date.today())
        items = load_registry(layout)
        acquisition_hash: str | None = None
        folder: Path | None = None
        # From the first read of the source to the registry write, any failure removes what this
        # run created and is logged as evidence.acquisition_aborted.
        try:
            acquisition_hash, _ = sha256_file(source, limit=max_bytes)
            if any(item["original"]["sha256"] == acquisition_hash for item in items):
                raise FIAError("This evidence (same SHA-256) is already registered in the case")
            evidence_id = stable_id(case.case_id, acquisition_hash)
            try:
                (layout.evidence_dir / evidence_id).mkdir()
            except FileExistsError as error:
                raise FIAError(f"evidence/{evidence_id} already exists, probably left by an "
                               "interrupted run; review it and remove it, then add again") \
                    from error
            folder = layout.evidence_dir / evidence_id
            working_copy = layout.root / working_copy_path(evidence_id, evidence_type)
            temp_copy = folder / TEMP_COPY
            copy_hash, copied_bytes = copy_with_hash(source, temp_copy, limit=max_bytes)
            if _fingerprint(source) != size_before or copy_hash != acquisition_hash:
                raise FIAError("Source changed during acquisition; nothing was registered")
            working_hash, working_size = sha256_file(temp_copy)
            if working_hash != acquisition_hash or working_size != copied_bytes:
                raise FIAError("Working copy does not match the source; nothing was registered")
            os.replace(temp_copy, working_copy)
            os.chmod(working_copy, stat.S_IREAD)
            manifest = {"version": 1, "sha256": acquisition_hash, "size_bytes": copied_bytes}
            manifest_bytes = (json.dumps(manifest, indent=2) + "\n").encode("utf-8")
            write_bytes_atomic(layout.root / manifest_path(evidence_id), manifest_bytes)
            entry = {
                "evidence_id": evidence_id,
                "case_id": case.case_id,
                "type": evidence_type,
                "acquired_at": utc_now(),
                "acquired_by": case.examiner,
                "acquisition_method": "logical file copy; source opened read-only",
                "parent_evidence_ids": [],
                "transformations": [],
                "review_status": "unreviewed",
                "original": {"path": str(source), "name": source.name,
                             "sha256": acquisition_hash, "size_bytes": size_before[0],
                             "mtime_ns": size_before[1]},
                "working_copy": working_copy_path(evidence_id, evidence_type),
                "manifest": manifest_path(evidence_id),
                "notes": sqlite_notes(source) if evidence_type == "sqlite" else [],
            }
            write_json_atomic(layout.registry_file,
                              {"schema": EVIDENCE_SCHEMA, "items": [*items, entry]})
        except BaseException as error:
            if folder is not None:
                try:
                    _remove_folder(folder, (TEMP_COPY, working_copy_path(
                        evidence_id, evidence_type).rsplit("/", 1)[1], "manifest.json"))
                except OSError as cleanup_error:
                    error.add_note(f"Cleanup of evidence/{folder.name} failed: {cleanup_error}")
            _log_abort(layout, case, source, acquisition_hash, error)
            raise
        custody.append_event(layout.custody_file, "evidence.acquired", case.examiner, {
            "evidence_id": evidence_id,
            "type": evidence_type,
            "source_path": str(source),
            "sha256": acquisition_hash,
            "size_bytes": copied_bytes,
            "working_copy": entry["working_copy"],
            "manifest_sha256": hashlib.sha256(manifest_bytes).hexdigest(),
            "authorization": case.authorization.reference,
            "source_verified_unchanged": True,
        })
    return entry
