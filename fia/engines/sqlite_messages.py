"""Parser for the FIA synthetic messages schema.

This engine exists to prove the pipeline end to end on synthetic data. It recognises only the
schema written by ``fia.synthetic``; real application databases need their own engines.
"""

from __future__ import annotations

import base64
import math
import sqlite3
from datetime import datetime, timezone

from ..model import Artifact, EngineOutput, Provenance, TimelineEvent, stable_id
from .base import EngineContext, EngineManifest, stored_size, to_utc_iso

COLUMNS = ("id", "sender", "recipient", "body", "sent_at", "direction")
REQUIRED_COLUMNS = set(COLUMNS)
TEXT_COLUMNS = ("sender", "recipient", "body", "direction")
# Text and BLOB cells are cut inside SQLite, so one huge cell never has to fit in memory, and
# their full byte length is read alongside to report truncation. TEXT is read as raw bytes
# (CAST AS BLOB): SQLite's text functions stop at the first NUL character, which would silently
# drop the rest of the value. Column names are constants, never taken from the evidence.
SELECT = ("SELECT {rowid}, " + ", ".join(
    f"typeof({c}), CASE WHEN typeof({c}) IN ('text', 'blob') THEN substr(CAST({c} AS BLOB), 1, "
    f"CASE typeof({c}) WHEN 'text' THEN :text_bytes ELSE :chars END) ELSE {c} END, "
    f"CASE WHEN typeof({c}) IN ('text', 'blob') THEN length(CAST({c} AS BLOB)) END"
    for c in COLUMNS) + " FROM messages ORDER BY {rowid} LIMIT :rows")
# SQLite's names for the real row id. A column with one of these names hides that name, so the
# first name no column uses is read; locators and artifact IDs depend on it being the real one.
ROWID_ALIASES = ("rowid", "_rowid_", "oid")
CODECS = {"UTF-8": "utf-8", "UTF-16le": "utf-16-le", "UTF-16be": "utf-16-be"}
# SQLite calls the progress handler every this many virtual-machine steps; it interrupts the
# statement once the run's deadline has passed or it was cancelled (KI-003). A single built-in
# call, such as reading one huge cell, is not interrupted until it returns.
PROGRESS_STEPS = 10_000
STOP_MESSAGES = {"limit.time": "Time limit reached", "engine.cancelled": "Run cancelled"}
MAX_BYTES_PER_CHAR = 4  # true for both UTF-8 and UTF-16


class _UndecodableText(bytes):
    """A TEXT cell that is not valid in the database's text encoding, kept as its raw bytes
    instead of failing the run."""


def _read_cell(kind: str, value: object, size: int | None, codec: str,
               chars: int) -> tuple[object, bool]:
    """The cell value, cut to ``chars`` characters (bytes for a BLOB), and whether it was cut."""
    if kind in ("text", "blob") and value is None:
        value = b""  # SQLite's substr returns NULL, not an empty BLOB, for an empty value
    if kind == "blob":
        return bytes(value[:chars]), size > chars
    if kind != "text":
        return value, False
    whole = size <= len(value)
    try:
        text = value.decode(codec)
    except UnicodeDecodeError as error:
        # The window holds MAX_BYTES_PER_CHAR bytes per character kept, so the characters kept
        # are always complete in it. A character split at the cut, or invalid bytes past the
        # characters kept, leave them valid; only invalid bytes among them make the value
        # undecodable. Then the whole window is kept, so the invalid bytes are in what is stored.
        text = value[:error.start].decode(codec)
        if len(text) < chars:
            return _UndecodableText(value), not whole
        return text[:chars], True
    return text[:chars], not whole or len(text) > chars


def _json_value(value: object) -> object:
    """Keep the stored value and its type; wrap the ones JSON cannot hold exactly."""
    if isinstance(value, _UndecodableText):
        return {"undecodable_text_base64": base64.b64encode(value).decode("ascii")}
    if isinstance(value, bytes):
        return {"blob_base64": base64.b64encode(value).decode("ascii")}
    if isinstance(value, float) and not math.isfinite(value):
        return {"real_non_finite": repr(value)}
    return value


def _stopped(error: sqlite3.Error, context: EngineContext) -> str | None:
    """The stop reason if ``error`` is SQLite interrupting a statement for the deadline or a
    cancellation, else None."""
    if getattr(error, "sqlite_errorcode", None) != sqlite3.SQLITE_INTERRUPT:
        return None
    return context.stop_reason()


def _next_row(rows: sqlite3.Cursor, context: EngineContext) -> tuple[tuple | None, str | None]:
    """The next row (None at the end), or the reason to stop reading: the deadline and
    cancellation are checked before each row, and SQLite interrupts a statement that runs past
    them."""
    reason = context.stop_reason()
    if reason is not None:
        return None, reason
    try:
        return next(rows, None), None
    except sqlite3.Error as error:
        reason = _stopped(error, context)
        if reason is None:
            raise
        return None, reason


