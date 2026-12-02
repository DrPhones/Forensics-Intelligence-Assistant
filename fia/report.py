"""Build the JSON report (the record) and a static HTML rendering of it."""

from __future__ import annotations

import hashlib
import json
from html import escape
from pathlib import Path

from . import __version__, custody
from .case import load_case, verified_case
from .evidence import check_working_copy, load_registry
from .hashing import sha256_file
from .model import REPORT_SCHEMA, FIAError, utc_now
from .storage import (CaseLayout, CaseLock, parse_json, read_bytes, write_bytes_atomic,
                      write_json_atomic)

CSP = "default-src 'none'; style-src 'unsafe-inline'; img-src 'none'; base-uri 'none'; form-action 'none'"
NOTICE = ("This report lists extracted data with its provenance. It contains no interpretation, "
          "inference or finding; those require an examiner's review.")


def latest_events(events: list[dict], action: str, key: str) -> dict[str, dict]:
    latest: dict[str, dict] = {}
    for event in events:
        if event.get("action") == action:
            latest[event["details"][key]] = event
    return latest


def read_recorded_json(path: Path, expected_sha256: str, name: str) -> object:
    """The JSON in a file whose SHA-256 must equal its custody record. The file is hashed while
    streaming first, so a replaced file is refused without being loaded. Then it is read at the
    size just hashed, which can exceed the single-file limit (a report combines every result),
    and those bytes are hashed again, so the bytes parsed are the bytes checked."""
    try:
        actual, size = sha256_file(path)
        if actual == expected_sha256:
            data = read_bytes(path, size)
            if hashlib.sha256(data).hexdigest() == expected_sha256:
                return parse_json(data, name)
    except OSError as error:
        raise FIAError(f"{name} cannot be read ({type(error).__name__})") from error
    raise FIAError(f"{name} does not match its custody record")


def load_verified_results(layout: CaseLayout, events: list[dict]) -> list[dict]:
    """Load each latest result file and refuse any whose bytes differ from the custody record."""
    return [read_recorded_json(layout.resolve(relative), event["details"]["result_sha256"],
                               f"Result file {relative}")
            for relative, event in sorted(latest_events(events, "analysis.completed",
                                                        "result_file").items())]


def build_report(case_dir) -> dict:
    layout, _ = load_case(case_dir)
    with CaseLock(layout):
        case = verified_case(layout)
        items = load_registry(layout)
        for item in items:
            check_working_copy(layout, item, case.examiner, "report")
        events = custody.read_events(layout.custody_file)
        results = load_verified_results(layout, events)
        if not results:
            raise FIAError("No analysis results to report; run 'analyze' first")
        timeline = [event for result in results for event in result["timeline"]]
        timeline.sort(key=lambda event: (event["timestamp_utc"] is None,
                                         event["timestamp_utc"] or "", event["event_id"]))
        report = {
            "schema": REPORT_SCHEMA,
            "generated_at": utc_now(),
            "tool": {"name": "FIA", "version": __version__},
            "notice": NOTICE,
            "case": case.to_dict(),
            "evidence": [{"evidence_id": item["evidence_id"], "type": item["type"],
                          "original_name": item["original"]["name"],
                          "sha256": item["original"]["sha256"],
                          "size_bytes": item["original"]["size_bytes"],
                          "acquired_at": item["acquired_at"], "notes": item["notes"]}
                         for item in items],
            "engine_runs": [{"evidence_id": result["evidence_id"], "engine": result["engine"],
                             "status": result["status"], "warnings": result["warnings"],
                             "diagnostics": result.get("diagnostics", []),
                             "stats": result["stats"]} for result in results],
            "artifacts": [artifact for result in results for artifact in result["artifacts"]],
            "timeline": timeline,
            "integrity_events": [{"seq": event["seq"], "timestamp": event["timestamp"],
                                  "details": event["details"]}
                                 for event in events if event["action"] == "integrity.failed"],
            "custody": {"events": len(events), "head_hash": custody.head_hash(events)},
        }
        json_path = layout.reports_dir / "report.json"
        html_path = layout.reports_dir / "report.html"
        # Checked before anything is written: a link or junction must not redirect the write.
        json_file, html_file = layout.relative(json_path), layout.relative(html_path)
        json_bytes = write_json_atomic(json_path, report)
        html_bytes = render_html(report).encode("utf-8")
        write_bytes_atomic(html_path, html_bytes)
        custody.append_event(layout.custody_file, "report.generated", case.examiner, {
            "report_id": "report",
            "json_file": json_file,
            "json_sha256": hashlib.sha256(json_bytes).hexdigest(),
            "html_file": html_file,
            "html_sha256": hashlib.sha256(html_bytes).hexdigest(),
            "custody_head_at_generation": report["custody"]["head_hash"]})
    return {"json": json_path, "html": html_path}


