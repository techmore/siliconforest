"""Check Aurora's public J314s references and optionally the live ADT in memory."""
import hashlib
import os
from pathlib import Path
import re
import struct
import sys
import unittest

HERE = Path(__file__).resolve().parent
PIN = '95ab72681e49537014eccc4dcb8ae57774313e9b'
HASHES = {
    '13.5': '939241e38d387fa12ba6265fdcd7a6ad6e2a3b5c6533413999f84cd10d5bcd92',
    '26.6.2': 'bca35fa976d6cea24ae4f2604e4aa916e50ab6340470863c87e63e86983b0e59',
    '27.2': 'ce153312a1d01a5b0aa24aa0bf6c08e3004bc1b78a33cac7b54af93c6689701f',
    '27.3': 'f9e9e7014abc5000ece82eb486fee86432649fe4db298650d8ca704c83509ce1',
}


def cpu_layout():
    for cluster, count in enumerate((2, 4, 4)):
        for core in range(count):
            yield cluster, 0x210050000 + (cluster << 24) + (core << 20)


def block(text, name):
    start = text.index('\n        ' + name + ' {\n')
    return text[start:text.index('\n        }', start)]


def regs(text):
    values = re.search(r'\n            reg = \[(.*?)\]', text, re.S).group(1)
    return [(int(a, 16), int(b, 16)) for a, b in
            re.findall(r'addr = (0x\w+)\s+size = (0x\w+)', values)]


class AppleTree(unittest.TestCase):
    @unittest.skipUnless(os.getenv('SF_ADT_COLLECTION'), 'set SF_ADT_COLLECTION to Aurora checkout')
    def test_restore_trees(self):
        for version, digest in HASHES.items():
            with self.subTest(version=version):
                path = Path(os.environ['SF_ADT_COLLECTION']) / 'extracted' / version / 't6000-j314s.txt'
                data = path.read_bytes()
                self.assertEqual(hashlib.sha256(data).hexdigest(), digest)
                text = data.decode()
                self.assertIn('target-type = J314s\n', text)
                self.assertIn('compatible = [arm-io,t6000]', text)
                self.assertIn('compatible = [aic,2]', block(text, 'aic'))
                self.assertEqual(regs(block(text, 'aic')), [(0x8e100000, 0x50000)])
                self.assertEqual(regs(block(text, 'uart0'))[0][0], 0x19b200000)
                self.assertIn('interrupts = [1097]', block(text, 'uart0'))
                self.assertEqual(regs(block(text, 'wdt'))[0][0], 0x922b0000)
                for i, (cluster, base) in enumerate(cpu_layout()):
                    node = block(text, f'cpu{i}')
                    self.assertIn(f'cpu-id = {i}\n', node)
                    self.assertIn(f'\n            cluster-id = {cluster}\n', node)
                    self.assertIn(f'cpu-impl-reg = [0x{base:016X}, 0x0000000000009008]', node)

    @unittest.skipUnless(os.getenv('SF_ADT_STDIN') == '1', 'optional J314s Apple tree on stdin')
    def test_firmware_tree(self):
        sys.path.insert(0, str(HERE.parent / 'm1-native-boot/b1'))
        from test_b1 import adt_parse
        tree, _ = adt_parse(sys.stdin.buffer.read(4 * 1024 * 1024))
        arm = tree.find('/arm-io')
        self.assertEqual(tree.get('target-type'), b'J314s\0')
        self.assertEqual(arm.get('compatible'), b'arm-io,t6000\0')
        ranges = list(struct.iter_unpack('<QQQ', arm.get('ranges')))

        def physical(name):
            addr, size = struct.unpack_from('<QQ', arm.find(name).get('reg'))
            matches = [parent + addr - bus for bus, parent, length in ranges
                       if bus <= addr and addr + size <= bus + length]
            self.assertEqual(len(matches), 1)
            return matches[0]

        aic = arm.find('aic')
        self.assertEqual(aic.get('compatible'), b'aic,2\0')
        self.assertEqual(aic.get('#interrupt-cells'), struct.pack('<I', 1))
        self.assertEqual(aic.get('reg'), struct.pack('<QQ', 0x8e100000, 0x50000))
        offset = int.from_bytes(aic.get('aic-iack-offset'), 'little')
        self.assertEqual(offset, 0xc000)
        self.assertEqual(physical('aic') + offset, 0x28e10c000)
        self.assertEqual(physical('uart0'), 0x39b200000)
        self.assertEqual(arm.find('uart0').get('interrupts'), struct.pack('<I', 1097))
        self.assertEqual(physical('wdt'), 0x2922b0000)
        for i, (cluster, base) in enumerate(cpu_layout()):
            cpu = tree.find(f'/cpus/cpu{i}')
            self.assertEqual(cpu.get('cpu-id'), struct.pack('<I', i))
            self.assertEqual(cpu.get('cluster-id'), struct.pack('<I', cluster))
            self.assertEqual(cpu.get('cpu-impl-reg'), struct.pack('<QQ', base, 0x9008))


if __name__ == '__main__':
    unittest.main()