class SyntheticMessagesEngine:
    manifest = EngineManifest(
        engine_id="fia.sqlite.synthetic_messages",
        name="Synthetic messages (SQLite)",
        version="0.1.5",
        evidence_types=("sqlite",),
        license="Apache-2.0",
        limitations=(
            "Recognises only the FIA synthetic 'messages' table, not any real application.",
            "Reads the main database file only; WAL and journal contents are not parsed.",
            "Deleted records and free pages are not recovered.",
            "Cannot open a database through a Windows network (UNC) path (KI-014).",
        ),
    )

    def run(self, context: EngineContext) -> EngineOutput:
        uri = context.path.resolve().as_uri() + "?mode=ro&immutable=1"
        try:
            connection = sqlite3.connect(uri, uri=True)
        except sqlite3.Error as error:
            return EngineOutput("error", warnings=[f"Cannot open database: {str(error)[:200]}"])
        try:
            connection.set_progress_handler(lambda: context.stop_reason() is not None,
                                            PROGRESS_STEPS)
            connection.execute("PRAGMA query_only = ON")
            return self._extract(connection, context)
        except sqlite3.Error as error:
            reason = _stopped(error, context)
            if reason is not None:
                return EngineOutput("error", warnings=[
                    f"{STOP_MESSAGES[reason]} before the 'messages' table was read."])
            return EngineOutput("error", warnings=[
                f"Database is unreadable or corrupt: {str(error)[:200]}"])
        finally:
            connection.close()

    def _extract(self, connection: sqlite3.Connection, context: EngineContext) -> EngineOutput:
        tables = {row[0] for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'")}
        if "messages" not in tables:
            return EngineOutput("unsupported", warnings=["No 'messages' table found."])
        columns = {row[1] for row in connection.execute("PRAGMA table_info(messages)")}
        missing = REQUIRED_COLUMNS - columns
        if missing:
            return EngineOutput("unsupported",
                                warnings=[f"'messages' table lacks columns: {sorted(missing)}"])
        alias = self._rowid_alias(connection, columns)
        if alias is None:
            return EngineOutput("unsupported", warnings=[
                "'messages' table has no readable row id (WITHOUT ROWID, or columns named "
                "rowid, _rowid_ and oid); locators would not be reliable."])

        output = EngineOutput("ok")
        limit, chars = context.limits.max_rows, context.limits.max_text_chars
        budget = context.limits.max_output_bytes
        encoding = connection.execute("PRAGMA encoding").fetchone()[0]
        codec = CODECS.get(encoding, "utf-8")
        parameters = {"chars": chars, "text_bytes": chars * MAX_BYTES_PER_CHAR, "rows": limit + 1}
        rows_read = 0
        rows = connection.execute(SELECT.format(rowid=alias), parameters)
        while True:
            row, reason = _next_row(rows, context)
            if reason is not None:
                output.warnings.append(f"{STOP_MESSAGES[reason]}; only the first {rows_read} "
                                       "rows were read.")
                break
            if row is None:
                break
            if rows_read == limit:
                output.warnings.append(f"Row limit reached; only the first {limit} rows were read.")
                break
            rowid, record, cut = row[0], {}, []
            for index, column in enumerate(COLUMNS):
                kind, value, size = row[1 + 3 * index: 4 + 3 * index]
                record[column], truncated = _read_cell(kind, value, size, codec, chars)
                if truncated:
                    cut.append(f"rowid {rowid}: '{column}' truncated.")
            data = {"message_id": _json_value(record["id"])}
            data.update({column: _json_value(record[column]) for column in TEXT_COLUMNS})
            provenance = Provenance(context.evidence_id, context.evidence_sha256,
                                    self.manifest.engine_id, self.manifest.version,
                                    {"table": "messages", "rowid": rowid})
            artifact_id = stable_id(context.evidence_sha256, self.manifest.engine_id, rowid)
            artifact = Artifact(artifact_id, "message", data, provenance)
            timestamp = self._timestamp(record["sent_at"])
            if timestamp is None:
                cut.append(f"rowid {rowid}: missing or invalid 'sent_at'.")
            direction = record["direction"]
            if not isinstance(direction, str) or not direction:
                direction = "unknown-direction"
            event = TimelineEvent(
                stable_id(artifact_id, "sent_at"), timestamp,
                {"field": "sent_at", "raw": _json_value(record["sent_at"]),
                 "format": "unix_seconds_utc"},
                f"Message {direction}", artifact_id, provenance)
            # The row's whole contribution to the result counts against the budget.
            cost = stored_size(artifact) + stored_size(event) + sum(map(stored_size, cut))
            if cost > budget:
                output.warnings.append(f"Output limit of {context.limits.max_output_bytes} "
                                       f"bytes reached; only the first {rows_read} rows were "
                                       "read.")
                break
            budget -= cost
            rows_read += 1
            output.artifacts.append(artifact)
            output.timeline.append(event)
            output.warnings.extend(cut)
        if output.warnings:
            output.status = "partial"
        output.stats = {"rows_read": rows_read, "text_encoding": encoding}
        return output

    @staticmethod
    def _rowid_alias(connection: sqlite3.Connection, columns: set[str]) -> str | None:
        """The first row id name no column hides (column names are case-insensitive), or None
        if every name is hidden or the table has no row id."""
        names = {name.lower() for name in columns}
        alias = next((name for name in ROWID_ALIASES if name not in names), None)
        if alias is None:
            return None
        try:
            connection.execute(f"SELECT {alias} FROM messages LIMIT 0")  # alias is a constant
        except sqlite3.OperationalError as error:
            # "no such column" (a WITHOUT ROWID table) is SQLITE_ERROR; an interruption or
            # corruption goes on to the caller's handling.
            if getattr(error, "sqlite_errorcode", None) != sqlite3.SQLITE_ERROR:
                raise
            return None
        return alias

    @staticmethod
    def _timestamp(raw: object) -> str | None:
        if type(raw) is not int:
            return None
        try:
            return to_utc_iso(datetime.fromtimestamp(raw, tz=timezone.utc))
        except (OverflowError, OSError, ValueError):
            return None
