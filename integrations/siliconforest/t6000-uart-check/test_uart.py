"""Mutation checks on an explicitly supplied lab kernel, in memory only."""
from pathlib import Path
import struct
import sys
import unittest

import check_uart as uart


class LabKernel(unittest.TestCase):
    kernel = None

    @classmethod
    def setUpClass(cls):
        if cls.kernel is None:
            raise unittest.SkipTest("Supply a lab kernel as the first script argument")
        cls.data = bytearray(uart.kc.bounded_file(cls.kernel))
        cls.report = uart.inspect(cls.data)
        _, _, cmds = uart.kc.commands(cls.data)
        code, = (s for s in uart.kc.segments(cls.data, cmds) if s.name == '__TEXT_EXEC')
        cls.entry = int(cls.report['entry'], 16) - code.vm + code.offset
        cls.start = int(cls.report['startup'], 16) - code.vm + code.offset

    def test_lab(self):
        self.assertEqual(self.report['uart0'], '0x39b200000')
        self.assertEqual(self.report['physical_output'], 'unverified')

    def test_t8103_with_decoy(self):
        data = self.data.copy()
        data.extend(data[self.start:self.start + 0xe0])
        struct.pack_into('<II', data, self.start + 0x38, 0xd2a6a401, 0xf2c00041)
        with self.assertRaisesRegex(ValueError, 'Unexpected physical UART 0x235200000'):
            uart.inspect(data)

    def test_wrong_entry(self):
        data = self.data.copy()
        struct.pack_into('<I', data, self.entry, 0x14000001)
        with self.assertRaisesRegex(ValueError, 'prologue'):
            uart.inspect(data)

    def test_startup_mutations(self):
        for offset in (0x28, 0x34, 0x40, 0x4c, 0x50, 0x54, 0x5c, 0x60, 0x64,
                       0x6c, 0x70, 0x78, 0x80, 0x84, 0x88, 0xd4):
            with self.subTest(offset=hex(offset)):
                data = self.data.copy()
                data[self.start + offset] ^= 1
                with self.assertRaises(ValueError):
                    uart.inspect(data)


if __name__ == '__main__':
    LabKernel.kernel = Path(sys.argv.pop(1))
    unittest.main()
