"""Run the registered engines over each working copy and store the results with custody events."""

from __future__ import annotations

import hashlib
from dataclasses import asdict
from datetime import date

from . import custody
from .case import load_case, verified_case
from .engines import engines_for
from .engines.base import Engine, EngineContext, Limits
from .evidence import check_working_copy, load_registry
from .model import ENGINE_STATUSES, RESULT_SCHEMA, FIAError, utc_now
from .storage import JSON_LIMIT, CaseLayout, CaseLock, encode_json, write_bytes_atomic

RESULT_LIMIT = JSON_LIMIT  # report and verify read results back with this limit


def result_path(layout: CaseLayout, evidence_id: str, engine_id: str):
    return layout.results_dir / evidence_id / f"{engine_id}.json"


def _error_result(header: dict, warning: str) -> tuple[dict, bytes]:
    result = {**header, "finished_at": utc_now(), "status": "error", "stats": {},
              "warnings": [warning], "artifacts": [], "timeline": []}
    return result, encode_json(result)


def _run_engine(engine: Engine, context: EngineContext, header: dict) -> tuple[dict, bytes]:
    """Engine boundary. An exception, an unknown status, output that cannot be stored as JSON,
    or output larger than the result limit becomes an 'error' result with no artifacts, so one
    engine cannot stop the run. Only the exception type is kept: its message may quote evidence
    content or local paths."""
    try:
        output = engine.run(context)
    except Exception as error:
        return _error_result(header, f"Engine raised {type(error).__name__}; no results were kept.")
    try:
        if output.status not in ENGINE_STATUSES:
            raise ValueError("unknown engine status")
        result = {**header, "finished_at": utc_now(), "status": output.status,
                  "stats": output.stats, "warnings": output.warnings,
                  "artifacts": [artifact.to_dict() for artifact in output.artifacts],
                  "timeline": [event.to_dict() for event in output.timeline]}
        data = encode_json(result)
    except Exception as error:
        return _error_result(header, f"Engine output could not be stored "
                                     f"({type(error).__name__}); no results were kept.")
    if len(data) > RESULT_LIMIT:
        return _error_result(header, f"Engine output exceeds the {RESULT_LIMIT}-byte result "
                                     "limit; no results were kept. Lower the engine limits.")
    return result, data


def analyze_case(case_dir, today: date | None = None, limits: Limits = Limits()) -> list[dict]:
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
                engine_id = engine.manifest.engine_id
                path = result_path(layout, item["evidence_id"], engine_id)
                relative = layout.relative(path)
                check_working_copy(layout, item, case.examiner, "before " + engine_id)
                context = EngineContext(item["evidence_id"], item["original"]["sha256"],
                                        layout.resolve(item["working_copy"]), limits)
                header = {"schema": RESULT_SCHEMA, "evidence_id": item["evidence_id"],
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
