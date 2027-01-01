#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Build the pinned XNU board probe in temporary storage, without linking or booting."""
import os
from pathlib import Path
import re
import struct
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2] / 'tools'))
import t6000_kernel_config as cfg

OPT = '-DSF_T6000_BOARD_PROBE=1'
DEV = '-DDEVELOPMENT=1'


class Board(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.xnu = Path(os.environ['SF_T6000_XNU']).resolve(strict=True)
        cls.env = {'PATH': os.environ['PATH'], 'LC_ALL': 'C'}
        tmp = tempfile.TemporaryDirectory(prefix='t6000-board-')
        cls.addClassCleanup(tmp.cleanup)
        cls.work = Path(tmp.name).resolve()
        cls.tree = cfg.prepare(cls.xnu, cls.work, cls.env)
        cfg.apply(cfg.DIAGNOSTIC_PATCH, cls.work, cls.env)
        cls.probe = cls.work / 'board.c'
        cls.probe.write_text('#include <pexpert/arm64/board_config.h>\n#include <arm64/proc_reg.h>\n')
        cls.control = {soc: cls.macros(soc, DEV) for soc in cfg.CONFIGS}
        cfg.apply(str(HERE / 'board-probe.patch'), cls.work, cls.env)

    @classmethod
    def command(cls, soc, *options):
        cc = os.getenv('CLANG', 'clang')
        values = cfg.make_variables(os.getenv('MAKE', 'make'), cls.tree, soc, cls.work, cls.env)
        if cfg.board_macros(values['MACHINE_FLAGS']) != ['ARM64_BOARD_CONFIG_' + soc]:
            raise ValueError(f'Unexpected machine flags for {soc}')
        flags = [f for f in values['CFLAGS_ARM64'] + values['MACHINE_FLAGS']
                 if f.startswith(('-D', '-U', '-mcpu='))]
        resource = cfg.checked([cc, '-print-resource-dir'], cls.work, cls.env).strip()
        return [cc, '--target=arm64-apple-macos', '-nostdinc', '-DKERNEL', '-DKERNEL_PRIVATE',
                '-DXNU_KERNEL_PRIVATE', '-DMACH_KERNEL_PRIVATE', *flags, *options,
                *(f'-I{top / sub}' for sub in ('osfmk', 'pexpert', 'bsd', 'libkern', 'iokit', 'EXTERNAL_HEADERS')
                  for top in (cls.tree, cls.xnu)), '-isystem', resource + '/include']

    @classmethod
    def macros(cls, soc, *options):
        return cfg.checked([*cls.command(soc, *options), '-E', '-dM', str(cls.probe)], cls.work, cls.env)

    def test_original_macro_sets_unchanged(self):
        for soc in cfg.CONFIGS:
            self.assertEqual(self.control[soc], self.macros(soc, DEV))
        for name in cfg.PRIVATE:
            self.assertIn('#define ' + name + ' ', self.control['T6000'])

    def test_active_private_include_before_opt_in(self):
        # The unmodified AMCC path includes sched_prim.h, which requires a selected scheduler.
        options = cfg.master_options(self.tree, 'T6000', 'DEVELOPMENT', self.work, self.env)
        self.assertTrue(any('CONFIG_SCHED_TIMESHARE_CORE' in line for line in options))
        cmd = self.command('T6000', DEV, '-DCONFIG_SCHED_TIMESHARE_CORE=1')
        deps = cfg.checked([*cmd, '-M', '-MG', str(self.tree / cfg.INTEGRITY)], self.work, self.env)
        self.assertIn(cfg.PRIVATE_HEADER, deps.split())

    def test_start_and_cache_still_blocked(self):
        # No generated structure offsets for preprocessing, just like the existing inventory.
        (self.work / 'assym.s').touch()
        cc = self.command('T6000', DEV, OPT, '-I' + str(self.work), '-DASSEMBLER')
        for path, guard in [(cfg.START, 'm1_progress_entry.inc'), (cfg.CACHES, 'm1_cache_helpers.inc')]:
            with self.subTest(path=path):
                result = cfg.run([*cc, '-E', '-x', 'assembler-with-cpp', str(self.tree / path)],
                                 self.work, self.env)
                errors = [line for line in result.stderr.splitlines() if 'error:' in line]
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(len(errors), 1, result.stderr)
                self.assertIn(guard, errors[0])

    def test_refuse_other_modes(self):
        for options in [(OPT,), (OPT, DEV, '-DRELEASE=1'), (OPT, DEV, '-DKASAN=1'),
                        (OPT, DEV, '-DCONFIG_SPTM=1'), (OPT, DEV, '-UDARWIN_LAB_M1_BRINGUP'),
                        (OPT, DEV, '-DARM64_BOARD_CONFIG_T8103'), ('-DSF_T6000_BOARD_PROBE=0', DEV)]:
            with self.subTest(options=options):
                result = cfg.run([*self.command('T6000', *options), '-E', str(self.probe)], self.work, self.env)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn('error: "T6000 board probe requires', result.stderr)

    def test_compile_public_configuration(self):
        check = self.work / 'geometry.c'
        check.write_text(self.probe.read_text() + """
_Static_assert(HAS_CTRR && HAS_IOA, "hardware facts");
_Static_assert(MAX_CPUS == 20 && MAX_CPU_CLUSTERS == 6 && MAX_CPU_CLUSTER_PHY_ID == 10, "topology");
_Static_assert((TCR_IPS_VALUE >> TCR_IPS_SHIFT) == 3, "42-bit translation");
unsigned long sf_board_ips(void) { return TCR_IPS_VALUE; }
""")
        for mode in (DEV, '-DDEBUG=1'):
            with self.subTest(mode=mode):
                names = set(re.findall(r'^#define (\w+)', self.macros('T6000', mode, OPT), re.M))
                self.assertFalse(set(cfg.PRIVATE) & names)
                self.assertEqual({m for m in names if cfg.BOARD_MACRO.fullmatch(m)}, {'ARM64_BOARD_CONFIG_T6000'})
                for src in (check, self.tree / cfg.INTEGRITY):
                    obj = src.with_suffix('.o')
                    cfg.checked([*self.command('T6000', mode, OPT), '-c', str(src), '-o', str(obj)],
                                self.work, self.env)
                    magic, cpu, _, kind = struct.unpack_from('<4I', obj.read_bytes())
                    self.assertEqual((magic, cpu, kind), (0xfeedfacf, 0x100000c, 1))


if __name__ == '__main__':
    unittest.main()
