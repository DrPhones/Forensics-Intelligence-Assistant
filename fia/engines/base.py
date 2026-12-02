"""Universal Engine Protocol (version 1).

An engine reads one working copy and returns extracted artifacts and timeline events, each with
provenance back to the exact location it came from. Engines must not write anywhere, call the
network, or interpret findings. They are registered statically in ``fia.engines``; there is no
dynamic plugin loading.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Protocol

from ..model import Artifact, EngineOutput, FIAError, TimelineEvent
from ..storage import encode_json

ENGINE_ID = re.compile(r"[a-z0-9]+(\.[a-z0-9_]+)+")
MIN_TIMESTAMP = datetime(1970, 1, 1, tzinfo=timezone.utc)
MAX_TIMESTAMP = datetime(2100, 1, 1, tzinfo=timezone.utc)


@dataclass(frozen=True)
class EngineManifest:
    engine_id: str
    name: str
    version: str
    evidence_types: tuple[str, ...]
    license: str
    limitations: tuple[str, ...]
    platforms: tuple[str, ...] = ("any",)
    permissions: tuple[str, ...] = ("read:working_copy",)
    output_schema: str = "fia.engine-result/1"
    test_status: str = "synthetic-data-only"
    protocol: str = "fia.engine/1"

    def __post_init__(self) -> None:
        if not ENGINE_ID.fullmatch(self.engine_id):
            raise FIAError(f"Invalid engine id: {self.engine_id!r}")

    def to_dict(self) -> dict:
        return asdict(self)


def stored_size(item: Artifact | TimelineEvent | str) -> int:
    """Bytes ``item`` adds to a result file: its JSON exactly as ``encode_json`` writes it, plus
    the 4 spaces of indentation per line and the separator of an item in a result's list."""
    data = encode_json(item if isinstance(item, str) else item.to_dict())
    return len(data) + 4 * data.count(b"\n") + 2


@dataclass(frozen=True)
class Limits:
    """Per engine run. ``max_output_bytes`` bounds the result file, so with the defaults a
    result stays under the 64 MiB limit that analysis enforces and verify reads back."""

    max_rows: int = 20_000
    max_text_chars: int = 65_536
    max_plist_bytes: int = 64 * 1024 * 1024
    max_plist_nodes: int = 50_000
    max_plist_depth: int = 64
    # Bytes the artifacts, timeline events and warnings of one run take in the result file
    # (see stored_size). Bounds memory and result size whatever the input: long keys, JSON
    # escapes and values reached many times through shared references all count.
    max_output_bytes: int = 48 * 1024 * 1024


@dataclass(frozen=True)
class EngineContext:
    evidence_id: str
    evidence_sha256: str
    path: Path
    limits: Limits


class Engine(Protocol):
    manifest: EngineManifest

    def run(self, context: EngineContext) -> EngineOutput: ...


def to_utc_iso(moment: datetime) -> str | None:
    """Normalise to UTC; return None for values outside a plausible range."""
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    moment = moment.astimezone(timezone.utc)
    if not MIN_TIMESTAMP <= moment < MAX_TIMESTAMP:
        return None
    return moment.isoformat(timespec="seconds").replace("+00:00", "Z")
