"""Generic property-list extractor: every leaf value with its key path, every date on the timeline.

It does not interpret what a key means; it reports what is there and where.
"""

from __future__ import annotations

import base64
import math
import plistlib
from dataclasses import dataclass, field
from datetime import datetime
from xml.parsers.expat import ExpatError

from ..model import Artifact, EngineOutput, FIAError, Provenance, TimelineEvent, stable_id
from .base import EngineContext, EngineManifest, stored_size, to_utc_iso

PARSE_ERRORS = (plistlib.InvalidFileException, ExpatError, ValueError, TypeError, KeyError,
                IndexError, OverflowError, RecursionError, EOFError)


class _Limit(FIAError):
    pass


@dataclass
class _Walk:
    remaining: int
    output_remaining: int
    non_text_keys: bool = False
    too_deep: int = 0
    too_long: int = 0
    entries: dict[int, list[tuple[str | None, object]]] = field(default_factory=dict)
    bytes_key_text: dict[int, str | None] = field(default_factory=dict)


def _key_text(key: object, limit: int, walk: _Walk) -> str | None:
    """A dictionary key as text, or None when its text cannot fit in ``limit`` characters."""
    if isinstance(key, str):
        return key if len(key) <= limit else None
    walk.non_text_keys = True
    if not isinstance(key, bytes):  # numbers, dates, UIDs: short text
        text = str(key)
        return text if len(text) <= limit else None
    # The text of a bytes key is its repr, at least len + 3 characters, so a key that cannot
    # fit is never converted. One that can is converted once per key object and kept only when
    # it fits: a binary plist can share one key object among many dictionaries and visits, and
    # converting it on each would take time out of proportion to the file. Every key stays
    # referenced by its dictionary for the whole run, so an id is never reused.
    if id(key) not in walk.bytes_key_text:
        text = str(key) if len(key) + 3 <= limit else None
        walk.bytes_key_text[id(key)] = text if text is not None and len(text) <= limit else None
    return walk.bytes_key_text[id(key)]


def _display(path: list[str | int]) -> str:
    """Readable key path. Ambiguous when a key contains '/'; the locator list is exact."""
    return "/" + "/".join(str(part) for part in path)


