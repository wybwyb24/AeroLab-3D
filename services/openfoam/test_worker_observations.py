"""Exercise the actual solver callback with recorded-style output, without running a simulation."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import worker


class WorkerObservationTests(unittest.TestCase):
    def run_case(self, lines, events):
        def replay(root, args, observe=None):
            if args[0] == "simpleFoam":
                with worker.step("simpleFoam"):
                    for line in lines:
                        observe(line)

        with tempfile.TemporaryDirectory() as working_dir:
            root = Path(working_dir)
            (root / "log.checkMesh").write_text("cells: 10\nMesh OK.\n")
            (root / "7").mkdir()
            for name in ("p", "U"):
                (root / "7" / name).touch()
            with (patch.object(worker, "write_case"), patch.object(worker, "command", replay),
                  patch.object(worker, "export_fields", return_value=(2, 1))):
                worker.solve(root, "test", {"maxIterations": 7}, lambda e, **v: events.append(e))

    def test_missing_values_remain_null_and_finite_signed_coefficients_survive(self):
        events = []
        self.run_case(["Time = 7", "Solving for p, Initial residual = 0, Final residual = 0",
                       "Solving for p, Initial residual = 0.8, Final residual = 0",
                       "Cd: -.25e+1", "Cl = -0.42"], events)
        sample = next(e["sample"] for e in events if e["type"] == "iteration")
        self.assertEqual(sample["residuals"]["p"], 0)
        self.assertIsNone(sample["residuals"]["k"])
        self.assertEqual((sample["cd"], sample["clDown"]), (-2.5, -0.42))
        self.assertEqual(events[-1]["phase"], "succeeded")

    def test_bad_values_fail_before_results_even_after_a_valid_pressure_sample(self):
        for line, field in (
            ("Solving for p, Initial residual = NaN, Final residual = 0", "p 初始残差"),
            ("Solving for p, Initial residual = 0, Final residual = +Inf", "p 最终残差"),
            ("Solving for Uy, Initial residual = -0.01, Final residual = 0", "Uy 初始残差"),
            ("Cl: -Inf", "Cl"), ("Cd = 0.12bad", "Cd"), ("Cd = 1e999", "Cd"),
            ("Cd =", "Cd"), ("Cd: 3e+", "Cd"),
            ("time step continuity errors : sum local = -nan, global = 0", "局部连续性误差"),
        ):
            with self.subTest(line=line):
                events = []
                with self.assertRaises(worker.StepFailure) as failure:
                    self.run_case(["Time = 7", "Solving for p, Initial residual = 0.7", line], events)
                self.assertEqual(failure.exception.stage, "simpleFoam")
                for fragment in ("第 7 步", field, line):
                    self.assertIn(fragment, str(failure.exception))
                self.assertFalse(any(e.get("phase") == "succeeded" for e in events))
                self.assertFalse(any(e["type"] == "iteration" for e in events))
