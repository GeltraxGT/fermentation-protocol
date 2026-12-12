"""Slice B tests: bin/ferment CLI and bench/benchmark.py smoke tests."""

import importlib.util
import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
CLI = REPO_ROOT / "bin" / "ferment"
BENCH = REPO_ROOT / "bench" / "benchmark.py"


def run_cli(*args):
    return subprocess.run(
        [sys.executable, str(CLI), *args],
        capture_output=True, text=True, timeout=120,
    )


def load_benchmark():
    spec = importlib.util.spec_from_file_location("benchmark", BENCH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class CliTest(unittest.TestCase):
    def test_cli_is_executable(self):
        self.assertTrue(CLI.is_file())
        self.assertTrue(os.access(CLI, os.X_OK))
        self.assertTrue(CLI.stat().st_mode & stat.S_IXUSR)

    def test_demo_exit_0_and_labelled_simulation(self):
        result = run_cli("demo")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("simulation", result.stdout.lower())
        self.assertIn("entity-0", result.stdout)
        self.assertIn("maturity", result.stdout)
        self.assertIn("Neglected jars", result.stdout)

    def test_demo_deterministic(self):
        self.assertEqual(run_cli("demo").stdout, run_cli("demo").stdout)

    def test_help_exit_0(self):
        for args in (("--help",), ("help",)):
            result = run_cli(*args)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("demo", result.stdout)
            self.assertIn("bench", result.stdout)

    def test_usage_errors_exit_1(self):
        for args in ((), ("frobnicate",), ("demo", "extra")):
            result = run_cli(*args)
            self.assertEqual(result.returncode, 1, (args, result.stdout))

    def test_bench_via_cli_writes_results(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "results.json"
            result = run_cli("bench", "--output", str(out), "--ticks", "40")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("stable", result.stdout)
            data = json.loads(out.read_text(encoding="utf-8"))
            self.assertEqual(
                set(data["scenarios"]),
                {"stable", "drifting", "contaminated", "neglected"},
            )


class BenchmarkTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.bench = load_benchmark()
        cls.results = cls.bench.run_benchmark()

    def test_structure_and_config(self):
        results = self.results
        self.assertTrue(results["simulation"])
        self.assertEqual(results["config"]["seeds"], [42, 43, 44])
        self.assertEqual(
            set(results["scenarios"]),
            {"stable", "drifting", "contaminated", "neglected"},
        )
        for scenario in results["scenarios"].values():
            self.assertEqual(
                set(scenario["final_rmse"]),
                {"fresh", "fermented", "neglected"},
            )
            self.assertTrue(scenario["series"])
            ticks = [point["tick"] for point in scenario["series"]]
            self.assertEqual(ticks, sorted(ticks))
            for point in scenario["series"]:
                self.assertTrue(
                    all(v >= 0 for v in point["rmse"].values()))
                self.assertTrue(
                    0.0 <= point["fermented_mean_maturity"] < 1.0)
                self.assertTrue(
                    0.0 <= point["fermented_spoiled_rate"] <= 1.0)

    def test_reproducible(self):
        self.assertEqual(self.bench.run_benchmark(ticks=40),
                         self.bench.run_benchmark(ticks=40))

    def test_trade_off_direction(self):
        # The honest headline: fermentation wins stable/contaminated,
        # loses under fast drift, and neglect spoils every jar.
        sc = self.results["scenarios"]
        self.assertLess(sc["stable"]["final_rmse"]["fermented"],
                        sc["stable"]["final_rmse"]["fresh"])
        self.assertLess(sc["contaminated"]["final_rmse"]["fermented"],
                        sc["contaminated"]["final_rmse"]["fresh"])
        self.assertGreater(sc["drifting"]["final_rmse"]["fermented"],
                           sc["drifting"]["final_rmse"]["fresh"])
        self.assertEqual(sc["neglected"]["final"]["neglected_spoiled_rate"],
                         1.0)
        self.assertEqual(sc["neglected"]["final"]["fermented_spoiled_rate"],
                         0.0)

    def test_bad_args_exit_1(self):
        self.assertEqual(self.bench.main(["--nope"]), 1)
        self.assertEqual(self.bench.main(["--ticks", "abc"]), 1)
        self.assertEqual(self.bench.main(["--help"]), 0)

    def test_missing_core_exit_2(self):
        # Simulate a missing core: main() must refuse, not fabricate.
        original = self.bench.World
        self.bench.World = None
        try:
            self.assertEqual(self.bench.main([]), 2)
            with self.assertRaises(RuntimeError):
                self.bench.run_benchmark()
        finally:
            self.bench.World = original


if __name__ == "__main__":
    unittest.main()