class GenericPlistEngine:
    manifest = EngineManifest(
        engine_id="fia.plist.generic",
        name="Generic property list",
        version="0.2.6",
        evidence_types=("plist",),
        license="Apache-2.0",
        limitations=(
            "Extracts raw key paths and values; it does not interpret application meaning.",
            "Dates without a time zone are treated as UTC, as the plist format defines.",
            "NSKeyedArchiver object graphs are reported as raw structures, not decoded.",
            "A structure referenced from several places is reported at each place, up to the "
            "node and output limits.",
            "Branches nested deeper than the depth limit, or under a key path longer than the "
            "text limit, are skipped with a warning.",
        ),
    )

    def run(self, context: EngineContext) -> EngineOutput:
        size = context.path.stat().st_size
        if size > context.limits.max_plist_bytes:
            return EngineOutput("unsupported", warnings=[
                f"File is larger than the {context.limits.max_plist_bytes}-byte plist limit."])
        try:
            with context.path.open("rb") as stream:
                root = plistlib.load(stream)
        except PARSE_ERRORS as error:
            return EngineOutput("error", warnings=[
                f"Property list is unreadable or corrupt: {type(error).__name__}"])
        output = EngineOutput("ok")
        walk = _Walk(remaining=context.limits.max_plist_nodes,
                     output_remaining=context.limits.max_output_bytes)
        try:
            self._walk(root, [], 0, 0, context, output, walk)
        except _Limit as error:
            output.warnings.append(str(error))
        if walk.too_deep:
            output.warnings.append(
                f"Skipped {walk.too_deep} branches nested deeper than "
                f"{context.limits.max_plist_depth} levels; the other values were read.")
        if walk.too_long:
            output.warnings.append(
                f"Skipped {walk.too_long} branches under a key path longer than "
                f"{context.limits.max_text_chars} characters; the other values were read.")
        if walk.non_text_keys:
            output.warnings.append("Some dictionary keys were not text and were converted to "
                                   "text; such keys can collide.")
        if output.warnings:
            output.status = "partial"
        output.stats = {"leaf_values": len(output.artifacts),
                        "nodes_visited": context.limits.max_plist_nodes - walk.remaining,
                        "output_bytes": context.limits.max_output_bytes - walk.output_remaining}
        return output

    @staticmethod
    def _count_node(context: EngineContext, walk: _Walk) -> None:
        """Every node reached counts against the limit, containers and skipped branches
        included, so a structure referenced many times (a DAG in a binary plist) stays bounded.
        The deadline and cancellation are checked here too, once per node."""
        reason = context.stop_reason()
        if reason is not None:
            message = "Time limit reached" if reason == "limit.time" else "Run cancelled"
            raise _Limit(f"{message}; rest skipped.")
        if walk.remaining <= 0:
            raise _Limit(f"Node limit {context.limits.max_plist_nodes} reached; rest skipped.")
        walk.remaining -= 1

    def _walk(self, value: object, path: list[str | int], path_chars: int, depth: int,
              context: EngineContext, output: EngineOutput, walk: _Walk) -> None:
        self._count_node(context, walk)
        if isinstance(value, dict):
            for part, child in self._entries(value, context, walk):
                self._branch(child, path, path_chars, part, depth, context, output, walk)
            return
        if isinstance(value, list):
            for index, item in enumerate(value):
                self._branch(item, path, path_chars, index, depth, context, output, walk)
            return
        self._leaf(value, path, context, output, walk)

    @staticmethod
    def _entries(value: dict, context: EngineContext,
                 walk: _Walk) -> list[tuple[str | None, object]]:
        """A dictionary's entries in key order, each with its key as text. Keys whose text cannot
        fit in max_text_chars (text None) come last and are never compared. The entries are built
        once per dictionary: a binary plist can reference one dictionary many times, and sorting
        long keys again on every visit would take time out of proportion to the file (keys of
        two-byte characters are compared one character at a time). A long text is the key itself
        or the shared text of a bytes key, so this keeps no copy of one."""
        known = walk.entries.get(id(value))
        if known is not None:
            return known
        limit = context.limits.max_text_chars
        fitting: list[tuple[str, object]] = []
        too_long: list[tuple[str | None, object]] = []
        for key, child in value.items():
            text = _key_text(key, limit, walk)
            if text is None:
                too_long.append((None, child))
            else:
                fitting.append((text, child))
        fitting.sort(key=lambda entry: entry[0])
        walk.entries[id(value)] = entries = [*fitting, *too_long]
        return entries

    def _branch(self, value: object, path: list[str | int], path_chars: int,
                part: str | int | None, depth: int, context: EngineContext, output: EngineOutput,
                walk: _Walk) -> None:
        """Enter one child. A branch nested too deep, or whose key path would be longer than
        max_text_chars, is skipped before its key path is built; it counts as one node and its
        siblings are still read. Keys come from the evidence, and a binary plist can repeat one
        long key at every level, which would otherwise make the key path of one value huge."""
        too_deep = depth + 1 > context.limits.max_plist_depth
        chars = path_chars + 1 + len(str(part)) if part is not None else 0  # displayed length
        if too_deep or part is None or chars > context.limits.max_text_chars:
            self._count_node(context, walk)
            if too_deep:
                walk.too_deep += 1
            else:
                walk.too_long += 1
            return
        self._walk(value, path + [part], chars, depth + 1, context, output, walk)

    def _leaf(self, value: object, path: list[str | int], context: EngineContext,
              output: EngineOutput, walk: _Walk) -> None:
        key_path = _display(path)
        limit = context.limits.max_text_chars
        provenance = Provenance(context.evidence_id, context.evidence_sha256,
                                self.manifest.engine_id, self.manifest.version,
                                {"key_path": list(path)})
        artifact_id = stable_id(context.evidence_sha256, self.manifest.engine_id, list(path))
        truncated = False
        if isinstance(value, datetime):
            stored, value_type = value.isoformat(), "date"
        elif isinstance(value, bytes):
            truncated = len(value) > limit  # bytes kept, not base64 characters, as for SQLite
            stored, value_type = base64.b64encode(value[:limit]).decode("ascii"), "data_base64"
        elif isinstance(value, plistlib.UID):
            stored, value_type = value.data, "uid"
        elif isinstance(value, bool):
            stored, value_type = value, "boolean"
        elif isinstance(value, int):
            stored, value_type = value, "integer"
        elif isinstance(value, float):
            finite = math.isfinite(value)
            stored, value_type = (value, "real") if finite else (repr(value), "real_non_finite")
        else:
            stored, value_type = str(value), "string"
            truncated = len(stored) > limit
            stored = stored[:limit]
        artifact = Artifact(artifact_id, "plist_value",
                            {"key_path": key_path, "type": value_type, "value": stored}, provenance)
        warnings = [f"{key_path}: value truncated."] if truncated else []
        event = None
        if isinstance(value, datetime):
            timestamp = to_utc_iso(value)
            if timestamp is None:
                warnings.append(f"{key_path}: date outside the plausible range.")
            event = TimelineEvent(
                stable_id(artifact_id, "date"), timestamp,
                {"key_path": key_path, "raw": value.isoformat(),
                 "assumption": "naive plist date interpreted as UTC"},
                f"Date value at {key_path}", artifact_id, provenance)
        # Everything this value adds to the result counts, key paths included: keys come from
        # the evidence and a small file can repeat long ones many times.
        cost = stored_size(artifact) + sum(map(stored_size, warnings)) \
            + (stored_size(event) if event else 0)
        if cost > walk.output_remaining:
            raise _Limit(f"Output limit of {context.limits.max_output_bytes} bytes reached; "
                         "rest skipped.")
        walk.output_remaining -= cost
        output.artifacts.append(artifact)
        output.warnings.extend(warnings)
        if event:
            output.timeline.append(event)
