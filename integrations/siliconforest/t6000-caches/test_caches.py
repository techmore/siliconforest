#!/usr/bin/env python3
"""Assemble the pinned cache TU in a temporary tree. No linking or hardware."""
import hashlib
import os
from pathlib import Path
import struct
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / 't6000-kernel'))
import test_board as board
from test_board import cfg

OPT = '-DSF_T6000_CACHE_PROBE=1'
MODES = ('-DDEBUG=1', '-DDEVELOPMENT=1')
EXPECTED = ('_enable_dc_mva_ops', '_disable_dc_mva_ops', '_CleanPoC_DcacheRegion_Force_nopreempt',
            '_CleanPoC_DcacheRegion_Force_nopreempt_nohid')
UNDEFINED = {'__disable_preemption', '__enable_preemption', '_clean_dcache', '_clean_mmu_dcache',
             '_flush_dcache', '_gPhysBase', '_gVirtBase'}


class Cache(unittest.TestCase):
    # Use the board probe's make-derived compiler arguments only. Do not
    # install its board patch or remove any CTRR, PMAP_CS or XNU_MONITOR flags.
    command = classmethod(board.Board.command.__func__)

    @classmethod
    def setUpClass(cls):
        cls.xnu = Path(os.environ['SF_T6000_XNU']).resolve(strict=True)
        cls.env = {'PATH': os.environ['PATH'], 'LC_ALL': 'C'}
        tmp = tempfile.TemporaryDirectory(prefix='sf-cache-')
        cls.addClassCleanup(tmp.cleanup)
        cls.work = Path(tmp.name).resolve()
        cls.tree = cfg.prepare(cls.xnu, cls.work, cls.env)
        cfg.apply(cfg.DIAGNOSTIC_PATCH, cls.work, cls.env)
        for path, digest in {
            'pexpert/pexpert/arm64/apple_arm64_regs.h':
                'e083d58a925a843259991601bf3706edfbc8be58b59cf1f7b7f39dd730141488',
            'pexpert/pexpert/arm64/H13.h':
                'ef9f9f76a94596de56d84b6cc0602608063bf6cf0de741538bae8326f593f614',
            'osfmk/arm64/asm.h':
                '1e9ee0b423048c19b0d1d11877f3537bc25643ade1a873751f382e0973c29fb1',
        }.items():
            if hashlib.sha256((cls.xnu / path).read_bytes()).hexdigest() != digest:
                raise ValueError('Unrecognized header ' + path)
        cls.src = cls.tree / cfg.CACHES
        # This unit references no generated offsets. Drop only the include
        # for both controls and trial. Reject unexpected external symbols.
        include = '#include "assym.s"'
        source = cls.src.read_text()
        if source.count(include) != 1:
            raise ValueError('Unexpected assym.s include count')
        cls.src.write_text(source.replace(include, ''))
        cls.control = {mode: cls.build('T8103', mode) for mode in MODES}
        cfg.apply(str(HERE / 'cache-probe.patch'), cls.work, cls.env)

    @classmethod
    def assemble(cls, soc, *options):
        args = cls.command(soc, *options, '-DASSEMBLER', '-x', 'assembler-with-cpp')
        return cfg.run([*args, '-c', str(cls.src), '-o', 'cache.o'], cls.work, cls.env)

    @classmethod
    def build(cls, soc, *options):
        result = cls.assemble(soc, *options)
        if result.returncode:
            raise ValueError(result.stderr[:1700])
        return (cls.work / 'cache.o').read_bytes()

    def test_compile(self):
        for mode in MODES:
            with self.subTest(mode=mode):
                self.assertEqual(self.build('T8103', mode), self.control[mode])
                obj = self.build('T6000', mode, OPT)
                magic, cpu, _, kind = struct.unpack_from('<4I', obj)
                self.assertEqual((magic, cpu, kind), (0xfeedfacf, 0x100000c, 1))
                self.assertEqual(obj, self.control[mode])
                symbols = cfg.checked(['llvm-nm', 'cache.o'], self.work, self.env).splitlines()
                self.assertEqual({s.split()[-1] for s in symbols if s.split()[0] == 'U'}, UNDEFINED)
                for name in EXPECTED:
                    self.assertEqual(sum(s.endswith(' T ' + name) for s in symbols), 1)

    def test_single_range(self):
        self.build('T6000', MODES[1], OPT)
        listing = cfg.checked(['llvm-objdump', '--macho', '--disassemble', 'cache.o'],
                              self.work, self.env)
        body = listing.split(EXPECTED[2] + ':', 1)[1].split(EXPECTED[3] + ':', 1)[0]
        body = ' '.join(body.lower().split())
        # Save both interrupt state and the selected HID, then restore each.
        for step in ('cbz x1,', 'mrs x10, daif', 'msr daifset,', 'mrs x11, mpidr_el1',
                     'mrs x12, s3_0_c15_c4_1', 'mrs x12, s3_0_c15_c4_0',
                     'msr s3_0_c15_c4_1, x13', 'msr s3_0_c15_c4_0, x13',
                     'dsb sy', 'dc civac, x0', 'dsb sy',
                     'msr s3_0_c15_c4_1, x12', 'msr s3_0_c15_c4_0, x12',
                     'isb', 'msr daif, x10', 'ret'):
            self.assertIn(step, body)
            body = body.split(step, 1)[1]

    def test_requires_wrappers(self):
        result = self.assemble('T6000', MODES[1], OPT, '-UDARWIN_LAB_M1_BRINGUP')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('Cache probe needs the M1 lab wrappers', result.stderr)

    def test_rejections(self):
        dev = MODES[1]
        for soc, flags in [('T6000', [dev]), ('T8103', [dev, OPT]), ('T6000', [OPT]),
                           ('T6000', [dev, '-DSF_T6000_CACHE_PROBE=0']),
                           ('T6000', [dev, OPT, '-DARM64_BOARD_CONFIG_T8103']),
                           ('T6000', [dev, OPT, '-DRELEASE=1']),
                           ('T6000', [dev, OPT, '-DKASAN=1']),
                           ('T6000', [dev, OPT, '-DCONFIG_SPTM=1'])]:
            with self.subTest(soc=soc, flags=flags):
                result = self.assemble(soc, *flags)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn('m1_cache_helpers.inc', result.stderr)


if __name__ == '__main__':
    unittest.main()
