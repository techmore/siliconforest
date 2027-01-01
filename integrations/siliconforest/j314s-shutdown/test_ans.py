# SPDX-License-Identifier: MIT
import struct
import tempfile
import unittest
from pathlib import Path

from check_ans import EXPECTED, apple_address, linux_address, rc
from test_b1 import Node


class Address(unittest.TestCase):
    def setUp(self):
        self.arm = Node()
        self.arm.set('ranges', struct.pack('<QQQ', 0, 0x200000000, 0x100000000))
        self.pmgr = Node()
        self.arm.children.append(self.pmgr)
        self.pmgr.set('name', b'pmgr\0')
        self.pmgr.set('reg', struct.pack('<QQ', 0x8e580000, 0xc000))
        self.dev = bytearray(48)
        self.dev[32:36] = b'ANS2'
        self.dev[10] = 0x77
        self.pmgr.set('devices', self.dev)
        self.pmgr.set('ps-regs', bytes(12))

    def test_offsets(self):
        self.assertEqual(apple_address(self.arm), EXPECTED)
        self.pmgr.set('ps-regs', b'')
        self.pmgr.set('ps-groups', struct.pack('<III', 0, 0x300, 0))
        self.dev[16] = 0xb8
        self.assertEqual(apple_address(self.arm), EXPECTED)

    def test_bad_domain(self):
        for data in (bytes(48), self.dev * 2, self.dev[:-1], bytes([16])+self.dev[1:]):
            self.pmgr.set('devices', data)
            with self.assertRaises(rc.ValidationError):
                apple_address(self.arm)

    def test_bad_mapping(self):
        for table in (bytes(11), struct.pack('<III', 1, 0, 0), struct.pack('<III', 0, 0xc000, 0)):
            self.pmgr.set('ps-regs', table)
            with self.assertRaises(rc.ValidationError):
                apple_address(self.arm)

    def test_linux_phandles(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            domain = root / 'soc/power-management@28e580000/power-controller@3b8'
            nvme = root / 'soc/nvme@393cc0000'
            for path in (domain, nvme):
                path.mkdir(parents=True)
            (root / 'compatible').write_bytes(b'apple,j314s\0apple,t6000\0')
            (root / 'soc/ranges').write_bytes(b'')
            (nvme / 'compatible').write_bytes(b'apple,t6000-nvme-ans2\0')
            (nvme / 'power-domain-names').write_bytes(b'apcie0\0ans\0')
            (nvme / 'power-domains').write_bytes(struct.pack('>II', 2, 3))
            (domain.parent / 'reg').write_bytes(struct.pack('>QQ', 0x28e580000, 0xc000))
            (domain / 'reg').write_bytes(struct.pack('>II', 0x3b8, 4))
            (domain / 'label').write_bytes(b'ans2\0')
            for f in (domain / 'phandle', nvme / 'resets'):
                f.write_bytes(struct.pack('>I', 3))
            self.assertEqual(linux_address(root), EXPECTED)
            (nvme / 'resets').write_bytes(struct.pack('>I', 2))
            with self.assertRaises(rc.ValidationError):
                linux_address(root)


if __name__ == '__main__':
    unittest.main()
