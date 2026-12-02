"""Engine protocol v2: manifest rules, diagnostics, the policies the runner enforces, and
compatibility with v1 engines and with cases written before v2. All evidence is synthetic."""

from __future__ import annotations

import hashlib
import json
import threading
import time
from dataclasses import replace
from types import SimpleNamespace
from unittest import mock

from fia_helpers import TODAY, CaseTestCase
from test_fia_regressions import rechain

from fia import custody
from fia.analysis import analyze_case, result_path
from fia.engines import REGISTRY
from fia.engines.base import (PROTOCOL_V1, Compatibility, Diagnostic, EngineContext,
                              EngineManifestV2, Limits, ResourcePolicy)
from fia.evidence import add_evidence
from fia.model import Artifact, EngineOutput, FIAError, Provenance, stable_id
from fia.report import build_report
from fia.storage import CaseLayout, encode_json
from fia.verify import verify_case

def report_json(case_dir) -> dict:
    return json.loads(build_report(case_dir)["json"].read_text(encoding="utf-8"))


# FIA's own engines; adapters (engines with a 'tool') run only when their tool is configured.
OWN_ENGINES = [engine for engine in REGISTRY if getattr(engine, "tool", None) is None]

RESOURCES = ResourcePolicy(limits_used=("max_rows", "max_seconds"), timeout_seconds=60,
                           cancellation="cooperative", partial_results="keep")


def manifest(**changes) -> EngineManifestV2:
    fields = {"engine_id": "test.v2_probe", "name": "Probe", "version": "1.0.0",
              "parser_version": "probe/1", "evidence_types": ("sqlite",),
              "input_schema": "fia.input.sqlite/1", "capabilities": ("probe_row",),
              "resources": RESOURCES, "license": "Apache-2.0", "limitations": ("Test engine.",),
              "compatibility": Compatibility(tested_with=("probe/1",))}
    return EngineManifestV2(**{**fields, **changes})


class ProbeEngine:
    """A v2 engine whose run is the function each test passes in."""

    def __init__(self, behaviour, **manifest_changes) -> None:
        self.manifest = manifest(**manifest_changes)
        self.behaviour = behaviour
        self.contexts: list[EngineContext] = []

    def artifact(self, context: EngineContext, index: int) -> Artifact:
        provenance = Provenance(context.evidence_id, context.evidence_sha256,
                                self.manifest.engine_id, self.manifest.version, {"row": index})
        return Artifact(stable_id(context.evidence_sha256, self.manifest.engine_id, index),
                        "probe_row", {"index": index}, provenance)

    def run(self, context: EngineContext) -> EngineOutput:
        self.contexts.append(context)
        return self.behaviour(self, context)


def until_stopped(engine: ProbeEngine, context: EngineContext) -> EngineOutput:
    """Produce rows until the runner's deadline or cancellation says stop."""
    artifacts = []
    while (reason := context.stop_reason()) is None:
        artifacts.append(engine.artifact(context, len(artifacts)))
        time.sleep(0.001)
    return EngineOutput("partial", artifacts,
                        diagnostics=[Diagnostic(reason, "warning", "Stopped early.")])


class ManifestAndDiagnosticTest(CaseTestCase):
    def test_invalid_manifests_are_refused(self) -> None:
        for changes in ({"input_schema": "sqlite"}, {"capabilities": ()}, {"limitations": ()},
                        {"validation_status": "trusted"}, {"protocol": PROTOCOL_V1},
                        {"compatibility": Compatibility(protocols=(PROTOCOL_V1,))},
                        {"output_schema": "fia.engine-result/1"}, {"engine_id": "Bad Id"}):
            with self.subTest(changes), self.assertRaises(FIAError):
                manifest(**changes)

    def test_invalid_resource_policies_are_refused(self) -> None:
        for changes in ({"limits_used": ("max_rows",)},
                        {"limits_used": ("max_ram", "max_seconds")}, {"timeout_seconds": 0},
                        {"timeout_seconds": True}, {"timeout_seconds": float("inf")},
                        {"timeout_seconds": float("nan")}, {"cancellation": "ignore"},
                        {"partial_results": "maybe"}):
            with self.subTest(changes), self.assertRaises(FIAError):
                replace(RESOURCES, **changes)

    def test_invalid_diagnostics_are_refused(self) -> None:
        for args in (("made.up", "warning", "x"), ("limit.rows", "fatal", "x"),
                     ("limit.rows", "warning", "x" * 501), ("limit.rows", "warning", None)):
            with self.subTest(args[:2]), self.assertRaises(FIAError):
                Diagnostic(*args)

    def test_manifest_stores_every_v2_field(self) -> None:
        stored = manifest().to_dict()
        for key in ("input_schema", "output_schema", "capabilities", "compatibility",
                    "resources", "upstream", "parser_version", "validation_status", "license",
                    "limitations", "protocol"):
            self.assertIn(key, stored)
        self.assertEqual(stored["output_schema"], "fia.engine-result/2")
        self.assertEqual(stored["resources"]["partial_results"], "keep")
        encode_json(stored)  # storable exactly as a result file holds it


