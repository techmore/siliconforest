# SPDX-License-Identifier: MIT
"""Run the strict J314s hold in the ../j314s-m1n1 harness. Host process only."""
from contextlib import chdir
import multiprocessing
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / 'j314s-m1n1')]
import overlay
import test_m1n1 as base

RELEASE = (base.BOOT / 'b1/src/pdsf_boot.c').read_text()
MAGIC = 0x50444e4200000000


def compile_hold(name, *edits, stacks=False):
    """Compile the strict function, as the overlay places it, into NAME.so."""
    text = overlay.overlay(RELEASE, overlay.STRICT.read_text())
    strict = text[text.index('#define j314s_refuse('):text.index(overlay.NEXT)]
    for old, new in edits:
        if strict.count(old) != 1:
            raise ValueError(f'expected one {old!r}')
        strict = strict.replace(old, new)
    src = Path('src')
    (src / 'strict.inc').write_text(strict)
    (src / 'finish.inc').write_text(base.function(
        (HERE.parent / 't6000-stage/aura-hold.inc').read_text(), 'int sf_finish_hold('))
    (src / 'hold.inc').write_text((HERE / 'faults.inc').read_text())
    asm = (src / 'smp_asm.h').read_text()
    if asm.count('#define MAX_EL3_CPUS 1\n') != 1:
        raise ValueError('The stage 2 EL3 stack count changed')
    if stacks:
        (src / 'smp_asm.h').write_text(asm.replace('MAX_EL3_CPUS 1\n', 'MAX_EL3_CPUS MAX_CPUS\n'))
    try:
        subprocess.run(['clang', '-std=gnu11', '-O1', '-g', '-Wall', '-Wextra', '-Werror',
                        '-Wno-unused-parameter', '-Wno-sign-compare', '-Wno-unused-function',
                        # spin_table is a pointer in Aura and an array in m1n1.
                        '-Wno-pointer-bool-conversion',
                        '-Wno-pointer-to-int-cast', '-shared', '-fPIC', '-DPDSF_HOST',
                        'src/harness.c', str(base.BOOT / 'b1/src/pdsf.c'), '-o', f'{name}.so'],
                       check=True)
    finally:
        (src / 'smp_asm.h').write_text(asm)