def _cell(value: object) -> str:
    if isinstance(value, (dict, list)):
        value = json.dumps(value, ensure_ascii=False, sort_keys=True)
    return escape("" if value is None else str(value))


def _table(headers: list[str], rows: list[list[object]]) -> str:
    head = "".join(f"<th>{escape(h)}</th>" for h in headers)
    body = "".join("<tr>" + "".join(f"<td>{_cell(c)}</td>" for c in row) + "</tr>"
                   for row in rows)
    return f"<table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>"


def render_html(report: dict) -> str:
    case = report["case"]
    auth = case["authorization"]
    sections = [
        f"<h1>FIA report: {_cell(case['case_id'])}</h1>",
        f"<p class=notice>{_cell(report['notice'])}</p>",
        _table(["Title", "Examiner", "Authorization", "Scope", "Valid until", "Generated (UTC)",
                "Tool"],
               [[case["title"], case["examiner"], auth["reference"], auth["scope"],
                 auth["valid_until"], report["generated_at"],
                 f"{report['tool']['name']} {report['tool']['version']}"]]),
        "<h2>Evidence</h2>",
        _table(["Evidence ID", "Original name", "Type", "SHA-256", "Bytes", "Acquired", "Notes"],
               [[e["evidence_id"], e["original_name"], e["type"], e["sha256"], e["size_bytes"],
                 e["acquired_at"], e["notes"]] for e in report["evidence"]]),
        "<h2>Engine runs</h2>",
        _table(["Evidence ID", "Engine", "Version", "Status", "Warnings", "Limitations"],
               [[r["evidence_id"], r["engine"]["engine_id"], r["engine"]["version"],
                 r["status"], r["warnings"], r["engine"]["limitations"]]
                for r in report["engine_runs"]]),
        "<h2>Timeline (UTC)</h2>",
        _table(["Timestamp", "Description", "Original value", "Source", "Artifact"],
               [[t["timestamp_utc"] or "unknown", t["description"], t["original"],
                 t["provenance"]["locator"], t["artifact_id"]] for t in report["timeline"]]),
        "<h2>Artifacts</h2>",
        _table(["Artifact", "Kind", "Classification", "Data", "Evidence", "Engine", "Location"],
               [[a["artifact_id"], a["kind"], a["classification"], a["data"],
                 a["provenance"]["evidence_id"], a["provenance"]["engine_id"],
                 a["provenance"]["locator"]] for a in report["artifacts"]]),
        "<h2>Integrity events</h2>",
        _table(["Seq", "Time (UTC)", "Details"],
               [[e["seq"], e["timestamp"], e["details"]] for e in report["integrity_events"]])
        if report["integrity_events"] else "<p>No integrity failures are recorded.</p>",
        "<h2>Chain of custody</h2>",
        f"<p>{report['custody']['events']} events; head hash "
        f"<code>{_cell(report['custody']['head_hash'])}</code> at generation.</p>",
    ]
    style = ("body{font-family:system-ui,sans-serif;margin:2rem;color:#111}"
             "table{border-collapse:collapse;width:100%;margin-bottom:1.5rem;font-size:.85rem}"
             "th,td{border:1px solid #bbb;padding:.3rem;text-align:left;vertical-align:top;"
             "word-break:break-word}th{background:#eee}.notice{border-left:4px solid #555;"
             "padding:.5rem;background:#f5f5f5}")
    return ("<!doctype html><html lang=en><head><meta charset=utf-8>"
            f'<meta http-equiv="Content-Security-Policy" content="{CSP}">'
            f"<title>FIA report {_cell(case['case_id'])}</title><style>{style}</style></head>"
            f"<body>{''.join(sections)}</body></html>\n")
