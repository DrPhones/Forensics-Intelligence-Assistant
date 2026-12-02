"""Run the registered engines over each working copy and store the results with custody events."""

from __future__ import annotations

import hashlib
import time
from collections.abc import Mapping
from dataclasses import asdict
from datetime import date

from . import custody
from .case import load_case, verified_case
from .engines import engines_for
from .engines.base import (PROTOCOL_V2, RESULT_SCHEMAS, Diagnostic, Engine, EngineContext,
                           Limits)
from .engines.external import ToolInstall
from .evidence import check_working_copy, load_registry
from .model import ENGINE_STATUSES, EngineOutput, FIAError, utc_now
from .storage import JSON_LIMIT, CaseLayout, CaseLock, encode_json, write_bytes_atomic

RESULT_LIMIT = JSON_LIMIT  # report and verify read results back with this limit


def result_path(layout: CaseLayout, evidence_id: str, engine_id: str):
    return layout.results_dir / evidence_id / f"{engine_id}.json"


def _error_result(header: dict, code: str, warning: str) -> tuple[dict, bytes]:
    result = {**header, "finished_at": utc_now(), "status": "error", "stats": {},
              "warnings": [warning], "artifacts": [], "timeline": []}
    if header["schema"] == RESULT_SCHEMAS[PROTOCOL_V2]:
        result["diagnostics"] = [Diagnostic(code, "error", warning).to_dict()]
    return result, encode_json(result)


def _check_v2_output(output: EngineOutput) -> None:
    """Protocol v2 rules the runner enforces rather than trusts."""
    if not isinstance(output.warnings, list) \
            or not all(isinstance(item, str) for item in output.warnings):
        raise ValueError("warnings is not a list of text")
    if not isinstance(output.diagnostics, list) \
            or not all(isinstance(item, Diagnostic) for item in output.diagnostics):
        raise ValueError("a diagnostic is not a Diagnostic")
    serious = [item for item in output.diagnostics if item.severity != "info"]
    if output.status == "ok" and serious:
        raise ValueError("status ok with a warning or error diagnostic")
    if output.status != "ok" and not serious:
        raise ValueError(f"status {output.status} without a warning or error diagnostic")
    if output.status in ("unsupported", "error") and (output.artifacts or output.timeline):
        raise ValueError(f"status {output.status} with results")


def _run_engine(engine: Engine, context: EngineContext, header: dict) -> tuple[dict, bytes]:
    """Engine boundary. An exception, an unknown status, output that breaks the protocol or
    cannot be stored as JSON, or output larger than the result limit becomes an 'error' result
    with no artifacts, so one engine cannot stop the run. Only the exception type is kept: its
    message may quote evidence content or local paths."""
    manifest = engine.manifest
    if manifest.protocol not in RESULT_SCHEMAS:
        return _error_result(header, "engine.unsupported_protocol",
                             "Engine declares an unsupported protocol; it was not run.")
    v2 = manifest.protocol == PROTOCOL_V2
    started = time.monotonic()
    try:
        output = engine.run(context)
    except Exception as error:
        return _error_result(header, "engine.exception",
                             f"Engine raised {type(error).__name__}; no results were kept.")
    try:
        if output.status not in ENGINE_STATUSES:
            raise ValueError("unknown engine status")
        warnings = output.warnings
        if v2:
            _check_v2_output(output)
            stopped = {item.code for item in output.diagnostics} & {"limit.time",
                                                                      "engine.cancelled"}
            if stopped and manifest.resources.partial_results == "discard":
                code = sorted(stopped)[0]
                return _error_result(header, code, f"{code}: the engine stopped early and its "
                                     "policy discards partial results; no results were kept.")
            warnings = [f"{item.code}: {item.message}" for item in output.diagnostics
                        if item.severity != "info"] + warnings
        result = {**header, "finished_at": utc_now(),
                  "elapsed_seconds": round(time.monotonic() - started, 3),
                  "status": output.status, "stats": output.stats, "warnings": warnings,
                  "artifacts": [artifact.to_dict() for artifact in output.artifacts],
                  "timeline": [event.to_dict() for event in output.timeline]}
        if v2:
            result["diagnostics"] = [item.to_dict() for item in output.diagnostics]
        data = encode_json(result)
    except Exception as error:
        return _error_result(header, "engine.invalid_output",
                             f"Engine output breaks the protocol or could not be stored "
                             f"({type(error).__name__}); no results were kept.")
    if len(data) > RESULT_LIMIT:
        return _error_result(header, "engine.output_too_large",
                             f"Engine output exceeds the {RESULT_LIMIT}-byte result limit; no "
                             "results were kept. Lower the engine limits.")
    return result, data


def _timeout(engine: Engine, limits: Limits) -> float:
    manifest = engine.manifest
    if manifest.protocol == PROTOCOL_V2:
        return min(limits.max_seconds, manifest.resources.timeout_seconds)
    return limits.max_seconds


def analyze_case(case_dir, today: date | None = None, limits: Limits = Limits(),
                 tools: Mapping[str, ToolInstall] | None = None) -> list[dict]:
    """Run every registered engine on every evidence item. An adapter runs only when the tool
    it needs is in ``tools`` (the examiner's --tools file)."""
    tools = dict(tools or {})
    layout, _ = load_case(case_dir)
    summaries = []
    with CaseLock(layout):
        case = verified_case(layout)
        items = load_registry(layout)
        if not items:
            raise FIAError("No evidence registered in this case")
        for item in items:
            case.authorization.check(item["type"], today or date.today())
        for item in items:
            for engine in engines_for(item["type"]):
                if getattr(engine, "tool", None) is not None and engine.tool not in tools:
                    continue
                engine_id = engine.manifest.engine_id
                path = result_path(layout, item["evidence_id"], engine_id)
                relative = layout.relative(path)
                check_working_copy(layout, item, case.examiner, "before " + engine_id)
                context = EngineContext(item["evidence_id"], item["original"]["sha256"],
                                        layout.resolve(item["working_copy"]), limits,
                                        deadline=time.monotonic() + _timeout(engine, limits),
                                        tools=tools)
                schema = RESULT_SCHEMAS.get(engine.manifest.protocol, RESULT_SCHEMAS[PROTOCOL_V2])
                header = {"schema": schema, "evidence_id": item["evidence_id"],
                          "evidence_sha256": item["original"]["sha256"],
                          "engine": engine.manifest.to_dict(), "started_at": utc_now(),
                          "limits": asdict(limits)}
                result, data = _run_engine(engine, context, header)
                check_working_copy(layout, item, case.examiner, "after " + engine_id)
                path.parent.mkdir(exist_ok=True)
                write_bytes_atomic(path, data)
                summary = {"evidence_id": item["evidence_id"], "engine_id": engine_id,
                           "status": result["status"], "artifacts": len(result["artifacts"]),
                           "timeline": len(result["timeline"]),
                           "warnings": len(result["warnings"])}
                custody.append_event(layout.custody_file, "analysis.completed", case.examiner, {
                    **summary, "engine_version": engine.manifest.version,
                    "result_file": relative,
                    "result_sha256": hashlib.sha256(data).hexdigest(),
                    "working_copy_verified": True})
                summaries.append(summary)
    return summaries
