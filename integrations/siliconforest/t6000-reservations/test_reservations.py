"""Synthetic DT fixtures only."""
import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest

from reservations import BOUNDARIES, LIMIT, PAGE, check

P = PAGE


def reg(*pairs):
    return b''.join(struct.pack('>QQ', *pair) for pair in pairs)


class Reservations(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.mem = self.root / 'memory@4000'
        self.res = self.root / 'reserved-memory'
        self.node = self.res / 'buffer'
        self.mem.mkdir()
        self.node.mkdir(parents=True)
        (self.root / 'compatible').write_bytes(b'apple,j314s\0apple,t6000\0')
        for parent in (self.root, self.res):
            for key in ('#address-cells', '#size-cells'):
                (parent / key).write_bytes(struct.pack('>I', 2))
        (self.res / 'ranges').touch()
        (self.mem / 'device_type').write_bytes(b'memory\0')
        (self.mem / 'reg').write_bytes(reg((6*P, 7*P), (P, 5*P)))
        (self.node / 'reg').write_bytes(reg((0, P), (13*P, P)))
        self.layout = {key: hex(i*P) for i, key in enumerate(BOUNDARIES, 1)}
        self.layout['mem_size'] = hex(12*P)
        self.report = dict(control='DEVELOPMENT_ARM64_T6000', layout=self.layout)

    def run_check(self):
        return check(self.root, self.report)

    def test_touching_edges_unsorted_banks_disabled_node(self):
        disabled = self.res / 'unused'
        disabled.mkdir()
        (disabled / 'status').write_bytes(b'disabled\0')
        result = self.run_check()
        self.assertEqual(result['status'], 'NO_DT_CONFLICT')
        self.assertEqual(len(result['ranges']), 9)
        self.assertFalse(result['install_eligible'])
        self.assertFalse(result['hardware_boot_observed'])

    def test_crossing_and_tail_reservations(self):
        (self.node / 'reg').write_bytes(reg((3*P-1, 2), (10*P, P)))
        result = self.run_check()
        self.assertEqual(result['status'], 'CONFLICT')
        hits = {r['name']: r['reserved'] for r in result['ranges'] if r['reserved']}
        self.assertEqual(set(hits), {'collection', 'sepfw', 'guest_memory'})
        self.assertEqual(hits['collection'][0]['end'], hex(3*P))
        self.assertEqual(hits['sepfw'][0]['start'], hex(3*P))
        self.assertEqual(len(hits['guest_memory']), 2)

    def test_ram_holes_and_partial_coverage(self):
        (self.mem / 'reg').write_bytes(reg((2*P, 4*P), (P, 3*P), (7*P, 4*P)))
        rows = self.run_check()['ranges']
        self.assertEqual(rows[5]['outside_ram'], [[hex(6*P), hex(7*P)]])
        self.assertEqual(rows[-1]['outside_ram'], [[hex(6*P), hex(7*P)], [hex(11*P), hex(13*P)]])

    def test_invalid_properties(self):
        for path, bad in [(self.root / 'compatible', b'apple,j314s-extra\0apple,t6000\0'),
                          (self.res / 'ranges', b'x'), (self.root / '#size-cells', b''),
                          (self.res / '#address-cells', struct.pack('>I', 1)),
                          (self.mem / 'reg', b'x'), (self.node / 'reg', b''),
                          (self.node / 'reg', reg((1, 0))),
                          (self.node / 'reg', reg((LIMIT-1, 2)))]:
            with self.subTest(path=path, bad=bad):
                original = path.read_bytes()
                path.write_bytes(bad)
                with self.assertRaises(ValueError):
                    self.run_check()
                path.write_bytes(original)

    def test_panel_below_managed_ram(self):
        self.report['qemu_tcg'] = {'platform': [{'panel': {}}]}
        with self.assertRaises(ValueError):
            self.run_check()
        self.layout.update(panel_base=hex(P), panel_size=hex(12096 * 1964))
        with self.assertRaises(ValueError):
            self.run_check()
        gap = 2048 * P
        for key in BOUNDARIES:
            self.layout[key] = hex(int(self.layout[key], 16) + gap)
        (self.mem / 'reg').write_bytes(reg((P, gap + 12*P)))
        self.assertEqual(self.run_check()['status'], 'CONFLICT')
        (self.node / 'reg').write_bytes(reg((0, P)))
        self.assertEqual(self.run_check()['status'], 'NO_DT_CONFLICT')

    def test_bad_layout(self):
        for key, bad in [('top', hex(14*P)), ('adt', hex(5*P)), ('guest_base', '0x4001'),
                         ('tc', None), ('mem_size', hex(LIMIT-P+1)), ('sepfw', hex(P))]:
            with self.subTest(key=key):
                original = self.layout[key]
                self.layout[key] = bad
                with self.assertRaises(ValueError):
                    self.run_check()
                self.layout[key] = original

    def test_cli_and_unresolved_reservation(self):
        report = self.root / 'report.json'
        report.write_text(json.dumps(self.report))
        for data, code, status in [(reg((0, P)), 0, 'NO_DT_CONFLICT'),
                                   (reg((P, 1)), 1, 'CONFLICT'), (None, 77, 'BLOCKED')]:
            if data is None:
                (self.node / 'reg').unlink()
                (self.node / 'size').write_bytes(struct.pack('>Q', P))
            else:
                (self.node / 'reg').write_bytes(data)
            proc = subprocess.run([sys.executable, '-B', Path(__file__).with_name('reservations.py'),
                                   report, '--dt', self.root], capture_output=True, text=True)
            self.assertEqual(proc.returncode, code, proc.stderr)
            self.assertEqual(json.loads(proc.stdout)['status'], status)


if __name__ == '__main__':
    unittest.main()
