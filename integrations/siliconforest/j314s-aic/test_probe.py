"""Test the optional platform probe against the QEMU Apple tree, without MMIO."""
import ctypes as c
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / 't6000-loader'))
from check import topology_tree
from vm_fixture import adt_parse


class Property(c.Structure):
    _fields_ = [('data', c.c_char_p), ('size', c.c_uint)]


class Probe(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        lib = Path(tmp.name) / 'test.so'
        subprocess.run([os.getenv('CXX', 'c++'), '-std=c++11', '-Wall', '-Wextra', '-Werror',
                        '-fno-rtti', '-fno-exceptions', '-shared', '-fPIC',
                        HERE / 'probe_test.cpp', '-o', lib], check=True)
        cls.probe = c.CDLL(str(lib)).probe
        cls.probe.argtypes = [c.POINTER(Property), c.c_uint32, c.c_uint32, c.c_bool, c.POINTER(c.c_uint)]
        cls.probe.restype = c.c_uint32

    def setUp(self):
        tree, _ = adt_parse(topology_tree(defaults=True))
        arm = tree.find('/arm-io')
        aic = arm.find('aic')
        uart = arm.find('uart0')
        self.props = [tree.get('target-type'), arm.get('compatible'), arm.get('ranges'),
                      aic.get('compatible'), aic.get('interrupt-controller'), aic.get('reg'),
                      aic.get('#interrupt-cells'), aic.get('aic-iack-offset'), aic.get('AAPL,phandle'),
                      uart.get('interrupt-parent'), uart.get('interrupts')]

    def result(self, info1=1500, info3=2048, mapped=True, **changes):
        values = list(self.props)
        for index, value in changes.items():
            values[int(index)] = value
        props = (Property * len(values))(*(Property(v, len(v)) for v in values))
        calls = c.c_uint()
        count = self.probe(props, info1, info3, mapped, c.byref(calls))
        return count, calls.value

    def test_single_die_bounds(self):
        self.assertEqual(self.result(), (1500, 3))
        self.assertEqual(self.result(1098), (1098, 3))
        self.assertEqual(self.result(2048), (2048, 3))
        self.assertEqual(self.result(mapped=False), (0, 1))
        for info1, info3 in [(0, 2048), (1097, 2048), (2049, 2048),
                             (1500, 2047), (1500, 0), (1500, 16384), (0x10005dc, 2048)]:
            self.assertEqual(self.result(info1, info3), (0, 3))

    def test_translation(self):
        ranges = self.props[2]
        other = struct.pack('<QQQ', 0x580000000, 0x580000000, 0x180000000)
        self.assertEqual(self.result(**{'2': other + ranges}), (1500, 3))
        for value in [ranges + ranges, struct.pack('<QQQ', 0, 0x200000000, 0x8e14ffff),
                      struct.pack('<QQQ', 0, 0x300000000, 0x400000000),
                      ranges + struct.pack('<QQQ', 0, (1 << 64) - 1, 16)]:
            self.assertEqual(self.result(**{'2': value}), (0, 0))

    def test_reject_before_mapping(self):
        for i, value in enumerate(self.props):
            self.assertEqual(self.result(**{str(i): value[:-1]}), (0, 0))
        for i, value in [(0, b'J314c\0'), (1, b'arm-io,t6001\0'), (3, b'aic,1\0'),
                         (4, bytes(7)), (6, struct.pack('<I', 4)), (7, struct.pack('<Q', 0x2004)),
                         (9, struct.pack('<I', 126)), (10, struct.pack('<I', 73))]:
            self.assertEqual(self.result(**{str(i): value}), (0, 0))


if __name__ == '__main__':
    unittest.main()
