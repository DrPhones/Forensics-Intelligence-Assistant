"""Create and load a case directory."""

from __future__ import annotations

import hashlib
import re
from datetime import date
from pathlib import Path

from . import custody
from .model import EVIDENCE_SCHEMA, Authorization, Case, FIAError, clean_label, utc_now
from .storage import CaseLayout, CaseLock, is_link, parse_json, read_bytes, write_json_atomic

CASE_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
CASE_FILE_LIMIT = 64 * 1024


def init_case(case_dir: Path, case_id: str, title: str, examiner: str,
              authorization: Authorization, today: date | None = None) -> Case:
    if not CASE_ID.fullmatch(case_id):
        raise FIAError("Case ID must be 1-64 characters: letters, digits, '.', '_' or '-'")
    title, examiner = clean_label("Title", title), clean_label("Examiner", examiner)
    if (today or date.today()) > authorization.valid_until:
        raise FIAError(f"Authorization {authorization.reference} expired on "
                       f"{authorization.valid_until}; a case needs a current authorization")
    if is_link(case_dir):
        raise FIAError(f"Case directory must not be a link: {case_dir}")
    if case_dir.exists() and (not case_dir.is_dir() or any(case_dir.iterdir())):
        raise FIAError(f"Case directory must be new or empty: {case_dir}")
    case_dir.mkdir(parents=True, exist_ok=True)
    layout = CaseLayout(case_dir.resolve())
    case = Case(case_id, title, examiner, utc_now(), authorization)
    with CaseLock(layout):
        for directory in (layout.evidence_dir, layout.results_dir, layout.reports_dir):
            directory.mkdir()
        data = write_json_atomic(layout.case_file, case.to_dict())
        write_json_atomic(layout.registry_file, {"schema": EVIDENCE_SCHEMA, "items": []})
        custody.append_event(layout.custody_file, "case.created", case.examiner, {
            "case_id": case.case_id,
            "case_file_sha256": hashlib.sha256(data).hexdigest(),
            "authorization": authorization.to_dict(),
        }, create=True)
    return case


def _read_case(layout: CaseLayout) -> tuple[bytes, Case]:
    raw = read_bytes(layout.case_file, CASE_FILE_LIMIT)
    data = parse_json(raw, "case.json")
    if not isinstance(data, dict):
        raise FIAError("case.json must contain an object")
    return raw, Case.from_dict(data)


def load_case(case_dir: Path) -> tuple[CaseLayout, Case]:
    """Open a case and check its structure. Does not check integrity: commands that write call
    ``verified_case`` under the lock, and the verifier reports integrity as checks."""
    if is_link(case_dir) or not case_dir.is_dir():
        raise FIAError(f"Not a case directory: {case_dir}")
    layout = CaseLayout(case_dir.resolve())
    for directory in (layout.evidence_dir, layout.results_dir, layout.reports_dir):
        # relative() resolves the real path, so it also refuses a junction on any Python.
        if is_link(directory) or not directory.is_dir():
            raise FIAError(f"Case structure is incomplete or altered: '{directory.name}' must be "
                           "a directory inside the case, not a link")
        layout.relative(directory)
    return layout, _read_case(layout)[1]


def verified_case(layout: CaseLayout) -> Case:
    """Call while holding the case lock, before writing anything. The custody log must be
    intact, and case.json must match the hash recorded at creation, so an edited scope or expiry
    date is refused. The case returned is parsed from the same bytes that were checked."""
    details = custody.require_intact(layout.custody_file)[0].get("details")
    recorded = details.get("case_file_sha256") if isinstance(details, dict) else None
    raw, case = _read_case(layout)
    if recorded != hashlib.sha256(raw).hexdigest():
        raise FIAError("case.json does not match the hash recorded when the case was created; "
                       "refusing to use it")
    return case
