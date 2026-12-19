"""Unit and live TLC integration tests for labs/tla/."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

TLA_DIR = Path(__file__).resolve().parent
if str(TLA_DIR) not in sys.path:
    sys.path.insert(0, str(TLA_DIR))

import run_tlc


class TestTLAValueParser(unittest.TestCase):
    """Unit tests for the recursive-descent TLA+ value parser."""

    def test_primitives_and_collections(self) -> None:
        self.assertIsNone(run_tlc.parse_tla_value(""))
        self.assertIsNone(run_tlc.parse_tla_value("   "))
        self.assertIs(run_tlc.parse_tla_value("TRUE"), True)
        self.assertIs(run_tlc.parse_tla_value("FALSE"), False)
        self.assertEqual(run_tlc.parse_tla_value("0"), 0)
        self.assertEqual(run_tlc.parse_tla_value("-7"), -7)
        self.assertEqual(run_tlc.parse_tla_value('"hello"'), "hello")
        self.assertEqual(run_tlc.parse_tla_value("ModelVal"), "ModelVal")
        self.assertEqual(run_tlc.parse_tla_value("{}"), [])
        self.assertEqual(run_tlc.parse_tla_value('{1, 2, "a"}'), [1, 2, "a"])
        self.assertEqual(run_tlc.parse_tla_value("<<>>"), [])
        self.assertEqual(run_tlc.parse_tla_value("<<10, 20, TRUE>>"), [10, 20, True])

    def test_records_and_function_maps(self) -> None:
        raw_rec = "[ c1 |-> [t1 |-> TRUE], c2 |-> [t1 |-> FALSE] ]"
        self.assertEqual(
            run_tlc.parse_tla_value(raw_rec),
            {"c1": {"t1": True}, "c2": {"t1": False}},
        )
        raw_func = '("n1" :> "Leader" @@ "n2" :> "Standby")'
        self.assertEqual(
            run_tlc.parse_tla_value(raw_func),
            {"n1": "Leader", "n2": "Standby"},
        )
        nested = '("r1" :> ("t1" :> "cell1") @@ "r2" :> ("t1" :> "cell2"))'
        self.assertEqual(
            run_tlc.parse_tla_value(nested),
            {"r1": {"t1": "cell1"}, "r2": {"t1": "cell2"}},
        )

    def test_invalid_syntax_raises(self) -> None:
        with self.assertRaises(ValueError):
            run_tlc.parse_tla_value("[a |-> 1")
        with self.assertRaises(ValueError):
            run_tlc.parse_tla_value('("a" :> 1')
        with self.assertRaises(ValueError):
            run_tlc.parse_tla_value("@invalid")


class TestTLCOutputParser(unittest.TestCase):
    """Unit tests for TLC stdout/stderr parsing."""

    def test_parse_passing_output(self) -> None:
        stdout = (
            "Model checking completed. No error has been found.\n"
            "  1435 states generated, 404 distinct states found, 0 states left on queue.\n"
            "The depth of the complete state graph search is 16.\n"
        )
        res = run_tlc.parse_tlc_output(
            "SimpleFailover.tla",
            "SimpleFailoverFixed.cfg",
            stdout,
            "",
            0,
            elapsed_s=0.35,
        )
        self.assertTrue(res.passed)
        self.assertFalse(res.violated)
        self.assertIsNone(res.violated_invariant)
        self.assertEqual(res.states_generated, 1435)
        self.assertEqual(res.distinct_states, 404)
        self.assertEqual(res.depth, 16)
        self.assertEqual(res.states, [])
        self.assertEqual(res.elapsed_s, 0.35)

    def test_parse_violated_output_with_multiline_vars(self) -> None:
        stdout = (
            "Error: Invariant SingleLeaderSafety is violated.\n"
            "Error: The behavior up to this point is:\n"
            "State 1: <Initial predicate>\n"
            '/\\ role = ("n1" :> "Leader" @@\n'
            '           "n2" :> "Standby")\n'
            '/\\ serving = ("n1" :> TRUE @@ "n2" :> FALSE)\n'
            "\n"
            'State 2: <PromoteLeader("n2") line 105, col 5 to line 115, col 60 of module SimpleFailover>\n'
            '/\\ role = ("n1" :> "Leader" @@ "n2" :> "Leader")\n'
            '/\\ serving = ("n1" :> TRUE @@ "n2" :> TRUE)\n'
            "\n"
            "39 states generated, 20 distinct states found, 0 states left on queue.\n"
            "The depth of the complete state graph search is 2.\n"
        )
        res = run_tlc.parse_tlc_output(
            "SimpleFailover.tla",
            "SimpleFailoverBuggy.cfg",
            stdout,
            "",
            12,
        )
        self.assertFalse(res.passed)
        self.assertTrue(res.violated)
        self.assertEqual(res.violated_invariant, "SingleLeaderSafety")
        self.assertEqual(res.states_generated, 39)
        self.assertEqual(res.distinct_states, 20)
        self.assertEqual(res.depth, 2)
        self.assertEqual(len(res.states), 2)
        self.assertEqual(res.states[0]["action"], "Init")
        self.assertEqual(
            res.states[0]["vars"]["role"],
            {"n1": "Leader", "n2": "Standby"},
        )
        self.assertEqual(res.states[1]["action"], 'PromoteLeader("n2")')
        self.assertEqual(
            res.states[1]["location"],
            "line 105, col 5 to line 115, col 60",
        )
        self.assertEqual(
            res.states[1]["vars"]["serving"],
            {"n1": True, "n2": True},
        )

    def test_parse_error_output(self) -> None:
        res = run_tlc.parse_tlc_output(
            "Broken.tla",
            "Broken.cfg",
            "Fatal errors while parsing TLA+ spec",
            "",
            150,
        )
        self.assertFalse(res.passed)
        self.assertFalse(res.violated)
        self.assertEqual(res.returncode, 150)


class TestTLCSuiteRegistryAndLiveVerify(unittest.TestCase):
    """Registry checks and full live TLC verification of all 20 configs."""

    def test_registry_has_10_specs_and_20_configs_on_disk(self) -> None:
        self.assertEqual(len(run_tlc.VERIFY_CASES), 20)
        specs = {c.spec for c in run_tlc.VERIFY_CASES}
        configs = {c.config for c in run_tlc.VERIFY_CASES}
        self.assertEqual(len(specs), 10)
        self.assertEqual(len(configs), 20)

        for spec in specs:
            self.assertTrue((TLA_DIR / spec).is_file(), f"Missing TLA+ spec: {spec}")
            matching = [c for c in run_tlc.VERIFY_CASES if c.spec == spec]
            self.assertEqual(len(matching), 2, f"Expected 2 configs for {spec}")
            buggy = [c for c in matching if c.expect_violated]
            fixed = [c for c in matching if not c.expect_violated]
            self.assertEqual(len(buggy), 1)
            self.assertEqual(len(fixed), 1)
            self.assertTrue(buggy[0].expected_invariant)
            self.assertIsNone(fixed[0].expected_invariant)

        for cfg in configs:
            self.assertTrue((TLA_DIR / cfg).is_file(), f"Missing TLC config: {cfg}")

    def test_live_verify_all_20_cases(self) -> None:
        all_ok, reports = run_tlc.verify_all(tla_dir=TLA_DIR)
        self.assertTrue(all_ok, f"Some TLC cases failed expectations: {reports}")
        self.assertEqual(len(reports), 20)

        for item in reports:
            res = item["result"]
            self.assertTrue(
                item["matched_expectation"],
                f"Case failed expectation: {item['spec']} + {item['config']}",
            )
            if item["expect_violated"]:
                self.assertFalse(res["passed"])
                self.assertTrue(res["violated"])
                self.assertEqual(res["violated_invariant"], item["expected_invariant"])
                states = res["states"]
                self.assertGreaterEqual(len(states), 4)
                self.assertLessEqual(len(states), 10)
                self.assertEqual(states[0]["num"], 1)
                self.assertEqual(states[0]["action"], "Init")
                for idx, st in enumerate(states, start=1):
                    self.assertEqual(st["num"], idx)
                    self.assertIsInstance(st["vars"], dict)
                    self.assertGreater(len(st["vars"]), 0)
            else:
                self.assertTrue(res["passed"])
                self.assertFalse(res["violated"])
                self.assertGreaterEqual(res["distinct_states"], 100)
                self.assertLessEqual(res["distinct_states"], 30000)
                self.assertGreaterEqual(res["states_generated"], res["distinct_states"])
                self.assertGreater(res["depth"], 0)
                self.assertEqual(res["states"], [])


if __name__ == "__main__":
    unittest.main()
