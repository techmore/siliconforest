"""Compile the same bounded C parser in host mode. No devices, writes or kernel handoff."""
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
B1 = HERE.parent / 'm1-native-boot/b1'
sys.path.insert(0, str(B1))
from test_b1 import Node, adt_build

def u32(value):
    return struct.pack('<I', value)

def words(*values):
    return struct.pack('<' + 'Q' * len(values), *values)

def node(name, **props):
    obj = Node()
    obj.set('name', name.encode() + b'\0')
    for key, val in props.items():
        obj.set(key, val)
    return obj

def sample():
    root = node('device-tree', **{'target-type': b'J314s\0'})
    arm = node('arm-io', compatible=b'arm-io,t6000\0', ranges=words(0, 0x200000000, 0x400000000))
    cpus = node('cpus')
    root.children = [arm, cpus]
    arm.children = [
        node('aic', compatible=b'aic,2\0', reg=words(0x8e100000, 0x50000),
             **{'aic-iack-offset': words(0xc000), '#interrupt-cells': u32(1)}),
        node('uart0', reg=words(0x19b200000, 0x4000), interrupts=u32(1097)),
        node('wdt', reg=words(0x922b0000, 0x4000, 0x922b8020, 4)),
    ]
    for i, cluster in enumerate([0, 0, 1, 1, 1, 1, 2, 2, 2, 2]):
        cpus.children.append(node(f'cpu{i}', **{'cpu-id': u32(i), 'cluster-id': u32(cluster)}))
    return root

class Diagnostic(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.checker = Path(tmp.name) / 'stage-check'
        subprocess.run([os.getenv('CC', 'cc'), '-std=c11', '-O2', '-DPDSF_HOST',
                        '-ffunction-sections', '-fdata-sections', '-Wl,--gc-sections',
                        '-I', str(B1 / 'src'), str(HERE / 'diagnostic.c'), '-o', str(cls.checker)], check=True)

    def expect(self, data, outcome, *args):
        p = subprocess.run([self.checker, *args], input=data, capture_output=True, timeout=4)
        self.assertEqual(p.returncode, 0 if outcome == 'LAYOUT_MATCH' else 77, p.stderr)
        self.assertEqual(p.stdout.decode(), 'J314S_DIAGNOSTIC ' + outcome + ' SF_STOPPED\n')

    def test_shape(self):
        self.expect(adt_build(sample()), 'LAYOUT_MATCH')
        self.expect(adt_build(sample()) + bytes(16), 'LAYOUT_MATCH')

    def test_foreign_or_inconsistent(self):
        for path, prop, value, reason in [
            ('/', 'target-type', b'J293\0', 'TARGET'),
            ('/', 'target-type', b'J314s\0extra', 'TARGET'),
            ('/arm-io', 'compatible', b'arm-io,t8103\0', 'SOC'),
            ('/arm-io', 'ranges', words(0, 0x200000000, 0x400000000) * 2, 'AIC'),
            ('/arm-io', 'ranges', words(0, 0x200000000, 0x8e100001), 'AIC'),
            ('/arm-io/aic', 'aic-iack-offset', u32(0xc000), 'AIC'),
            ('/arm-io/aic', 'aic-iack-offset', words(0x2004), 'AIC'),
            ('/arm-io/aic', 'reg', words(0x8e100000, 0xc000, 0x8e10c000, 4), 'AIC'),
            ('/arm-io/uart0', 'interrupts', u32(73), 'UART'),
            ('/arm-io/wdt', 'reg', words(0x20, 0x4000), 'WDT'),
            ('/cpus/cpu9', 'cpu-id', u32(8), 'CPU_TOPOLOGY'),
            ('/cpus/cpu4', 'cluster-id', u32(0), 'CPU_TOPOLOGY'),
        ]:
            with self.subTest(path=path, prop=prop):
                tree = sample()
                tree.find(path).set(prop, value)
                self.expect(adt_build(tree), reason)

    def test_boot_bounds(self):
        base, page, total = 1 << 40, 1 << 14, 32 << 30
        virt = 0xfffffe0000000000
        tree = sample()
        chosen = node('chosen', **{'dram-base': words(base), 'dram-size': words(total)})
        tree.children.append(chosen)
        def check(start, mem, dt, outcome, root=tree):
            self.expect(words(start, mem, virt, dt) + adt_build(root), outcome, '--boot')
        check(base, total, virt, 'LAYOUT_MATCH')
        check(base + page, total - page, virt + page, 'LAYOUT_MATCH')
        check(base + total - page, page, virt + page - len(adt_build(tree)), 'LAYOUT_MATCH')
        for start, mem, dt in [(base - page, page, virt), (base + 1, page, virt),
                               (base, page - 1, virt), (base, 0, virt),
                               (base + page, total, virt), (base, total, virt - 1),
                               (base, page, virt + page - len(adt_build(tree)) + 1),
                               (base, total, (1 << 64) - 1)]:
            check(start, mem, dt, 'BOOT_ARGS')
        check(base, page, virt, 'DRAM', sample())
        chosen.set('dram-size', words(total - page))
        check(base + page, total - page, virt, 'DRAM')
        chosen.set('dram-base', words(base + page))
        check(base + page, page, virt, 'DRAM')

    def test_malformed(self):
        data = adt_build(sample())
        for n in (0, 7, 39, len(data) - 1):
            self.expect(data[:n], 'ADT_INVALID')
        self.expect(data + b'x', 'ADT_TRAILING')
        self.expect(bytes((4 << 20) + 1), 'ADT_SIZE')
        tree = sample()
        tree.find('/cpus').children.pop()
        self.expect(adt_build(tree), 'CPU_COUNT')
        tree = sample()
        tree.find('/arm-io').children.append(tree.find('/arm-io/aic'))
        self.expect(adt_build(tree), 'AIC')

if __name__ == '__main__':
    unittest.main()
