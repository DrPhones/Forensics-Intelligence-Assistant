"""Universal Engine Protocol, versions 1 and 2.

An engine reads one working copy and returns extracted artifacts and timeline events, each with
provenance back to the exact location it came from. Engines must not write anywhere, call the
network, or interpret findings. They are registered statically in ``fia.engines``; there is no
dynamic plugin loading. Version 2 adds a richer manifest (input and output schema versions,
capabilities, compatibility, resource, timeout, cancellation and partial-result policies,
upstream provenance, validation status) and structured diagnostic codes. Version 1 engines keep
working unchanged.
"""

from __future__ import annotations

import math
import re
import threading
import time
from collections.abc import Mapping
from dataclasses import asdict, dataclass, field, fields
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Protocol

from ..model import Artifact, EngineOutput, FIAError, TimelineEvent
from ..storage import encode_json

if TYPE_CHECKING:
    from .external import ToolInstall

ENGINE_ID = re.compile(r"[a-z0-9]+(\.[a-z0-9_]+)+")
SCHEMA_ID = re.compile(r"fia\.[a-z0-9.-]+/[1-9][0-9]*")
MIN_TIMESTAMP = datetime(1970, 1, 1, tzinfo=timezone.utc)
MAX_TIMESTAMP = datetime(2100, 1, 1, tzinfo=timezone.utc)

PROTOCOL_V1 = "fia.engine/1"
PROTOCOL_V2 = "fia.engine/2"
RESULT_SCHEMAS = {PROTOCOL_V1: "fia.engine-result/1", PROTOCOL_V2: "fia.engine-result/2"}
VALIDATION_STATUSES = ("synthetic-data-only", "reference-dataset-validated",
                       "independently-reviewed")
CANCELLATION_POLICIES = ("cooperative", "process-kill")
PARTIAL_RESULT_POLICIES = ("keep", "discard")
SEVERITIES = ("info", "warning", "error")
MAX_DIAGNOSTIC_CHARS = 500
# Structured codes (protocol v2). A code says what happened; the message adds detail and must not
# quote evidence content or local paths.
DIAGNOSTIC_CODES: dict[str, str] = {
    "input.unsupported": "The input is valid but not a format or schema this engine handles.",
    "input.corrupt": "The input could not be read or parsed.",
    "input.too_large": "The input is larger than the engine accepts.",
    "limit.rows": "The row limit was reached; later rows were not read.",
    "limit.text": "A value was cut to the text limit.",
    "limit.nodes": "The node limit was reached; later nodes were not read.",
    "limit.depth": "A branch nested deeper than the depth limit was skipped.",
    "limit.output": "The output budget ran out; results so far were kept.",
    "limit.time": "The time budget ran out; results so far were kept or discarded by policy.",
    "value.missing": "An expected value was missing.",
    "value.undecodable": "A value could not be decoded and was kept as raw bytes.",
    "value.invalid": "A value did not match its expected type or format.",
    "engine.exception": "The engine raised an exception; no results were kept.",
    "engine.invalid_output": "The engine returned output that breaks the protocol.",
    "engine.output_too_large": "The result would exceed the result size limit.",
    "engine.unsupported_protocol": "The engine declares a protocol this runner does not support.",
    "engine.cancelled": "The run was cancelled; results so far were kept or discarded by policy.",
    "tool.missing": "The external tool is not installed or not configured.",
    "tool.version_mismatch": "The configured tool is not the version or commit the adapter is pinned to.",
    "tool.missing_dependency": "The external tool could not start: a dependency is missing.",
    "tool.timeout": "The external tool did not finish in time and was stopped.",
    "tool.failed": "The external tool exited with an error.",
    "tool.malformed_output": "The external tool's output did not match the expected schema.",
    "tool.empty_output": "The external tool produced no results for this input.",
    "tool.partial_output": "The external tool returned fewer results than the input holds.",
    "tool.excessive_output": "The external tool produced more output than the limit allows.",
    "tool.workspace_left": "The adapter could not remove its private workspace, which holds a "
                           "copy of the evidence.",
}


@dataclass(frozen=True)
class Diagnostic:
    code: str
    severity: str
    message: str

    def __post_init__(self) -> None:
        if self.code not in DIAGNOSTIC_CODES or self.severity not in SEVERITIES:
            raise FIAError(f"Invalid diagnostic: {self.code!r}/{self.severity!r}")
        if not isinstance(self.message, str) or len(self.message) > MAX_DIAGNOSTIC_CHARS:
            raise FIAError("A diagnostic message must be text of at most "
                           f"{MAX_DIAGNOSTIC_CHARS} characters")

    def to_dict(self) -> dict:
        return asdict(self)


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
    # Wall-clock seconds for one engine run. Built-in engines check it cooperatively; adapters
    # stop their external process when it passes.
    max_seconds: float = 300.0


