"""Domain records shared by the workflow, engines and reports."""

from __future__ import annotations

import hashlib
import json
import unicodedata
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timezone
from typing import Any

CASE_SCHEMA = "fia.case/1"
EVIDENCE_SCHEMA = "fia.evidence-registry/1"
RESULT_SCHEMA = "fia.engine-result/1"
REPORT_SCHEMA = "fia.report/1"
EVIDENCE_TYPES = ("sqlite", "plist")
# Layers of derived data, kept distinct end to end. Phase Zero produces only "extracted".
CLASSIFICATIONS = ("extracted", "transformed", "analytical", "ai_inference", "hypothesis",
                   "examiner_approved")
ENGINE_STATUSES = ("ok", "partial", "unsupported", "error")
MAX_LABEL = 200
# Embedding, override and isolate controls can make a label display differently from what it
# stores (the "Trojan Source" problem). Marks such as ZWNJ, used in Arabic and Persian text, stay.
BIDI_CONTROLS = frozenset("\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069")


class FIAError(Exception):
    """An expected failure (bad input, refused operation, integrity problem)."""


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def canonical_json(value: Any) -> bytes:
    """Stable encoding used for every hash over structured data."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                      allow_nan=False).encode("utf-8")


def stable_id(*parts: Any) -> str:
    return hashlib.sha256(canonical_json(list(parts))).hexdigest()[:32]


def clean_label(name: str, value: str) -> str:
    value = value.strip()
    if (not value or len(value) > MAX_LABEL
            or any(c in BIDI_CONTROLS or unicodedata.category(c) in ("Cc", "Zl", "Zp")
                   for c in value)):
        raise FIAError(f"{name} must be 1-{MAX_LABEL} printable characters, without control "
                       "or text-direction override characters")
    return value


@dataclass(frozen=True)
class Authorization:
    """The legal basis recorded for a case; checked before evidence is added or analysed."""

    reference: str
    scope: tuple[str, ...]
    valid_until: date

    @classmethod
    def create(cls, reference: str, scope: list[str], valid_until: str) -> Authorization:
        return cls._build(clean_label("Authorization reference", reference), scope, valid_until)

    @classmethod
    def from_stored(cls, data: dict) -> Authorization:
        """Read a recorded authorization. Label rules apply when a case is created; the stored
        record is bound to the custody log by its hash, so stricter rules added later must not
        make an existing case unreadable."""
        reference = data["reference"]
        if not isinstance(reference, str) or not reference.strip():
            raise FIAError("Recorded authorization reference is empty")
        return cls._build(reference, data["scope"], data["valid_until"])

    @classmethod
    def _build(cls, reference: str, scope: list[str], valid_until: str) -> Authorization:
        scope_t = tuple(dict.fromkeys(s.strip() for s in scope if s.strip()))
        if not scope_t or not set(scope_t) <= set(EVIDENCE_TYPES):
            raise FIAError(f"Authorization scope must be a subset of {list(EVIDENCE_TYPES)}")
        try:
            until = date.fromisoformat(valid_until)
        except ValueError as error:
            raise FIAError("valid_until must be a YYYY-MM-DD date") from error
        return cls(reference, scope_t, until)

    def check(self, evidence_type: str, today: date) -> None:
        if today > self.valid_until:
            raise FIAError(f"Authorization {self.reference} expired on {self.valid_until}")
        if evidence_type not in self.scope:
            raise FIAError(f"Evidence type '{evidence_type}' is outside the authorization "
                           f"scope {list(self.scope)}")

    def to_dict(self) -> dict:
        return {"reference": self.reference, "scope": list(self.scope),
                "valid_until": self.valid_until.isoformat()}


@dataclass(frozen=True)
class Case:
    case_id: str
    title: str
    examiner: str
    created_at: str
    authorization: Authorization

    def to_dict(self) -> dict:
        return {"schema": CASE_SCHEMA, "case_id": self.case_id, "title": self.title,
                "examiner": self.examiner, "created_at": self.created_at,
                "authorization": self.authorization.to_dict()}

    @classmethod
    def from_dict(cls, data: dict) -> Case:
        try:
            if data["schema"] != CASE_SCHEMA:
                raise FIAError(f"Unsupported case schema: {data['schema']!r}")
            return cls(str(data["case_id"]), str(data["title"]), str(data["examiner"]),
                       str(data["created_at"]), Authorization.from_stored(data["authorization"]))
        except (KeyError, TypeError, AttributeError) as error:
            raise FIAError("case.json is missing required fields") from error


@dataclass(frozen=True)
class Provenance:
    """Where a result came from, down to the table row or key path in the working copy."""

    evidence_id: str
    evidence_sha256: str
    engine_id: str
    engine_version: str
    locator: dict


@dataclass(frozen=True)
class Artifact:
    artifact_id: str
    kind: str
    data: dict
    provenance: Provenance
    # Engines only extract. Interpretation, inference and examiner findings are later layers.
    classification: str = "extracted"

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass(frozen=True)
class TimelineEvent:
    event_id: str
    timestamp_utc: str | None
    original: dict
    description: str
    artifact_id: str
    provenance: Provenance

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class EngineOutput:
    status: str  # one of ENGINE_STATUSES
    artifacts: list[Artifact] = field(default_factory=list)
    timeline: list[TimelineEvent] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    stats: dict = field(default_factory=dict)
    # Protocol v2: structured diagnostics (fia.engines.base.Diagnostic). v1 engines leave it empty.
    diagnostics: list = field(default_factory=list)
