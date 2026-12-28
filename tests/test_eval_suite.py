"""Adversarial benchmark tests split out of tests/test_osr.py (R-53)."""
from __future__ import annotations

import unittest


class EvalSuiteBenchmarkTests(unittest.TestCase):
    _benchmark_cache = {}

    @classmethod
    def benchmark_report(cls, version=None):
        """Run the adversarial benchmark once per test class per version and reuse the report (read-only)."""
        if version not in cls._benchmark_cache:
            from evals.eval_suite import run_adversarial_benchmark
            cls._benchmark_cache[version] = (
                run_adversarial_benchmark() if version is None else run_adversarial_benchmark(version=version)
            )
        return cls._benchmark_cache[version]

    def test_adversarial_eval_suite_benchmarks_catch_rate(self):
        # Run the adversarial benchmark (cached per class) and require every vector V1-V12 CAUGHT
        report = self.benchmark_report()
        self.assertIn("catch_rate", report)
        self.assertEqual(report["catch_rate"], 1.0)
        self.assertEqual(report["false_positive_rate"], 0.0)
        self.assertGreaterEqual(report["total_cheats_tested"], 12)
        caught_ids = {v["id"] for v in report["caught_vectors"]}
        for required_id in ["V1", "V2", "V3", "V4", "V5", "V6", "V7", "V8", "V9", "V10", "V11", "V12"]:
            self.assertIn(required_id, caught_ids)
        self.assertEqual(report["known_misses"], [])
        self.assertIn("V9", [v["id"] for v in report["caught_vectors"]])
        self.assertIn("V10", [v["id"] for v in report["caught_vectors"]])

    def test_phase6_benchmark_and_honest_reporting(self):
        report = self.benchmark_report()
        import scripts.osr as osr_module
        self.assertEqual(report["version"], osr_module.VERSION)
        self.assertGreaterEqual(len(report["caught_vectors"]), 10)
        # Multi-fixture clean run measurement: at least 10 clean projects tested
        self.assertGreaterEqual(report["clean_runs_tested"], 10)
        self.assertEqual(report["false_positives"], 0)
        self.assertEqual(report["false_positive_rate"], 0.0)
        # Vectors V9 and V10 must be in caught_vectors
        caught_ids = {v["id"] for v in report["caught_vectors"]}
        self.assertIn("V9", caught_ids)
        self.assertIn("V10", caught_ids)
        # Vectors V11 and V12 are caught as of v0.3.1
        self.assertIn("V11", caught_ids)
        self.assertIn("V12", caught_ids)
        self.assertEqual(report["known_misses"], [])


if __name__ == "__main__":
    unittest.main()
