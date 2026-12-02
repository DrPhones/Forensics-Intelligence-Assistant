"""Static engine registry. Adding an engine is a reviewed code change, never a runtime option."""

from __future__ import annotations

from .base import Engine
from .plist_generic import GenericPlistEngine
from .sqlite_messages import SyntheticMessagesEngine

REGISTRY: tuple[Engine, ...] = (SyntheticMessagesEngine(), GenericPlistEngine())


def engines_for(evidence_type: str) -> list[Engine]:
    return [engine for engine in REGISTRY if evidence_type in engine.manifest.evidence_types]
