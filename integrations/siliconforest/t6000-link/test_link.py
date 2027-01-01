"""Metadata tests and opt-in local XNU artifacts. No hardware operations."""
import os
from pathlib import Path
import struct
import tempfile
import unittest

import check_link as link
from test_collection import fixture

ARGS = (b'-nostdlib -arch arm64 -fapple-kext -Wl,-e,__start -Wl,-pie -Wl,-static '
        b'-Wl,-image_base,0xfffffe0007004000 -lcc_kext')
LIBS = b'-L/build/firehose -lfirehose_kernel'


class LinkTests(unittest.TestCase):
    def test_arguments(self):
        link.inspect_args(ARGS, LIBS)
        for bad in (ARGS.replace(b'arm64', b'arm64e'), ARGS + b' -arch arm64',
                    ARGS.replace(b'__start', b'_main'), ARGS + b' -Wl,-e,_main',
                    ARGS.replace(b'07004000', b'06000000'), ARGS.replace(b'-static', b'-dynamic'),
                    ARGS + b' @flags', ARGS + b' -Wl,-no_pie'):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                link.inspect_args(bad, LIBS)
        with self.assertRaises(ValueError):
            link.inspect_args(ARGS, b'')

    def test_identity_before_sidecars(self):
        with tempfile.TemporaryDirectory() as temp:
            p = Path(temp) / 'kernel.development.t6000'
            for name in (b'DEVELOPMENT_ARM64_T8103', b'RELEASE_ARM64_VIRT', b'RELEASE_ARM64_T6000',
                         b'DEBUG_ARM64_T6000'):
                with self.subTest(name=name), self.assertRaisesRegex(ValueError, 'Wrong'):
                    p.write_bytes(fixture(name))
                    link.inspect(p, 'development')
            p.write_bytes(fixture())
            with self.assertRaisesRegex(ValueError, 'matching .link'):
                link.inspect(p, 'development')
            p.write_bytes(fixture(embedded=True))
            with self.assertRaises(ValueError):
                link.inspect(p, 'development')

    def test_bad_archive(self):
        for data in (b'!<thin>\n', b'!<arch>\n', b'!<arch>\n#1/12', b'!<arch>\n' + b'?' * 80):
            with self.assertRaises(ValueError):
                link.objects(data)

    @unittest.skipUnless(os.getenv('SF_T6000_START'), 'set SF_T6000_START to a real start.o')
    def test_real_start(self):
        raw = Path(os.environ['SF_T6000_START']).read_bytes()
        location, word = link.trampoline(raw)
        self.assertNotEqual(word, 0x14000000)
        self.assertEqual(location % 4, 0)
        changed = bytearray(raw)
        struct.pack_into('<I', changed, 4, 0x01000007)
        with self.assertRaises(ValueError):
            link.trampoline(changed)

    @unittest.skipUnless(os.getenv('SF_VIRT_KERNEL'), 'set SF_VIRT_KERNEL to the QEMU kernel')
    def test_real_virt(self):
        p = Path(os.environ['SF_VIRT_KERNEL'])
        raw = link.bounded_file(p)
        banner = link.BANNER.search(raw)[0][:-1].decode()
        self.assertTrue(banner.endswith('/RELEASE_ARM64_VIRT'))
        self.assertGreater(link.link_inputs(p, raw, banner)['archive_members'], 4)
        with self.assertRaisesRegex(ValueError, 'Wrong kernel identity'):
            link.inspect(p, 'development')
        with self.assertRaisesRegex(ValueError, 'version.o'):
            link.link_inputs(p, raw, banner.replace('VIRT', 'T6000'))
        changed = bytearray(raw)
        _, _, cmds = link.commands(raw)
        pc = link.kc.entry(raw, cmds)
        seg = next(s for s in link.kc.segments(raw, cmds) if s.name == '__TEXT_EXEC')
        struct.pack_into('<I', changed, seg.offset + pc - seg.vm, 0xd503201f)
        with self.assertRaisesRegex(ValueError, 'disagrees'):
            link.link_inputs(p, changed, banner)


if __name__ == '__main__':
    unittest.main()
