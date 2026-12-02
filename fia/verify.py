"""Read-only verification of a case: custody chain, evidence, originals, results and reports.

Verification never writes to the case. Each check reports pass, fail or warn; the case verifies
only when no check fails.
"""

from __future__ import annotations

import os
import re
import stat
from pathlib import Path

from . import custody
from .case import load_case
from .evidence import load_registry
from .hashing import sha256_file
from .model import FIAError
from .report import latest_events, read_recorded_json
from .storage import CaseLayout, is_link, read_json

SHA256 = re.compile(r"[0-9a-f]{64}")
WRITE_BITS = stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH
# Files FIA never reads that appear without anyone tampering: desktop metadata written when a
# folder is browsed, and temp files left by an interrupted write of FIA's own. They are listed as
# a warning so the examiner can review and remove them. Any other unrecorded file, and any link,
# fails.
OS_METADATA = frozenset({".ds_store", "thumbs.db", "desktop.ini"})  # any ASCII letter case
TEMP_FILE = re.compile(r"\.(.+)\.[a-z0-9_]{8}\.tmp")  # the names tempfile.mkstemp gives
EVIDENCE_FOLDER = re.compile(r"evidence/[0-9a-f]{32}")
RESULTS_FOLDER = re.compile(r"results/[0-9a-f]{32}")


def _fia_writes(folder: str, name: str) -> bool:
    """Whether FIA writes a file called ``name`` in ``folder`` (relative to the case)."""
    return ((folder, name) in {("reports", "report.json"), ("reports", "report.html"),
                               ("evidence", "registry.json")}
            or (name == "manifest.json" and EVIDENCE_FOLDER.fullmatch(folder) is not None)
            or (name.endswith(".json") and RESULTS_FOLDER.fullmatch(folder) is not None))


def _harmless(layout: CaseLayout, relative: str, listings: dict[Path, set[str]]) -> bool:
    path = layout.root / relative
    if path.is_symlink() or not path.is_file():
        return False
    folder, _, name = relative.rpartition("/")
    if name.isascii() and name.lower() in OS_METADATA:
        return True
    if name.startswith("._"):  # macOS metadata for a file or folder next to it, by exact name
        if path.parent not in listings:  # each folder is listed once per run
            listings[path.parent] = set(os.listdir(path.parent))
        return name[2:] in listings[path.parent]
    if name == ".working_copy.partial":
        return EVIDENCE_FOLDER.fullmatch(folder) is not None
    match = TEMP_FILE.fullmatch(name)
    return match is not None and _fia_writes(folder, match.group(1))


def _resolve(layout: CaseLayout, relative: str) -> Path | None:
    """A stored path inside the case, or None when it escapes or goes through a link."""
    try:
        return layout.resolve(relative)
    except FIAError:
        return None


def _file_sha(path: Path) -> str | None:
    """Hash of a regular file, or None when it is missing, a link or unreadable. Checking the
    path can itself raise (PermissionError on a folder without access), so it is inside the try."""
    try:
        if path.is_symlink() or not path.is_file():
            return None
        return sha256_file(path)[0]
    except (OSError, FIAError):
        return None


def _valid_manifest(data: object) -> bool:
    """Same rules as evidence_integrity.read_manifest (version 1)."""
    return (isinstance(data, dict) and data.keys() == {"version", "sha256", "size_bytes"}
            and type(data["version"]) is int and data["version"] == 1
            and isinstance(data["sha256"], str) and SHA256.fullmatch(data["sha256"]) is not None
            and type(data["size_bytes"]) is int and data["size_bytes"] >= 0)


def _case_entries(layout: CaseLayout) -> set[str]:
    """Every file, and every link, under evidence/, results/ and reports/ (links not followed;
    a junction, which os.walk enters on Windows, is listed and not entered)."""
    entries = set()
    for directory in (layout.evidence_dir, layout.results_dir, layout.reports_dir):
        for current, dirnames, filenames in os.walk(directory):
            for name in list(dirnames):
                if is_link(Path(current) / name):
                    dirnames.remove(name)
                    filenames.append(name)
            for name in filenames:
                entries.add((Path(current) / name).relative_to(layout.root).as_posix())
    return entries


