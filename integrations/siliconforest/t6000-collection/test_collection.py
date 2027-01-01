"""In-memory structural fixtures only. No executable test boots."""
import os
from pathlib import Path
import struct
import unittest

import check_collection as c

P, VM = c.PAGE, c.KERNEL_LINK
TARGET = b'DEVELOPMENT_ARM64_T6000'


def segment(name, vm, base, prot=1, span=P, length=P):
    return struct.pack('<II16s4Q4I', c.SEGMENT, 72, name, vm, span, base, length, prot, prot, 0, 0)


def thread(pc):
    return struct.pack('<4I256xQ8x', c.UNIXTHREAD, 288, 6, 68, pc)


def header(kind, flags, cmds):
    body = b''.join(cmds)
    return struct.pack('<8I', 0xfeedfacf, 0x100000c, 0, kind, len(cmds), len(body), flags, 0) + body


def fixture(identity=TARGET, *, embedded=False, uuid=b'k' * 16, opcode=0xd503201f,
            extra=(), overlap=False, wrong_entry=False, bad_fixups=False):
    base = P if embedded else 0
    pc = VM + 2 * P
    data = bytearray(base + 4 * P)
    cmds = [
        segment(b'__TEXT', VM, base, span=2 * P if overlap else P),
        segment(b'__DATA_CONST', VM + P, base + P),
        segment(b'__TEXT_EXEC', pc, base + 2 * P, 5),
        segment(b'__DATA', VM + 3 * P, base + 3 * P, 3),
    ]
    kernel = header(2, (1 << 31) if embedded else 0,
                    [*cmds, thread(pc), struct.pack('<II16s', c.UUID, 24, uuid)])
    data[base:base + len(kernel)] = kernel
    banner = b'Darwin Kernel Version 25.5.0: fixture:xnu-12377.121.6~1/' + identity + b'\0'
    data[base + 1024:base + 1024 + len(banner)] = banner
    struct.pack_into('<I', data, base + 2 * P, opcode)
    if embedded:
        outer = header(12, 0, [
            segment(b'__TEXT', c.KC_LINK, 0), *cmds,
            struct.pack('<IIQQII24s', c.FILESET_ENTRY, 56, VM, base, 32, 0, b'com.apple.kernel'),
            thread(pc + 4 if wrong_entry else pc),
            struct.pack('<4I', c.FIXUPS, 16, len(data) if bad_fixups else 2048, 28),
            *extra,
        ])
        data[:len(outer)] = outer
    return bytes(data)


class CollectionTests(unittest.TestCase):
    def test_synthetic_layout_never_admits_hardware(self):
        for identity in (TARGET, b'DEBUG_ARM64_T6000'):
            result = c.inspect_pair(fixture(identity), fixture(identity, embedded=True))
            self.assertEqual(result['entry'], VM + 2 * P)
            self.assertFalse(result['install_eligible'])
            self.assertFalse(result['hardware_boot_observed'])

    def test_reject_foreign_kernel_even_with_decoy(self):
        for target in (b'DEBUG_ARM64_T8103', b'DEVELOPMENT_ARM64_T8103',
                       b'RELEASE_ARM64_VIRT', b'DEBUG_ARM64_VIRT', b'RELEASE_ARM64_T6000',
                       b'DEBUG_ARM64_T6000_SUFFIX'):
            for embedded in (True, False):
                with self.subTest(target=target, embedded=embedded):
                    data = fixture(target, embedded=embedded) + b'Darwin Kernel Version fake/' + TARGET + b'\0'
                    with self.assertRaisesRegex(ValueError, 'Wrong kernel identity'):
                        (c.collection if embedded else c.kernel)(data)

    def test_reject_bare_kernel_in_place_of_collection(self):
        with self.assertRaisesRegex(ValueError, 'MH_FILESET'):
            c.inspect_pair(fixture(), fixture())

    def test_mismatched_build_or_code(self):
        for change in (dict(uuid=b'z' * 16), dict(identity=b'DEBUG_ARM64_T6000'),
                       dict(opcode=0xd503203f)):
            with self.assertRaisesRegex(ValueError, 'kernels differ'):
                c.inspect_pair(fixture(), fixture(embedded=True, **change))

    def test_reject_unsafe_layout(self):
        for change, reason in [
            (dict(opcode=0x14000000), 'self-loop'),
            (dict(overlap=True), 'overlaps'),
            (dict(wrong_entry=True), 'entry mismatch'),
            (dict(bad_fixups=True), 'Truncated fixups'),
            (dict(extra=[segment(b'clash', VM, 0)]), 'Conflicting'),
            (dict(extra=[segment(b'wipe', VM, 0, length=0)]), 'zero-fill'),
        ]:
            with self.subTest(reason=reason), self.assertRaisesRegex(ValueError, reason):
                c.inspect_pair(fixture(), fixture(embedded=True, **change))

    def test_wrong_cpu_truncation_and_diagnostic(self):
        for raw in (fixture()[:20], fixture() + c.PARK,
                    fixture()[:4] + struct.pack('<I', 0x1000007) + fixture()[8:]):
            with self.assertRaises(ValueError):
                c.inspect_pair(raw, fixture(embedded=True))

    @unittest.skipUnless(os.getenv('SF_VIRT_KERNEL') and os.getenv('SF_VIRT_COLLECTIONS'),
                         'set SF_VIRT_KERNEL and SF_VIRT_COLLECTIONS for real negative controls')
    def test_actual_virt_artifacts_rejected_separately(self):
        with self.assertRaisesRegex(ValueError, 'RELEASE_ARM64_VIRT'):
            c.kernel(c.bounded_file(Path(os.environ['SF_VIRT_KERNEL'])))
        for path in os.environ['SF_VIRT_COLLECTIONS'].split(os.pathsep):
            with self.subTest(path=path), self.assertRaisesRegex(ValueError, 'RELEASE_ARM64_VIRT'):
                c.collection(c.bounded_file(path))


if __name__ == '__main__':
    unittest.main()
