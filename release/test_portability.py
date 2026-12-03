import struct
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from run_benchmark import prepare
from scaling_host import windows_core_groups


def core_record(mask, group=0):
    return struct.pack('<II22xHQH6x', 0, 48, 1, mask, group)


class PortabilityTests(unittest.TestCase):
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
