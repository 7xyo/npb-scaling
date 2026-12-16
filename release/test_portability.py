import io
import os
import struct
import sys
import tempfile
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from release.smoke import _verify_cg
from run_benchmark import main, packaged_kernels, prepare
from run_rtx import GROUPS, PAIRS_PER_DISPATCH, PARTIAL, compute, require_rtx
from scaling_host import cpu_vendor, power_source, windows_core_groups
from scaling_results import summarize_rows, timing_stats
from scaling_workloads import bt_problem, bt_result, check_reference


def core_record(mask, group=0):
    return struct.pack('<II22xHQH6x', 0, 48, 1, mask, group)


class PortabilityTests(unittest.TestCase):
    def test_frozen_kernel_location_matches_package_layout(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            extraction = root / "extracted"
            executable = root / "dist" / "launcher"
            executable.parent.mkdir()
            for platform, expected in (("win32", extraction / "kernels"),
                                       ("linux", executable.parent / "kernels")):
                runtime = SimpleNamespace(platform=platform, frozen=True,
                                          executable=str(executable), _MEIPASS=str(extraction))
                with self.subTest(platform=platform), patch("run_benchmark.sys", runtime):
                    self.assertEqual(packaged_kernels(), expected)

    def test_cpu_vendor_guard_precedes_experiment(self):
        with patch.object(sys, "argv", ["runner", "ep", "S", "--require-cpu", "intel"]), \
                patch("run_benchmark.cpu_vendor", return_value="amd"), \
                patch("run_benchmark.packaged_kernels", return_value=Path(".")), \
                patch("run_benchmark.experiment") as run, redirect_stderr(io.StringIO()) as errors:
            with self.assertRaises(SystemExit):
                main()
            self.assertIn("expected intel CPU, detected amd", errors.getvalue())
            run.assert_not_called()

    @unittest.skipIf(os.name == "nt", "Linux sysfs and cpuinfo")
    def test_intel_identity_and_battery(self):
        with patch.object(Path, "read_text", return_value="vendor_id\t: GenuineIntel\n"):
            self.assertEqual(cpu_vendor(), "intel")
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            self.assertEqual(power_source(root), "unknown")
            for name in ("Battery", "Mains"):
                (root / name).mkdir()
                (root / name / "type").write_text(name)
            (root / "Battery/status").write_text("Discharging")
            (root / "Mains/online").write_text("0")
            self.assertEqual(power_source(root), "battery")
            (root / "Mains/online").write_text("1")
            self.assertEqual(power_source(root), "AC")

    def test_variation_keeps_outliers_and_marks_singletons(self):
        stats = timing_stats([1, 1, 4])
        self.assertEqual((stats["Mean_Time_sec"], stats["Median_Time_sec"]), (2, 1))
        self.assertAlmostEqual(stats["CV_pct"], 50 * 3**0.5)
        self.assertIn("CV above", stats["Timing_warnings"])
        self.assertIsNone(timing_stats([1])["CV_pct"])
        self.assertIn("few", timing_stats([1])["Timing_warnings"])
        self.assertFalse(timing_stats([1, 1, 1])["Timing_warnings"])
        with self.assertRaisesRegex(ValueError, "contiguous"):
            summarize_rows([dict(Threads=1, Repetition=i, Time_sec=1, Mops_total=2,
                                 Verification="SUCCESSFUL") for i in (1, 3)], "strong")

    def test_rtx_guard_and_numerical_match(self):
        require_rtx("zink Vulkan 1.4(NVIDIA GeForce RTX 4050 Laptop GPU (NVK AD107))")
        for wrong in ("llvmpipe", "AMD Radeon 760M", "NVIDIA GeForce GTX 1060"):
            with self.assertRaises(ValueError):
                require_rtx(wrong)
        expected = ((1.0, 2.0), (5,) + (0,) * 9)
        for wrong in (((1.0, 2.1), expected[1]), (expected[0], (4, 1) + (0,) * 8)):
            with self.assertRaises(ValueError):
                check_reference(wrong, expected)

    def test_gpu_chunks_advance_the_random_stream(self):
        offsets = []
        shader = {"first_lane": SimpleNamespace(value=None)}
        program = MagicMock()
        program.__getitem__.side_effect = shader.__getitem__
        program.run.side_effect = lambda groups: offsets.append(shader["first_lane"].value)
        buffer = MagicMock()
        buffer.read.return_value = PARTIAL.pack(1, -1, 3, *([0] * 11)) * GROUPS
        context = MagicMock(error="GL_NO_ERROR")
        _, (sums, bins) = compute(context, program, buffer, 2 * PAIRS_PER_DISPATCH)
        self.assertEqual(offsets, [0, 32768])
        self.assertEqual(sums, (2 * GROUPS, -2 * GROUPS))
        self.assertEqual(bins, (6 * GROUPS,) + (0,) * 9)

    def test_rtx_runs_through_the_public_launcher(self):
        for name in ("ep", "cg", "bt"):
            with self.subTest(name=name), patch.dict(os.environ, {}, clear=True), \
                    patch.object(sys, "argv", ["runner", name, "--rtx", "--research"]), \
                    patch("run_benchmark.packaged_kernels", return_value=Path(".")), \
                    patch("run_rtx.run") as run:
                main()
                args, base, _ = run.call_args.args
                self.assertEqual((args.benchmark, base, args.repetitions, args.warmups),
                                 (name, "S", 3, 1))
                self.assertEqual(args.results_dir.name, "rtx")

    def test_cg_detects_bad_intermediate_residual_despite_successful_zeta(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            rows = [dict(Threads=str(n), Iterations="2", Log=f"p{n}.log") for n in (2, 1)]
            output = ("iteration   ||r||    zeta\n1 1.3e-13 9.99\n2 2e-15 8.59\n"
                      " Benchmark completed\n VERIFICATION SUCCESSFUL\n CG result = 8.59 2e-15\n")
            (directory / "p1.log").write_text(output)
            for bad, message in (("1 0.01 9.99", "iteration 1: residual"),
                                 ("1 nan 9.99", "invalid CG iteration"),
                                 ("1 1e-13 9.01", "iteration 1: zeta"),
                                 ("", "expected 2 CG iterations")):
                with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, message):
                    modified = output.replace("1 1.3e-13 9.99\n", bad + "\n" if bad else "")
                    (directory / "p2.log").write_text(modified)
                    _verify_cg(directory, rows, "strong")

    def test_cg_weak_checks_the_matching_reference_and_full_precision_result(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            (directory / "logs").mkdir()
            rows = [dict(Threads=str(n), Iterations="1", Log=f"p{n}.log") for n in (1, 2)]
            for n in (1, 2):
                output = (f"iteration ||r|| zeta\n1 2e-15 8.{n}\n Benchmark completed\n"
                          f" CG result = 8.{n} 2e-15\n")
                (directory / f"p{n}.log").write_text(output)
                (directory / f"logs/reference_p{n}.log").write_text(output)
            (directory / "p2.log").write_text(output.replace("2e-15", "0.01"))
            with self.assertRaisesRegex(ValueError, "CG weak 2 core.*residual"):
                _verify_cg(directory, rows, "weak")
            (directory / "p2.log").write_text(output.replace("8.2 2e-15", "8.2 0.01"))
            with self.assertRaisesRegex(ValueError, "CG result differs"):
                _verify_cg(directory, rows, "weak")

    def test_bt_weak_time_step_uses_finest_grid_spacing(self):
        params = {"PROBLEM_SIZE": "64", "NITER_DEFAULT": "200", "DT_DEFAULT": "0.0008"}
        for threads in (1, 2, 6):
            baseline = bt_problem(params, "A", 1, threads)
            self.assertEqual(baseline.input_data, "200\n0.0008\n64 64 64\n")
            self.assertEqual(baseline.npb_class, "A")
        for scale, grid in ((2, "80 80 80"), (3, "91 91 92"), (6, "114 115 115")):
            with self.subTest(scale=scale):
                problem = bt_problem(params, "A", scale, scale)
                steps, dt, shape = problem.input_data.splitlines()
                self.assertEqual((steps, shape, problem.npb_class), ("200", grid, "U"))
                finest = max(map(int, shape.split())) - 1
                self.assertAlmostEqual(float(dt) * finest**2, 0.0008 * 63**2)
                self.assertEqual(bt_problem(params, "A", scale, 1).input_data, problem.input_data)

    def test_bt_rejects_nonfinite_reference_norms(self):
        for invalid in ("-nan", "inf"):
            output = f"RMS-norms of residual\n0 {invalid}\n1 1\n2 2\n3 3\n4 4\n"
            with self.assertRaisesRegex(ValueError, "non-finite"):
                bt_result(output, None)

    def test_windows_physical_cores_respect_the_process_mask(self):
        topology = (core_record(1 << 63) + core_record(0b10001) +
                    core_record(0b00100) + core_record(0b01010))
        allowed = (1 << 63) | 0b11010
        self.assertEqual(windows_core_groups(topology, allowed), [[1, 3], [4], [63]])

    def test_windows_rejects_an_empty_mask_or_invalid_topology(self):
        for topology, mask in ((core_record(1), 0), (core_record(1)[:-1], 1),
                               (core_record(1, group=1), 1)):
            with self.subTest(mask=mask), self.assertRaises(ValueError):
                windows_core_groups(topology, mask)

    def test_packaged_workload_rejects_an_excessive_memory_request(self):
        params = {"PROBLEM_SIZE": "12", "NITER_DEFAULT": "60", "DT_DEFAULT": "0.01"}
        args = SimpleNamespace(benchmark="bt", mode="weak")
        with patch("run_benchmark.memory_budget", return_value=1):
            with self.assertRaisesRegex(ValueError, "exceeds the available budget"):
                prepare(None, None, params, args, "S", [1, 2], None, {}, prebuilt=True)


if __name__ == '__main__':
    unittest.main()