LIMIT_NAMES = frozenset(field.name for field in fields(Limits))


@dataclass(frozen=True)
class ResourcePolicy:
    """What a v2 engine honours: the ``Limits`` fields it uses, its own wall-clock timeout (the
    runner applies the smaller of this and ``Limits.max_seconds``), how it can be stopped, and
    whether results gathered before a timeout or cancellation are kept."""

    limits_used: tuple[str, ...]
    timeout_seconds: float
    cancellation: str
    partial_results: str

    def __post_init__(self) -> None:
        if not set(self.limits_used) <= LIMIT_NAMES or "max_seconds" not in self.limits_used:
            raise FIAError("limits_used must name Limits fields and include max_seconds")
        timeout = self.timeout_seconds
        if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) \
                or not (math.isfinite(timeout) and timeout > 0):
            raise FIAError("timeout_seconds must be a finite positive number")
        if self.cancellation not in CANCELLATION_POLICIES \
                or self.partial_results not in PARTIAL_RESULT_POLICIES:
            raise FIAError("Unknown cancellation or partial-result policy")


@dataclass(frozen=True)
class Compatibility:
    protocols: tuple[str, ...] = (PROTOCOL_V2,)
    min_core_version: str = "0.2.0"
    # Versions of the input format or upstream tool the engine was tested with.
    tested_with: tuple[str, ...] = ()


@dataclass(frozen=True)
class UpstreamSource:
    """The third-party project an adapter runs, as installed and checked by the adapter."""

    name: str
    version: str
    commit: str
    url: str
    license: str


@dataclass(frozen=True)
class EngineManifestV2:
    engine_id: str
    name: str
    version: str
    parser_version: str
    evidence_types: tuple[str, ...]
    input_schema: str
    capabilities: tuple[str, ...]
    resources: ResourcePolicy
    license: str
    limitations: tuple[str, ...]
    compatibility: Compatibility = Compatibility()
    upstream: UpstreamSource | None = None
    validation_status: str = "synthetic-data-only"
    platforms: tuple[str, ...] = ("any",)
    permissions: tuple[str, ...] = ("read:working_copy",)
    output_schema: str = RESULT_SCHEMAS[PROTOCOL_V2]
    protocol: str = PROTOCOL_V2

    def __post_init__(self) -> None:
        if not ENGINE_ID.fullmatch(self.engine_id):
            raise FIAError(f"Invalid engine id: {self.engine_id!r}")
        if self.protocol != PROTOCOL_V2 or PROTOCOL_V2 not in self.compatibility.protocols \
                or self.output_schema != RESULT_SCHEMAS[PROTOCOL_V2]:
            raise FIAError(f"{self.engine_id}: a v2 manifest must declare {PROTOCOL_V2}")
        if not SCHEMA_ID.fullmatch(self.input_schema):
            raise FIAError(f"{self.engine_id}: input_schema must be versioned, like "
                           "'fia.input.sqlite/1'")
        if not self.evidence_types or not self.capabilities or not self.limitations:
            raise FIAError(f"{self.engine_id}: evidence types, capabilities and limitations "
                           "are required")
        if self.validation_status not in VALIDATION_STATUSES:
            raise FIAError(f"{self.engine_id}: unknown validation status")

    @property
    def test_status(self) -> str:  # the v1 name, used by reports
        return self.validation_status

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass(frozen=True)
class EngineContext:
    evidence_id: str
    evidence_sha256: str
    path: Path
    limits: Limits
    # Monotonic time (time.monotonic) after which the run must stop, and an event that cancels
    # it. Both are optional so that callers written for v1 keep working.
    deadline: float | None = None
    cancel: threading.Event | None = None
    # External tools the examiner configured (--tools), by name. Adapters only.
    tools: Mapping[str, ToolInstall] = field(default_factory=dict)

    def stop_reason(self) -> str | None:
        """The diagnostic code for why the run must stop now, or None to go on."""
        if self.cancel is not None and self.cancel.is_set():
            return "engine.cancelled"
        if self.deadline is not None and time.monotonic() >= self.deadline:
            return "limit.time"
        return None


class Engine(Protocol):
    manifest: EngineManifest | EngineManifestV2

    def run(self, context: EngineContext) -> EngineOutput: ...


def to_utc_iso(moment: datetime) -> str | None:
    """Normalise to UTC; return None for values outside a plausible range."""
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    moment = moment.astimezone(timezone.utc)
    if not MIN_TIMESTAMP <= moment < MAX_TIMESTAMP:
        return None
    return moment.isoformat(timespec="seconds").replace("+00:00", "Z")
