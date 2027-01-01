#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Offline compiler checks. The arm64 instructions are never executed."""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
REGISTER_HASH = '5124961d11aa9bedeb2590f1a82ec2e38ce5e3108b1632dfa7730225b60bd2d3'
CC = os.getenv('CLANG', 'clang')
OBJDUMP = os.getenv('LLVM_OBJDUMP', 'llvm-objdump')
FLAGS = ('-DARM64_BOARD_CONFIG_T6000=1', '-DKERNEL_INTEGRITY_CTRR=1', '-DHAS_CTRR=1')
# m1n1 omits XNU's ARM64_REG_ prefix at EL1 and ACC_ prefix at EL2.
REGISTERS = {
    prefix + 'CTRR_' + field + '_' + level: 'CTRR_' + field + '_' + level
    for prefix, level in [('ARM64_REG_', 'EL1'), ('ACC_', 'EL2')]
    for field in ('LOCK', 'A_LWR', 'A_UPR', 'CTL')
}


def compile_probe(src, output, flags):
    return subprocess.run([CC, '--target=arm64-apple-macos', '-nostdinc', '-I', str(HERE), *flags,
                           '-x', 'c', '-c', '-', '-o', str(output)], input=src, capture_output=True,
                          text=True, timeout=30)


class Registers(unittest.TestCase):
    def test_encoding(self):
        data = (Path(os.environ['SF_M1N1']) / 'proxyclient/m1n1/apple_regs.json').read_bytes()
        self.assertEqual(hashlib.sha256(data).hexdigest(), REGISTER_HASH)
        table = json.loads(data)
        with tempfile.TemporaryDirectory() as tmp:
            obj = Path(tmp) / 'probe.o'
            for name, label in REGISTERS.items():
                with self.subTest(name=name):
                    reg, = [row for row in table if row['name'] == label]
                    self.assertEqual(reg['width'], 64)
                    operand = 'S%d_%d_C%d_C%d_%d' % tuple(reg['enc'])
                    src = ('#include "ctrr_registers.h"\n'
                           'void probe(unsigned long long v) { __builtin_arm_wsr64(' + name + ', v); }')
                    result = compile_probe(src, obj, FLAGS)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    disassembly = subprocess.check_output([OBJDUMP, '-d', obj], text=True, timeout=30)
                    self.assertEqual(re.findall(r'\bmsr\s+([^,]+),', disassembly), [operand])

    def test_missing_prerequisites(self):
        with tempfile.TemporaryDirectory() as tmp:
            for flag in FLAGS:
                with self.subTest(omitted=flag):
                    result = compile_probe('#include "ctrr_registers.h"\n', Path(tmp) / 'probe.o',
                                           [f for f in FLAGS if f != flag])
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn('requires CTRR support', result.stderr)


if __name__ == '__main__':
    unittest.main()
