# SPDX-License-Identifier: MIT
"""EL2 page to the launchd denial as a J314s core, its controls, and the counter model alone. QEMU TCG."""
import functools
import json
import os
from pathlib import Path
from struct import unpack_from
import unittest

import first_core as fc
from first_core import COLD, CONTROLS, ICESTORM, LIMIT, Counters, ct

KERNEL, KC, ROOT, REPLAY, KNOWN = (Path(os.environ['SF_' + n]).resolve() for n in
                                   ('KERNEL', 'KC', 'ROOT', 'REPLAY', 'BOOT'))
# What check.py adds while it steps through common_start. The page's path serves that code instead.
STEPPED = {'before_common_start', 'tables', 'physical', 'virtual', 'mmu_enabled', 'register', 'read_pc', 'read',
           'write', 'frame_size', 'prologue_pc'}


@functools.cache
def boot():
    ct.pinned(REPLAY, KERNEL, KC, ROOT)
    return fc.Boot(KERNEL, KC, ROOT)


class FirstCore(unittest.TestCase):
    maxDiff = None

    def check_denial(self, run):
        """Every field shared with the earlier boot record of this pair is equal, enforcement included."""
        known = json.loads(KNOWN.read_text())
        pair = boot().lab.pair
        self.assertEqual((known['kernel'], known['collection']), (pair['kernel_sha256'], pair['collection_sha256']))
        expected = {k: v for k, v in known['runs'][0].items() if k not in STEPPED}
        self.assertEqual({k: run.get(k) for k in expected}, expected)
        self.assertEqual((run['stop'], run['readonly_root'], run['md0_flags']), ('LAUNCHD_LOAD_PROTECT', True, '0x3'))
        self.assertEqual(set(run['enforcement'].values()), {1})
        self.assertFalse(run['userspace_started'])
        self.assertGreater(run['counters']['live_pairs'], 0)

    def test_page_to_launchd_denial(self):
        for seed in ct.check.RESET_VALUES:
            with self.subTest(seed=hex(seed)):
                run = boot().run(seed)
                self.check_denial(run)
                self.assertEqual((run['midr'], run['el2']['VPIDR_EL2']), (hex(ICESTORM),) * 2)
                self.assertEqual((run['at_entry'], run['after_kernel']), (hex(seed & ~(3 << 24)), '0x0'))

    def test_page_without_sprr_and_amx(self):
        self.check_denial(boot().run(0, flags=0))

    def test_without_counters_stops_at_first_counter(self):
        """Without the model, QEMU faults at the first PMC access after PMCR0."""
        with self.assertRaisesRegex(ValueError, f'XNU exception at EL1, .* after 0 counter accesses, '
                                                f'ESR 0x2000000 ELR {boot().lab.site + Counters(boot().lab.site).counter_sites[0]:#x}$'):
            boot().run(0, counters=False)

    def test_other_inputs_are_refused(self):
        with self.assertRaisesRegex(ValueError, 'Other inputs'):
            ct.pinned(REPLAY, KERNEL, KC, KERNEL)


class CounterModel(unittest.TestCase):
    """The accepted sequence, fed with the instructions this kernel really has at those addresses."""

    def setUp(self):
        self.model = Counters(boot().lab.site)
        self.regs = [0] * 34
        self.regs[16:18] = CONTROLS

    def word(self, pc):
        lab = boot().lab
        at = pc - lab.slide + boot().to_phys - lab.lay['guest_base']
        return unpack_from('<I', lab.image, at)[0]

    def step(self, **change):
        n, pc = self.model.count, self.model.site + self.model.expected()[0]
        regs = list(self.regs)
        regs[19], regs[20] = n >> 1, 100 + n
        if n == 32:
            regs[13] = fc.BP_RESET | 4
        for name, value in change.items():
            if name == 'x19':
                regs[19] = value
        return self.model.serve(change.get('pc', pc), change.get('word', self.word(pc)), regs)

    def advance(self, count):
        while self.model.count < count:
            self.step()

    def test_sequence_and_limit(self):
        self.assertEqual(self.step(), (22, 0))          # PMCR0 reads as disabled
        self.advance(COLD)
        self.assertEqual(self.step(), (19, 102))        # PMC0 and PMC1 continue from what XNU wrote
        self.assertEqual(self.step(), (20, 104))
        self.assertEqual(self.model.finished()['live_pairs'], 1)
        self.advance(LIMIT)
        self.assertEqual(self.model.finished()['live_pairs'], 512)
        with self.assertRaisesRegex(ValueError, 'Too many live counter reads'):
            self.step()

    def test_every_position_refuses_others(self):
        for n in range(COLD + 2):
            self.advance(n)
            pc = self.model.site + self.model.expected()[0]
            word = self.word(pc)
            bad = [dict(pc=pc + 4), dict(word=word ^ 1), dict(word=word ^ 1 << 21), dict(word=word ^ 1 << 8)]
            bad += [dict(pc=p, word=self.word(p)) for p in self.model.sites - {pc}]
            if n < 20:
                bad.append(dict(x19=(n >> 1) + 1))
            for change in bad:
                with self.subTest(access=n, **change), self.assertRaises(ValueError):
                    self.step(**change)
            self.assertEqual(self.model.count, n)

    def test_incomplete_or_wrong_state_fails(self):
        for count in (0, 20, COLD, COLD + 1):
            self.advance(count)
            with self.subTest(count=count), self.assertRaisesRegex(ValueError, 'stopped after'):
                self.model.finished()
        self.step()
        self.model.finished()
        for name, value in (('pmcr0', 0), ('pmcr1', 0), ('bp_ret', 0), ('pmc', [0] * 10)):
            with self.subTest(name), self.assertRaises(ValueError):
                old = getattr(self.model, name)
                setattr(self.model, name, value)
                try:
                    self.model.finished()
                finally:
                    setattr(self.model, name, old)


if __name__ == '__main__':
    unittest.main()