def verify_case(case_dir: Path, check_originals: bool = True,
                expected_head: str | None = None) -> dict:
    if expected_head is not None and not SHA256.fullmatch(expected_head):
        raise FIAError("Expected head must be a 64-character lowercase SHA-256 hex value")
    layout, case = load_case(case_dir)
    checks: list[dict] = []

    def record(name: str, status: str, detail: str) -> None:
        checks.append({"check": name, "status": status, "detail": detail})

    # Verification takes no lock (taking one would write to the case). Say so when another
    # operation may be changing the case while it is read.
    if layout.lock_file.exists():
        record("case.lock", "warn", "case.lock is present: another operation may be running or "
               "may have crashed; files can change while they are verified")

    events = custody.read_events(layout.custody_file)
    problems = custody.verify_chain(events)
    record("custody.chain", "fail" if problems else "pass",
           "; ".join(problems) if problems else f"{len(events)} events, links and hashes intact")
    if expected_head is not None:
        hashes = [event.get("event_hash") for event in events]
        if expected_head in hashes:
            appended = len(hashes) - 1 - hashes.index(expected_head)
            record("custody.expected_head", "pass",
                   f"expected head is in the log; {appended} events were appended after it")
        else:
            record("custody.expected_head", "fail", "expected head is not in the log: events "
                   "were removed or the log was rebuilt")

    created = events[0] if events and events[0].get("action") == "case.created" else None
    created_details = created.get("details") if created else None
    case_sha = _file_sha(layout.case_file)
    if not isinstance(created_details, dict):
        record("case.file", "fail", "no case.created event to compare case.json with")
    elif created_details.get("case_file_sha256") == case_sha:
        record("case.file", "pass", "case.json matches its creation record")
    else:
        record("case.file", "fail", "case.json does not match its creation record")

    acquired = latest_events(events, "evidence.acquired", "evidence_id")
    items = load_registry(layout)
    if set(acquired) != {item["evidence_id"] for item in items}:
        record("evidence.registry", "fail", "registry and custody acquisitions differ")
    for item in items:
        evidence_id, expected = item["evidence_id"], item["original"]["sha256"]
        logged = acquired.get(evidence_id, {}).get("details", {})
        working = _resolve(layout, item["working_copy"])
        working_sha = _file_sha(working) if working else None
        manifest_file = _resolve(layout, item["manifest"])
        try:
            manifest = read_json(manifest_file, limit=4096) if manifest_file else None
        except FIAError:
            manifest = None
        consistent = (working_sha == expected and _valid_manifest(manifest)
                      and manifest["sha256"] == expected
                      and manifest["size_bytes"] == working.stat().st_size
                      and logged.get("sha256") == expected
                      and logged.get("type") == item["type"]
                      and logged.get("working_copy") == item["working_copy"])
        record(f"evidence.{evidence_id}.working_copy", "pass" if consistent else "fail",
               "working copy, manifest, registry and custody agree" if consistent
               else "working copy, manifest, registry or custody disagree")
        if working and working.is_file() and working.stat().st_mode & WRITE_BITS:
            record(f"evidence.{evidence_id}.read_only", "warn",
                   "working copy has write permission bits set")
        if check_originals:
            original = Path(item["original"]["path"])
            original_sha = _file_sha(original)
            if original_sha is None:
                record(f"evidence.{evidence_id}.original", "warn",
                       "original source is not accessible from here; not re-verified")
            else:
                same = original_sha == expected
                record(f"evidence.{evidence_id}.original", "pass" if same else "fail",
                       "original re-hashed and unchanged since acquisition" if same
                       else "original no longer matches its acquisition hash")

    results = latest_events(events, "analysis.completed", "result_file")
    for relative, event in sorted(results.items()):
        path = _resolve(layout, relative)
        ok = False
        if path is not None:
            # Read at its own size once its hash matches: a result written before the
            # single-file limit existed can be larger.
            try:
                result = read_recorded_json(path, event["details"]["result_sha256"], relative)
                ok = isinstance(result, dict) and result.get("evidence_sha256") == acquired.get(
                    result.get("evidence_id"), {}).get("details", {}).get("sha256")
            except (FIAError, OSError, KeyError, TypeError):
                ok = False
        record(f"result.{relative}", "pass" if ok else "fail",
               "matches custody record and evidence hash" if ok else "does not match its record")

    reports = latest_events(events, "report.generated", "report_id")
    if not reports:
        record("report", "warn", "no report has been generated")
    for event in reports.values():
        details = event["details"]
        matches = {}
        for kind in ("json", "html"):
            path = _resolve(layout, details[f"{kind}_file"])
            matches[kind] = path is not None and _file_sha(path) == details[f"{kind}_sha256"]
            record(f"report.{kind}", "pass" if matches[kind] else "fail",
                   "matches custody record" if matches[kind]
                   else "does not match its custody record")
        if not matches["json"]:
            for name in ("report.provenance", "report.custody_head"):
                record(name, "fail", "not checked: report.json does not match its custody record")
            continue
        # report.json combines every result, so it can legitimately exceed the limit for a
        # single file; it is read at its own size once its hash matches.
        report_json = layout.resolve(details["json_file"])
        known = {item["evidence_id"]: item["original"]["sha256"] for item in items}
        report_head = None
        try:
            report = read_recorded_json(report_json, details["json_sha256"], "report.json")
            report_head = report["custody"]["head_hash"]
            orphans = [a["artifact_id"] for a in report["artifacts"]
                       if known.get(a["provenance"]["evidence_id"])
                       != a["provenance"]["evidence_sha256"]]
            record("report.provenance", "fail" if orphans else "pass",
                   f"{len(orphans)} artifacts lack valid provenance" if orphans
                   else "every artifact traces to registered evidence")
        except (FIAError, OSError, KeyError, TypeError) as error:
            record("report.provenance", "fail",
                   f"report structure cannot be read ({type(error).__name__})")
        head_ok = details.get("custody_head_at_generation") == event.get("prev_hash") == report_head
        record("report.custody_head", "pass" if head_ok else "fail",
               "the report's head hash is the event just before its own record" if head_ok
               else "the report's head hash does not match its place in the custody log")

    recorded = {layout.relative(layout.registry_file)} | set(results)
    recorded |= {path for item in items for path in (item["working_copy"], item["manifest"])}
    recorded |= {event["details"][key] for event in reports.values()
                 for key in ("json_file", "html_file")}
    entries = sorted(_case_entries(layout) - recorded)
    listings: dict[Path, set[str]] = {}
    leftovers = [entry for entry in entries if _harmless(layout, entry, listings)]
    unrecorded = sorted(set(entries) - set(leftovers))
    record("case.unrecorded_files", "fail" if unrecorded else "pass",
           f"{len(unrecorded)} files have no custody record: {', '.join(unrecorded[:10])}"
           if unrecorded else "every file in evidence/, results/ and reports/ is recorded")
    if leftovers:
        record("case.leftover_files", "warn",
               f"{len(leftovers)} temporary or desktop metadata files, not used by FIA; review "
               f"and remove: {', '.join(leftovers[:10])}")

    verified = not any(check["status"] == "fail" for check in checks)
    return {"case_id": case.case_id, "verified": verified, "checks": checks,
            "custody_head_hash": custody.head_hash(events),
            "note": "Read-only verification; nothing in the case was modified."}