class RunnerTest(CaseTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.entry = add_evidence(self.case_dir, self.sources["sqlite"], today=TODAY)
        self.layout = CaseLayout(self.case_dir.resolve())

    def analyze(self, engine, limits: Limits = Limits()) -> dict:
        with mock.patch("fia.analysis.engines_for", lambda kind: [engine]):
            analyze_case(self.case_dir, today=TODAY, limits=limits)
        path = result_path(self.layout, self.entry["evidence_id"], engine.manifest.engine_id)
        return json.loads(path.read_text(encoding="utf-8"))

    @staticmethod
    def codes(result: dict) -> list[str]:
        return [item["code"] for item in result["diagnostics"]]

    def test_ok_result_uses_schema_2_and_passes_report_and_verify(self) -> None:
        engine = ProbeEngine(lambda self, ctx: EngineOutput("ok", [self.artifact(ctx, 1)]))
        result = self.analyze(engine)
        self.assertEqual(result["schema"], "fia.engine-result/2")
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["diagnostics"], [])
        self.assertEqual(result["engine"]["parser_version"], "probe/1")
        self.assertIsInstance(result["elapsed_seconds"], float)
        self.assertEqual(report_json(self.case_dir)["engine_runs"][0]["diagnostics"], [])
        self.assertTrue(verify_case(self.case_dir)["verified"])

    def test_partial_result_keeps_its_diagnostics_and_lists_them_as_warnings(self) -> None:
        engine = ProbeEngine(lambda self, ctx: EngineOutput(
            "partial", [self.artifact(ctx, 1)], warnings=["extra note"],
            diagnostics=[Diagnostic("limit.rows", "warning", "Stopped at 1 row."),
                         Diagnostic("value.missing", "info", "One optional column absent.")]))
        result = self.analyze(engine)
        self.assertEqual(result["status"], "partial")
        self.assertEqual(self.codes(result), ["limit.rows", "value.missing"])
        self.assertEqual(result["warnings"], ["limit.rows: Stopped at 1 row.", "extra note"])
        self.assertEqual(len(result["artifacts"]), 1)

    def test_output_that_breaks_the_protocol_becomes_an_error_without_results(self) -> None:
        cases = {
            "ok with a warning": lambda self, ctx: EngineOutput(
                "ok", [self.artifact(ctx, 1)],
                diagnostics=[Diagnostic("limit.rows", "warning", "x")]),
            "partial without a diagnostic": lambda self, ctx: EngineOutput(
                "partial", [self.artifact(ctx, 1)]),
            "partial with only info": lambda self, ctx: EngineOutput(
                "partial", [self.artifact(ctx, 1)],
                diagnostics=[Diagnostic("value.missing", "info", "x")]),
            "error with results": lambda self, ctx: EngineOutput(
                "error", [self.artifact(ctx, 1)],
                diagnostics=[Diagnostic("input.corrupt", "error", "x")]),
            "a code as plain text": lambda self, ctx: EngineOutput(
                "partial", diagnostics=["limit.rows"]),
            "a look-alike with an unregistered code": lambda self, ctx: EngineOutput(
                "partial", diagnostics=[SimpleNamespace(
                    code="made.up", severity="warning", message="x",
                    to_dict=lambda: {"code": "made.up", "severity": "warning", "message": "x"})]),
            "not an EngineOutput": lambda self, ctx: {"status": "ok"},
            "warnings as one string": lambda self, ctx: EngineOutput(
                "partial", warnings="note",
                diagnostics=[Diagnostic("limit.rows", "warning", "x")]),
        }
        for name, behaviour in cases.items():
            with self.subTest(name):
                result = self.analyze(ProbeEngine(behaviour))
                self.assertEqual(result["status"], "error")
                self.assertEqual(self.codes(result), ["engine.invalid_output"])
                self.assertEqual(result["artifacts"], [])

    def test_exception_is_a_coded_error_that_does_not_keep_its_message(self) -> None:
        def explode(engine, context):
            raise RuntimeError("synthetic evidence text")
        result = self.analyze(ProbeEngine(explode))
        self.assertEqual(self.codes(result), ["engine.exception"])
        self.assertNotIn("synthetic evidence text", json.dumps(result))

    def test_timeout_keeps_partial_results_when_the_policy_says_keep(self) -> None:
        result = self.analyze(ProbeEngine(until_stopped), Limits(max_seconds=0.05))
        self.assertEqual(result["status"], "partial")
        self.assertEqual(self.codes(result), ["limit.time"])
        self.assertGreater(len(result["artifacts"]), 0)

    def test_timeout_discards_partial_results_when_the_policy_says_discard(self) -> None:
        engine = ProbeEngine(until_stopped,
                             resources=replace(RESOURCES, partial_results="discard"))
        result = self.analyze(engine, Limits(max_seconds=0.05))
        self.assertEqual(result["status"], "error")
        self.assertEqual(self.codes(result), ["limit.time"])
        self.assertEqual(result["artifacts"], [])

    def test_the_smaller_of_engine_timeout_and_run_limit_applies(self) -> None:
        for engine_timeout, run_limit, expected in ((2, 100, 2), (100, 3, 3)):
            with self.subTest(engine=engine_timeout, run=run_limit):
                engine = ProbeEngine(lambda self, ctx: EngineOutput("ok"),
                                     resources=replace(RESOURCES, timeout_seconds=engine_timeout))
                before = time.monotonic()
                self.analyze(engine, Limits(max_seconds=run_limit))
                budget = engine.contexts[0].deadline - before
                self.assertGreater(budget, expected - 1)
                self.assertLessEqual(budget, expected + 0.5)

    def test_cancellation_takes_precedence_and_stops_a_cooperative_engine(self) -> None:
        cancel = threading.Event()
        context = EngineContext("E", "0" * 64, self.case_dir, Limits(),
                                deadline=time.monotonic() - 1, cancel=cancel)
        self.assertEqual(context.stop_reason(), "limit.time")
        cancel.set()
        self.assertEqual(context.stop_reason(), "engine.cancelled")
        self.assertIsNone(EngineContext("E", "0" * 64, self.case_dir, Limits()).stop_reason())
        output = until_stopped(ProbeEngine(None), context)
        self.assertEqual(output.diagnostics[0].code, "engine.cancelled")

    def test_unknown_protocol_is_refused_before_the_engine_runs(self) -> None:
        ran = []
        future = SimpleNamespace(
            manifest=SimpleNamespace(protocol="fia.engine/9", engine_id="test.future",
                                     version="9.0.0", evidence_types=("sqlite",),
                                     to_dict=lambda: {"engine_id": "test.future"}),
            run=lambda context: ran.append(context))
        result = self.analyze(future)
        self.assertEqual(self.codes(result), ["engine.unsupported_protocol"])
        self.assertEqual(ran, [])