class Hold(unittest.TestCase):
    copy = base.M1n1.copy

    @classmethod
    def setUpClass(cls):
        base.build()
        compile_hold('strict')
        cls.text = base.tree('27.3')
        cls.rows = base.inventory(cls.text, 10)
        cls.pmgr = base.translate(cls.text, base.regs(base.block(cls.text, 'pmgr'))[0][0])

    def hold(self, rows=None, fault='', library='strict', **options):
        Path('boot.log').write_bytes(b'')
        with mock.patch.dict(os.environ, HOLD_FAULT=fault):
            r = base.run(rows or self.copy(), self.pmgr, library, **options)
        self.log = Path('boot.log').read_text()
        return r

    def refused(self, r, message):
        self.assertEqual((r.init, r.hold), (0, -1))
        self.assertIn('J314s hold refused: ' + message, self.log)
        self.assertNotIn('secondary cores held\n', self.log)

    def untouched(self, r, cores=10):
        """No PMGR write, no reset vector write, no call."""
        self.assertEqual((r.writes, r.alive), (0, 1))
        self.assertEqual(set(r.rvbar[:cores]), {0x800000001})

    def uncommitted(self, r):
        """Cores may be running, but none was sent to the page."""
        self.assertNotIn(base.STUB, r.rvbar[:])
        self.assertEqual((any(r.target), any(r.ack), r.pending), (False, False, 0))

    def test_exactly_nine_held(self):
        for version in base.HASHES:
            with self.subTest(version=version):
                r = self.hold(base.inventory(base.tree(version), 10))
                self.assertEqual((r.init, r.hold, r.alive, r.pending), (0, 9, 0x3ff, 0))
                self.assertEqual(r.ack[:10], [0] + [MAGIC | i for i in range(1, 10)])
                self.assertEqual(r.rvbar[:10], [0x800000001] + [base.STUB] * 9)
                self.assertFalse(any(r.target))

    def test_partial_start_commits_no_core(self):
        for cpu in range(1, 10):
            with self.subTest(cpu=cpu):
                r = self.hold(self.copy(dead=[cpu]))
                self.refused(r, 'not every secondary core started')
                self.assertEqual(r.alive, 0x3ff & ~(1 << cpu))
                self.uncommitted(r)
        self.refused(self.hold(self.copy(dead=range(1, 10))), 'not every secondary core started')

    def test_startup_status_is_not_trusted(self):
        r = self.hold(fault='lost-core')
        self.refused(r, 'cpu 6 is in the wrong state')
        self.uncommitted(r)

    def test_inventory_must_be_ten(self):
        r = self.hold(self.copy()[:9])
        self.refused(r, 'cpu 9 does not match')
        self.untouched(r, 9)
        extra = base.CPU(10, 0x204, 0, 0, 0, 0, self.rows[9].impl + 0x100000)
        r = self.hold(self.copy() + [extra])
        self.refused(r, 'cpu 10 does not match')
        self.untouched(r)

    def test_missing_acknowledgement_is_never_forgotten(self):
        for cpu in range(1, 10):
            with self.subTest(cpu=cpu):
                r = self.hold(self.copy(mute=[cpu]))
                self.refused(r, f'cpu {cpu} did not acknowledge')
                self.assertEqual((r.pending, r.target[cpu]), (1, base.STUB + 8))
                # Earlier cores are in the page, later ones were never called.
                self.assertEqual([bool(a) for a in r.ack[1:10]], [i < cpu for i in range(1, 10)])
                self.assertEqual([bool(t) for t in r.target[:10]], [i == cpu for i in range(10)])

    def test_bad_acknowledgement_is_never_forgotten(self):
        for fault, message in (('wrong-ack', 'cpu 9 did not acknowledge'),
                               ('ack-lost', 'cpu 9 dispatch mismatch'),
                               ('redirected', 'cpu 9 dispatch mismatch'),
                               ('unretired', '9 secondary cores held, or a call is still pending')):
            with self.subTest(fault=fault):
                r = self.hold(fault=fault)
                self.refused(r, message)
                self.assertEqual((r.pending, r.target[9]), (1, base.STUB + 8))

    def test_preconditions(self):
        r = self.hold(self.copy(mute=[9]), fault='stale-ack')
        self.refused(r, 'cpu 9 has a stale acknowledgement')
        self.untouched(r)
        for fault, message in (('busy', 'a call is already pending'), ('bad-page', 'hold page')):
            with self.subTest(fault=fault):
                r = self.hold(fault=fault)
                self.refused(r, message)
                self.untouched(r)
        r = self.hold(chip=0x8103)
        self.refused(r, 'chip 0x8103')
        self.untouched(r)
        rows = self.copy(running=[1])
        r = self.hold(rows)
        self.refused(r, 'boot cpu 1')
        self.assertEqual(r.writes, 0)

    def test_no_second_attempt(self):
        r = self.hold(fault='twice')
        self.assertEqual((r.hold, r.writes), (-1, 18))
        self.assertIn('J314s hold refused: cpu 1 has a stale acknowledgement', self.log)

    def test_unexpected_el3(self):
        r = self.hold(el3=1)
        self.refused(r, 'unexpected EL3')
        self.untouched(r)
        # With a stack for every core m1n1 would start them all from EL3.
        compile_hold('el3', stacks=True)
        r = self.hold(library='el3', el3=1)
        self.refused(r, 'unexpected EL3')
        self.untouched(r)
        compile_hold('el3-unchecked', ('if (has_el3())', 'if (0)'), stacks=True)
        self.assertEqual(self.hold(library='el3-unchecked', el3=1).hold, 9)

    def test_checks_are_load_bearing(self):
        start = ('if (smp_start_secondaries())', 'if (smp_start_secondaries() && 0)')
        alive = ('if (smp_is_alive(cpu) != (cpu < PDSF_J314S_CPUS))', 'if (0)')
        stale = ('if (cpu && cpu < PDSF_J314S_CPUS &&', 'if (0 &&')
        # Without the startup result the liveness check still refuses.
        compile_hold('no-start', start)
        r = self.hold(self.copy(dead=[6]), library='no-start')
        self.refused(r, 'cpu 6 is in the wrong state')
        self.uncommitted(r)
        # Without both, five cores are in the page before the missing one is noticed.
        compile_hold('no-alive', start, alive)
        r = self.hold(self.copy(dead=[6]), library='no-alive')
        self.assertEqual((r.hold, sum(map(bool, r.ack))), (-1, 5))
        # Without the stale check a core that never acknowledged counts as held.
        compile_hold('no-stale', stale)
        r = self.hold(self.copy(mute=[9]), fault='stale-ack', library='no-stale')
        self.assertEqual((r.hold, r.pending), (9, 0))
        # Without the wait, retirement alone still refuses a missing acknowledgement.
        compile_hold('no-wait', ('while (read64(ack) != magic)', 'while (0)'))
        r = self.hold(self.copy(mute=[9]), library='no-wait')
        self.refused(r, 'cpu 9 dispatch mismatch')
        self.assertEqual(r.pending, 1)

    def test_overlay_keeps_the_gate(self):
        strict = overlay.STRICT.read_text()
        text = overlay.overlay(RELEASE, strict)
        body = base.function(text, overlay.ENTRY)
        self.assertLess(body.index(overlay.GATE), body.index('j314s_hold_secondaries('))
        self.assertEqual(text.count('j314s_hold_secondaries('), 2)
        # Undoing the two insertions gives the release source, so T8103 is unchanged.
        self.assertEqual(text.replace(strict + '\n', '').replace(overlay.STRICT_CALL, overlay.CALL),
                         RELEASE)
        self.assertNotIn('smp_forget_call', strict)
        late = RELEASE.replace(overlay.GATE, '').replace(overlay.CALL, overlay.CALL + overlay.GATE)
        for bad in (RELEASE.replace(overlay.GATE, ''), late, text,
                    RELEASE.replace('chip_id != T8103', 'chip_id != T8103 && chip_id != T6000')):
            with self.assertRaises(ValueError):
                overlay.overlay(bad, strict)


if __name__ == '__main__':
    multiprocessing.set_start_method('fork')
    with tempfile.TemporaryDirectory() as tmp, chdir(tmp):
        unittest.main()
