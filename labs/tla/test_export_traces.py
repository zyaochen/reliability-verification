"""Unit tests for labs/tla/export_traces.py.

The heavy live TLC runs are already covered by test_tla.py::
TestTLCSuiteRegistryAndLiveVerify; here we lock down the exporter-side pure
logic (cfg constant parsing, state diffing, line-range annotation) and the
assembled bundle shape with a fake run_tlc module so the suite stays fast and
deterministic in CI.
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

TLA_DIR = Path(__file__).resolve().parent
if str(TLA_DIR) not in sys.path:
    sys.path.insert(0, str(TLA_DIR))

import export_traces
import run_tlc


class TestCfgConstantParsing(unittest.TestCase):
    def test_parses_bool_and_scalar_constants(self) -> None:
        cfg = TLA_DIR / "SimpleFailoverBuggy.cfg"
        constants = export_traces._parse_cfg_constants(cfg)
        # The guard flag must be present as a parsed boolean.
        self.assertIn("UseQuorumEpoch", constants)
        self.assertIs(constants["UseQuorumEpoch"], False)
        self.assertIsInstance(constants.get("MaxEpoch"), int)

    def test_constants_stop_at_invariants_section(self) -> None:
        cfg = TLA_DIR / "CIWorkflowBuggy.cfg"
        text = cfg.read_text(encoding="utf-8")
        self.assertIn("INVARIANTS", text)
        constants = export_traces._parse_cfg_constants(cfg)
        self.assertIn("EnforceSpecAndDSTGate", constants)
        self.assertIs(constants["EnforceSpecAndDSTGate"], False)
        self.assertIn("MaxVer", constants)
        self.assertIsInstance(constants["MaxVer"], int)


class TestStateAnnotateAndDiff(unittest.TestCase):
    def test_trace_annotation_extracts_line_range_and_diffs(self) -> None:
        states = [
            {
                "num": 1,
                "action": "Init",
                "location": None,
                "vars": {"role": {"n1": "Leader"}, "epoch": 1},
            },
            {
                "num": 2,
                "action": "HeartbeatStall",
                "location": "line 59, col 5 to line 62, col 100",
                "vars": {"role": {"n1": "Standby"}, "epoch": 1},
            },
        ]
        annotated = export_traces._annotate_trace(states)
        self.assertEqual(len(annotated), 2)
        self.assertIsNone(annotated[0]["line_start"])
        self.assertEqual(annotated[0]["diff"], [])
        self.assertEqual(annotated[1]["line_start"], 59)
        self.assertEqual(annotated[1]["line_end"], 62)
        self.assertEqual(
            annotated[1]["diff"],
            [{"after": {"n1": "Standby"}, "before": {"n1": "Leader"}, "var": "role"}],
        )


def _fake_result(
    *, passed: bool, violated_invariant: str | None, n_states: int
) -> run_tlc.TLCResult:
    states = [
        {
            "num": i + 1,
            "action": "Init" if i == 0 else f"Step{i}",
            "location": None if i == 0 else "line 10, col 1 to line 12, col 9",
            "vars": {"flag": i % 2 == 0, "epoch": i},
        }
        for i in range(n_states)
    ]
    return run_tlc.TLCResult(
        spec="Fake.tla",
        config="Fake.cfg",
        passed=passed,
        violated=not passed,
        violated_invariant=violated_invariant,
        states_generated=n_states * 7,
        distinct_states=n_states * 3,
        depth=n_states,
        states=states,
        returncode=0 if passed else 12,
        elapsed_s=0.01,
    )


def _fake_run_tlc_for(meta_entry: dict[str, Any]):
    def _run(
        spec: str,
        config: str,
        *,
        tla_dir: Path,
        java_bin: str,
        jar_path: Path,
    ) -> run_tlc.TLCResult:
        if config == meta_entry["safe_cfg"]:
            return _fake_result(passed=True, violated_invariant=None, n_states=4)
        if config == meta_entry["buggy_cfg"]:
            return _fake_result(
                passed=False,
                violated_invariant=meta_entry["invariant"],
                n_states=5,
            )
        raise AssertionError(f"Unexpected config {config}")

    return _run


class TestExportBundleAssembly(unittest.TestCase):
    def test_bundle_shape_and_per_model_fields(self) -> None:
        # Stub out external side effects (java lookup, jar fetch) and patch
        # run_tlc per meta entry so no real JVM/TLC work happens here.
        with (
            mock.patch.object(
                export_traces.run_tlc, "find_java", return_value="/fake/java"
            ),
            mock.patch.object(
                export_traces.run_tlc,
                "ensure_tla2tools_jar",
                return_value=(Path("/fake.jar"), "deadbeef"),
            ),
        ):
            # Patch run_tlc.run_tlc to dispatch by config suffix, matching
            # every meta entry's safe/buggy pair.
            def dispatch(
                spec: str, config: str, *, tla_dir: Path, java_bin: str, jar_path: Path
            ) -> run_tlc.TLCResult:
                entry = next(
                    m for m in export_traces.TLA_MODEL_META if m["spec"] == spec
                )
                return _fake_run_tlc_for(entry)(
                    spec, config, tla_dir=tla_dir, java_bin=java_bin, jar_path=jar_path
                )

            with mock.patch.object(
                export_traces.run_tlc, "run_tlc", side_effect=dispatch
            ):
                bundle = export_traces.build_traces_bundle(tla_dir=TLA_DIR)

        self.assertEqual(bundle["schema_version"], "1.0")
        tla = bundle["tla"]
        # 10 dual-config models, exactly one entry per spec.
        self.assertEqual(len(tla), 10)
        self.assertEqual(
            {m["id"] for m in export_traces.TLA_MODEL_META}, set(tla.keys())
        )

        for model_id, model in tla.items():
            meta = next(m for m in export_traces.TLA_MODEL_META if m["id"] == model_id)
            self.assertEqual(model["module"], meta["module"])
            self.assertEqual(model["invariant"], meta["invariant"])
            self.assertEqual(model["chapter"], meta["chapter"])
            self.assertTrue(model["title"])
            self.assertTrue(model["summary"])
            self.assertEqual(model["spec_file"], meta["spec"])
            self.assertTrue(model["source"])  # non-empty spec source lines
            self.assertTrue(model["source"][0].lstrip().startswith("----"))
            # Safe branch: passes, no violation, expected numeric fields.
            self.assertTrue(model["safe"]["passed"])
            self.assertFalse(model["safe"]["violated"])
            self.assertEqual(model["safe"]["config"], meta["safe_cfg"])
            self.assertIn("constants", model["safe"])
            self.assertGreater(model["safe"]["states_generated"], 0)
            self.assertGreater(model["safe"]["distinct_states"], 0)
            self.assertGreater(model["safe"]["depth"], 0)
            # Buggy branch: violation recorded + annotated trace present.
            self.assertFalse(model["buggy"]["passed"])
            self.assertTrue(model["buggy"]["violated"])
            self.assertEqual(model["buggy"]["violated_invariant"], meta["invariant"])
            self.assertEqual(model["buggy"]["config"], meta["buggy_cfg"])
            trace = model["buggy"]["trace"]
            self.assertGreaterEqual(len(trace), 3)
            self.assertEqual(trace[0]["num"], 1)
            self.assertEqual(trace[0]["diff"], [])
            # Every subsequent state carries vars/diff keys.
            for frame in trace[1:]:
                self.assertIn("vars", frame)
                self.assertIn("diff", frame)

    def test_bundle_deterministic_given_fixed_fake(self) -> None:
        with (
            mock.patch.object(
                export_traces.run_tlc, "find_java", return_value="/fake/java"
            ),
            mock.patch.object(
                export_traces.run_tlc,
                "ensure_tla2tools_jar",
                return_value=(Path("/fake.jar"), "deadbeef"),
            ),
        ):

            def dispatch(
                spec: str, config: str, *, tla_dir: Path, java_bin: str, jar_path: Path
            ) -> run_tlc.TLCResult:
                entry = next(
                    m for m in export_traces.TLA_MODEL_META if m["spec"] == spec
                )
                return _fake_run_tlc_for(entry)(
                    spec, config, tla_dir=tla_dir, java_bin=java_bin, jar_path=jar_path
                )

            with mock.patch.object(
                export_traces.run_tlc, "run_tlc", side_effect=dispatch
            ):
                a = export_traces.build_traces_bundle(tla_dir=TLA_DIR)
                b = export_traces.build_traces_bundle(tla_dir=TLA_DIR)
        sa = json_dumps(a)
        sb = json_dumps(b)
        self.assertEqual(sa, sb)


def json_dumps(obj: Any) -> str:
    import json

    return json.dumps(obj, indent=2, sort_keys=True, ensure_ascii=False)


if __name__ == "__main__":
    unittest.main()
