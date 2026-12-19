"""Unit tests for tools/sim.py: python3 -m unittest discover -s tools -v"""

from __future__ import annotations

import json
import tempfile
import unittest
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from tools import sim
from tools import sketch_svg as sk


class TestDESKernel(unittest.TestCase):
    def test_engine_determinism_and_event_order(self) -> None:
        def run_once(seed: int) -> list[tuple[float, str, float]]:
            eng = sim.DESEngine(seed)
            log: list[tuple[float, str, float]] = []
            eng.schedule_at(2.0, lambda: log.append((eng.now, "b", eng.rand())))
            eng.schedule_at(1.0, lambda: log.append((eng.now, "a1", eng.exp(2.0))))
            eng.schedule_at(1.0, lambda: log.append((eng.now, "a2", eng.uniform(1, 5))))
            eng.schedule_in(
                3.5, lambda: log.append((eng.now, "c", float(eng.randint(0, 9))))
            )
            n = eng.run(until=5.0)
            self.assertEqual(n, 4)
            return log

        r1 = run_once(123)
        r2 = run_once(123)
        r3 = run_once(124)
        self.assertEqual(r1, r2)
        self.assertNotEqual(r1, r3)
        self.assertEqual([item[1] for item in r1], ["a1", "a2", "b", "c"])

    def test_percentile_and_mean_helpers(self) -> None:
        self.assertEqual(sim.percentile([], 99.0), 0.0)
        self.assertEqual(sim.percentile([7.5], 50.0), 7.5)
        self.assertAlmostEqual(sim.percentile([10.0, 20.0, 30.0, 40.0], 50.0), 25.0)
        self.assertAlmostEqual(sim.percentile([10.0, 20.0, 30.0, 40.0], 100.0), 40.0)
        self.assertEqual(sim.mean([]), 0.0)
        self.assertAlmostEqual(sim.mean([1.0, 2.0, 3.0]), 2.0)


class TestSimulators(unittest.TestCase):
    EXPECTED = frozenset(
        {
            "des_queue",
            "retry_storm",
            "conn_pool",
            "cache_stampede",
            "hpa_oscillation",
            "adaptive_limit",
            "cell_failover",
            "ai_training_ettr",
            "ai_inference_pd",
            "mini_chaos_dst",
            "agent_arbiter",
        }
    )

    def test_registry_has_all_eleven_simulators(self) -> None:
        self.assertEqual(set(sim.SIMULATORS), self.EXPECTED)
        self.assertEqual(len(sim.SIMULATORS), 11)

    def test_verify_all_cli_passes_and_is_deterministic(self) -> None:
        buf1 = StringIO()
        with patch("sys.stdout", buf1):
            rc1 = sim.main(["--verify-all", "--json"])
        self.assertEqual(rc1, 0)
        data1 = json.loads(buf1.getvalue())
        self.assertTrue(data1["all_passed"])
        self.assertEqual(data1["passed_count"], 11)
        self.assertEqual(data1["total"], 11)

        buf2 = StringIO()
        with patch("sys.stdout", buf2):
            rc2 = sim.main(["--verify-all", "--json"])
        self.assertEqual(rc2, 0)
        self.assertEqual(buf1.getvalue(), buf2.getvalue())

    def test_all_eleven_export_plot_render_clean_zero_lint(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            for name in sorted(sim.SIMULATORS):
                out_json = td_path / f"{name}.json"
                buf = StringIO()
                with patch("sys.stdout", buf):
                    rc = sim.main(
                        [name, "--seed", "42", "--export-plot", str(out_json)]
                    )
                self.assertEqual(rc, 0, f"{name} failed CLI run")
                self.assertTrue(out_json.is_file())
                spec = json.loads(out_json.read_text(encoding="utf-8"))
                self.assertEqual(spec["type"], "series_plot")
                svg1, errs1 = sk.render_spec(spec, f"figures/sim/{name}.json")
                svg2, errs2 = sk.render_spec(spec, f"figures/sim/{name}.json")
                self.assertEqual(errs1, [], f"{name} plot lint errors: {errs1}")
                self.assertEqual(errs2, [])
                self.assertEqual(svg1, svg2, f"{name} plot SVG non-deterministic")
                self.assertIn('fill="#FCFBF7"', svg1)
                self.assertNotIn("<foreignObject", svg1)
                self.assertNotIn("<script", svg1)

    def test_mini_chaos_dst_reproducibility(self) -> None:
        res = sim.SIMULATORS["mini_chaos_dst"](42)
        self.assertTrue(res["passed"])
        m = res["metrics"]
        self.assertGreater(m["buggy_violating_seeds"], 0)
        self.assertEqual(m["fixed_violating_seeds"], 0)
        self.assertTrue(m["repro_exact_match"])


if __name__ == "__main__":
    unittest.main()
