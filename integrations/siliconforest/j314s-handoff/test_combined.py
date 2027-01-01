# SPDX-License-Identifier: MIT
"""Exercise the CPU parser in the same object used by the firmware handoff tests."""
import unittest

from test_cpuargs import BAD, GATE, GOOD, J293, J314S, KERNEL, REFUSED, stage


class Combined(unittest.TestCase):
    def test_chip_gate(self):
        lines = ['rd=md0 ' + arg for arg in [*GOOD, *BAD]]
        for run in stage('combined', lines, J314S):
            self.assertEqual(run[1:], [GATE])

    def test_cpu_arguments(self):
        # The harness changes its simulated chip after the gate. Good lines
        # reach the next check, which rejects the deliberately invalid kernel.
        for cases, expected in [(GOOD, KERNEL), (BAD, REFUSED)]:
            lines = ['rd=md0 ' + arg for arg in cases]
            runs = stage('combined', lines, J293, after=J314S)
            for line, run in zip(lines, runs, strict=True):
                self.assertTrue(run[-1].startswith(expected), (line, run))


if __name__ == '__main__':
    unittest.main()
