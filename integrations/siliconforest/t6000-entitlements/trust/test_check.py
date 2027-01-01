import struct
import unittest
from pathlib import Path

from check import compare_segment, directory


class Offline(unittest.TestCase):
    def test_cache_parser(self):
        # Parser-only fixtures, unrelated to any executable.
        a, b = bytes([1])*20, bytes([2])*20
        head = struct.pack('<III16sI', 1, 8, 1, b'parser test only', 2)
        first, second = a + b'\x02\0', b + b'\x02\0'
        segment = head + first + second
        compare_segment(segment, [a, b])
        for bad in (segment[:-1], head + second + first, head + first*2,
                    segment[:-1] + b'\x01', segment[:-2] + b'\x01\0'):
            with self.assertRaises(ValueError):
                compare_segment(bad, [a, b])
        with self.assertRaises(ValueError):
            compare_segment(segment, [bytes(20)])

    def test_lab(self):
        root = Path('/nix/store/pnii32m9jdahyccyk4nln3ywbqf4bx6v-siliconforest-basesystem-arm64-virt-minimal-release-0.1')
        if not root.exists():
            self.skipTest('local reference tree unavailable')
        for path, expected in [
            ('sbin/launchd', '21306ab4e9d9bf7da8ee17cdd9b43208a9d14f6a'),
            ('usr/lib/dyld', 'bbc457a1251579ff77a0f6f4c0989ec04b69ffdb'),
        ]:
            data = bytearray((root / path).read_bytes())
            name = Path(path).name
            self.assertEqual(directory(data, name)[0].hex(), expected)
            data[16384] ^= 1
            with self.assertRaisesRegex(ValueError, 'page 4 digest mismatch'):
                directory(data, name)


if __name__ == '__main__':
    unittest.main()
