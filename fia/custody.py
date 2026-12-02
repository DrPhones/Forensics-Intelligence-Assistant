"""Append-only, hash-chained chain-of-custody log (JSON Lines).

Each event stores the hash of the previous event, and the first event must be ``case.created``.
Editing, inserting, reordering or removing an event before the last one breaks verification.

Limits: removing events from the end (truncation) leaves a valid shorter chain, and anyone who
can write the file can rebuild the whole chain. The verifier catches truncation that leaves a
result or report file without its record, but in general only a head hash kept outside the case
(``fia verify --expected-head``) proves nothing was removed. Signing is a later decision (KI-001).
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from pathlib import Path

from .model import FIAError, canonical_json, utc_now

GENESIS = "0" * 64
LINE_LIMIT = 1024 * 1024
ACTION = re.compile(r"[a-z]+(\.[a-z_]+)+")


def _event_hash(event: dict) -> str:
    body = {key: value for key, value in event.items() if key != "event_hash"}
    return hashlib.sha256(canonical_json(body)).hexdigest()


def read_events(path: Path) -> list[dict]:
    if not path.exists():
        return []
    if path.is_symlink() or not path.is_file():
        raise FIAError(f"Expected a regular custody file: {path}")
    events = []
    with path.open("rb") as stream:
        for number, line in enumerate(stream, start=1):
            if len(line) > LINE_LIMIT:
                raise FIAError(f"Custody line {number} exceeds {LINE_LIMIT} bytes")
            try:
                event = json.loads(line.decode("utf-8"))
            except (UnicodeDecodeError, ValueError, RecursionError) as error:
                raise FIAError(f"Custody line {number} is not valid JSON") from error
            if not isinstance(event, dict):
                raise FIAError(f"Custody line {number} is not an object")
            events.append(event)
    return events


def verify_chain(events: list[dict]) -> list[str]:
    """Return a list of problems; an empty list means the chain is intact."""
    if not events:
        return ["custody log is missing or empty"]
    problems = []
    if events[0].get("action") != "case.created":
        problems.append("event 0: the log does not start with case.created")
    previous = GENESIS
    for index, event in enumerate(events):
        if event.get("seq") != index:
            problems.append(f"event {index}: sequence is {event.get('seq')!r}, expected {index}")
        if event.get("prev_hash") != previous:
            problems.append(f"event {index}: previous-hash link is broken")
        try:
            recomputed = _event_hash(event)
        except (TypeError, ValueError):
            problems.append(f"event {index}: cannot be re-encoded for hashing")
            recomputed = None
        if recomputed is None or event.get("event_hash") != recomputed:
            problems.append(f"event {index}: content does not match its hash")
        previous = event.get("event_hash") if isinstance(event.get("event_hash"), str) else ""
    return problems


def require_intact(path: Path) -> list[dict]:
    """Return the events, or raise if the log is missing, empty, broken or wrongly started.

    Call it under the case lock before writing anything, so a damaged log stops the operation
    before any file changes.
    """
    events = read_events(path)
    problems = verify_chain(events)
    if problems:
        raise FIAError("Custody log failed verification; nothing was changed: " + problems[0])
    return events


def append_event(path: Path, action: str, actor: str, details: dict,
                 create: bool = False) -> dict:
    """Append one event to an intact log. Only case creation (``create=True``) starts a log."""
    if not ACTION.fullmatch(action):
        raise FIAError(f"Invalid custody action name: {action!r}")
    if create:
        if action != "case.created" or path.exists() or path.is_symlink():
            raise FIAError("A custody log can only be started by case creation, once")
        events: list[dict] = []
    else:
        events = require_intact(path)
    event = {
        "seq": len(events),
        "timestamp": utc_now(),
        "action": action,
        "actor": actor,
        "details": details,
        "prev_hash": events[-1]["event_hash"] if events else GENESIS,
    }
    event["event_hash"] = _event_hash(event)
    line = json.dumps(event, sort_keys=True, ensure_ascii=False, allow_nan=False) + "\n"
    with path.open("a", encoding="utf-8", newline="\n") as stream:
        stream.write(line)
        stream.flush()
        os.fsync(stream.fileno())
    return event


def head_hash(events: list[dict]) -> str:
    return events[-1]["event_hash"] if events else GENESIS
