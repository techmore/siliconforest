"""Run the lab entry and the existing dispatch on the same bytes. QEMU user mode, no hardware."""
import os
from pathlib import Path
import re
import subprocess
import unittest

BIN, FIX, QEMU = Path(os.environ['SF_BIN']), Path(os.environ['SF_FIXTURES']), os.environ['SF_QEMU']
POLICIES = 'audit', 'enforce'
REFUSAL = 'this stage boots T8103 only (chip 0x6000)'
LOADER = 'PDSF: SiliconForest payload at 0x10001001000'
ENTER = 'J314s lab: verified payload, entering the stop-only diagnostic'
PAGE, GIB, TREE = 0x4000, 1 << 30, 0x800000
RAM = 64 << 20


def run(stage, policy, payload='signed', tree='j314s', again=False, **changes):
    binary = BIN / f'{stage}-{policy}'
    env = dict(line.split('=') for line in Path(f'{binary}.env').read_text().split())
    env |= {'SF_' + k.upper(): str(v % (1 << 64)) for k, v in changes.items()}
    cmd = [QEMU, '-cpu', 'max', binary, FIX / f'{tree}.adt', FIX / payload]
    return subprocess.run(cmd + ['again'] * again, env=env, capture_output=True, text=True,
                          timeout=30)


class DiagnosticEntry(unittest.TestCase):
    def stops(self, outcome, **args):
        """The diagnostic ran, reported this outcome and is in its own loop. Nothing else ran."""
        for policy in POLICIES:
            with self.subTest(policy=policy, **args):
                p = run('diagnostic', policy, **args)
                self.assertEqual((p.returncode, p.stderr), (42, ''), p.stdout[-800:])
                head, tail = p.stdout.split(ENTER + '\n')
                self.assertEqual(tail, f'@stopped J314S_DIAGNOSTIC {outcome} SF_STOPPED\n'
                                       '@result entry=(nil)\n')
                head, calls = head.split('Checking for payloads...\n')
                self.assertIn('secboot: payloads: verified', calls)
                self.assertNotIn('\n@', calls)
                self.assertNotIn('PDSF', calls)

    def returns(self, text=None, **args):
        """The lab entry did nothing: the log is the one of the existing dispatch."""
        for policy in POLICIES:
            with self.subTest(policy=policy, **args):
                p, old = run('diagnostic', policy, **args), run('entry', policy, **args)
                self.assertEqual((p.returncode, p.stderr), (0, ''), p.stdout[-800:])
                self.assertEqual(p.stdout, old.stdout)
                self.assertNotIn('J314s lab', p.stdout)
                self.assertNotIn('@stopped', p.stdout)
                self.assertRegex(p.stdout, r'@result entry=\(nil\)\n')
                if text:
                    self.assertIn(text, p.stdout)

    def test_reaches_diagnostic(self):
        self.stops('LAYOUT_MATCH')
        self.stops('LAYOUT_MATCH', payload='signed-end')

    def test_existing_dispatch_refuses_the_same_bytes(self):
        for policy in POLICIES:
            log = run('entry', policy).stdout
            self.assertLess(log.index(LOADER), log.index(REFUSAL))

    def test_layout_rejections_also_stop(self):
        for tree, outcome in [('bad-dram', 'DRAM'), ('small-dram', 'DRAM'), ('bad-soc', 'SOC'),
                              ('bad-aic', 'AIC'), ('bad-uart', 'UART'), ('bad-wdt', 'WDT'),
                              ('bad-topology', 'CPU_TOPOLOGY'), ('nine-cpus', 'CPU_COUNT')]:
            self.stops(outcome, tree=tree)

    def test_other_chip_or_board(self):
        for tree, chip in [('t6001', '0x6001'), ('t6020', '0x6020'), ('no-chip', '0xffffffff'),
                           ('long-chip', '0xffffffff')]:
            self.returns(f'this stage boots T8103 only (chip {chip})', tree=tree)
        for tree in 'j316s', 'no-board', 'long-board', 'target-j316s', 'target-long':
            self.returns(REFUSAL, tree=tree)

    def test_t8103_path_unchanged(self):
        self.returns('config and kernel records are both needed', tree='t8103',
                     payload='signed-end')

    def test_unverified(self):
        for payload, verdict in [('unsigned', 'unsigned'), ('altered', 'bad-signature'),
                                 ('altered-signature', 'bad-signature'),
                                 ('truncated', 'bad-signature'), ('other-key', 'unknown-key'),
                                 ('test-key', ''), ('wrong-form', '')]:
            self.returns(f'secboot: payloads: {verdict}', payload=payload)
            for policy in POLICIES:
                self.assertNotIn('payloads: verified', run('diagnostic', policy, payload).stdout)

    def test_verified_but_not_a_complete_list(self):
        self.returns('damaged record list', payload='signed-damaged')
        for payload in 'signed-no-end', 'end-outside':
            self.returns('damaged record list', payload=payload)
        for payload in 'signed-other', 'records-outside', 'signed-none', 'none':
            self.returns(payload=payload)

    def test_boot_argument_bounds(self):
        """Each change alone leaves the good case. The tree stays readable for Aura."""
        self.stops('LAYOUT_MATCH', revision=1)
        self.stops('LAYOUT_MATCH', base=PAGE, virt=PAGE, size=-PAGE)
        self.stops('LAYOUT_MATCH', size=15 * GIB)
        for change in [dict(revision=0), dict(revision=4),
                       dict(base=-PAGE, virt=-PAGE), dict(base=8, virt=8), dict(size=8),
                       dict(size=-RAM), dict(size=32 * GIB), dict(size=-RAM - PAGE),
                       dict(base=33 * GIB, virt=33 * GIB),
                       # The payload or the heap start outside RAM.
                       dict(size=-(RAM - 0x1000000)), dict(top=-PAGE), dict(top=RAM),
                       dict(base=0x1004000, virt=0x1004000, size=-0x1004000),
                       # A tree that is not the one Aura read, or not in RAM.
                       dict(devtree=8), dict(devtree=-PAGE), dict(virt=PAGE), dict(devtree=RAM),
                       dict(devtree=-TREE - 8), dict(devtree=1 << 63),
                       dict(tree_size=(4 << 20) + 1),
                       # A tree that reaches into the payload, or past the end of RAM.
                       dict(tree_size=RAM - TREE + 1)]:
            self.returns(**change)

    def test_tree_placement(self):
        """Aura reads the same tree as the boot arguments name. Only its place is wrong."""
        above, near = 48 << 20, 0x1000000 - 0x200000
        self.stops('LAYOUT_MATCH', place=above)
        self.stops('LAYOUT_MATCH', place=near, tree_size=0x200000)
        for change in [dict(base=0x804000, virt=0x804000, size=-0x804000),  # below RAM
                       dict(place=above, size=(40 << 20) - RAM),  # above RAM
                       dict(place=above, size=above + 0x4000 - RAM, tree_size=0x4001),
                       dict(place=near, tree_size=0x201001),  # reaches one byte into the payload
                       # RAM starts above the payload, with the tree inside it.
                       dict(place=above, base=0x1004000, virt=0x1004000, size=-0x1004000)]:
            self.returns(**change)

    def test_repeat_is_refused(self):
        for policy in ('audit',):
            p = run('diagnostic', policy, 'unsigned', again=True)
            self.assertTrue(p.stdout.endswith('@again -1 entry=(nil)\n'), p.stdout)


if __name__ == '__main__':
    unittest.main()