class V1CompatibilityTest(CaseTestCase):
    def setUp(self) -> None:
        super().setUp()
        for source in self.sources.values():
            add_evidence(self.case_dir, source, today=TODAY)
        analyze_case(self.case_dir, today=TODAY)
        self.layout = CaseLayout(self.case_dir.resolve())

    def test_own_engines_stay_on_v1_and_unconfigured_adapters_do_not_run(self) -> None:
        for engine in OWN_ENGINES:
            self.assertEqual(engine.manifest.protocol, PROTOCOL_V1)
        paths = sorted(self.layout.results_dir.rglob("*.json"))
        self.assertEqual(len(paths), len(OWN_ENGINES))  # no adapter runs without --tools
        for path in paths:
            result = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(result["schema"], "fia.engine-result/1")
            self.assertNotIn("diagnostics", result)

    def test_case_with_results_written_before_v2_still_reports_and_verifies(self) -> None:
        """Rewrite each result as Genesis wrote it (no elapsed time, no time limit) and re-chain
        the custody log to match, then report and verify the case."""
        events = custody.read_events(self.layout.custody_file)
        for event in events:
            if event["action"] != "analysis.completed":
                continue
            path = self.layout.resolve(event["details"]["result_file"])
            result = json.loads(path.read_text(encoding="utf-8"))
            del result["elapsed_seconds"], result["limits"]["max_seconds"]
            data = encode_json(result)
            path.write_bytes(data)
            event["details"]["result_sha256"] = hashlib.sha256(data).hexdigest()
        rechain(events)
        self.layout.custody_file.write_text(
            "".join(json.dumps(event, sort_keys=True) + "\n" for event in events),
            encoding="utf-8")
        report = report_json(self.case_dir)
        self.assertEqual([run["diagnostics"] for run in report["engine_runs"]],
                         [[]] * len(OWN_ENGINES))
        verification = verify_case(self.case_dir)
        self.assertTrue(verification["verified"], verification["checks"])
