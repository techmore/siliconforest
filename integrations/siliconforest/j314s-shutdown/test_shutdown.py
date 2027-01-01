# SPDX-License-Identifier: MIT
"""Stop Aura's real storage driver on a fake ANS, with the pinned nvme.c and the patched one."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import re
import subprocess
import unittest

STARTS = START_OK, NO_HELLO, BAD_BOOT_STATUS, NEVER_READY, LOST_CREATE = range(5)
NO_DELETE_SQ, NO_DELETE_CQ, NO_SHST, NO_DISABLE, NO_AP_ACK, NO_SLEEP_ACK, CRASH, LOST_READ = (1 << i for i in range(8))
RESETS, GATED, NO_DOMAIN, OTHER_DOMAIN, OTHER_ONLY, RUN_STUCK, NO_EFFECT = range(7)
NOT_ESTABLISHED = GATED, NO_DOMAIN, OTHER_DOMAIN, OTHER_ONLY, RUN_STUCK
# Every other chip that reaches this code, with its storage power domain in the Linux tree where
# there is one. The name decides only which of the two reset calls finds something.
OTHERS = {'6001': 'ANS2', '6002': 'ANS2', '6020': 'ANS2', '6021': 'ANS2', '6022': 'ANS2', '8103': 'ANS2',
          '8112': 'ANS', '8122': 'ANS', '6030': 'ANS', '6031': 'ANS', '6032': 'ANS', '6034': 'ANS'}


def run(build, start=START_OK, stop=0, reset=RESETS, chip='6000', domain='ANS2'):
    result = subprocess.run([str(x) for x in (OPTIONS.programs / build, chip, domain, start, stop, reset)],
                            capture_output=True, text=True, timeout=120)
    if result.returncode:
        raise AssertionError(f'{build} {chip} {start} {stop} {reset}: {result.returncode}\n{result.stderr[-2000:]}')
    return json.loads(result.stdout), result.stderr


def sweep(build, cases):
    with ThreadPoolExecutor() as pool:
        return [r for r, _ in pool.map(lambda case: run(build, **case), cases)]


class Shutdown(unittest.TestCase):
    def check(self, r, refused, case):
        """Refused and everything kept until reboot, or handed on with everything given back.
        The caller keeps the buffer of a lost read either way, as the Rust reader does."""
        lost = 1 if case.get('stop', 0) & LOST_READ else 0
        want = (0, 0, r['owned'], 0) if refused else (1, 1, lost, 1)
        with self.subTest(**case):
            self.assertEqual((r['shutdown'], r['again'], r['kept'], r['next']), want)
            self.assertEqual(r['late_hits'], 0)

    def test_missing_acknowledgements_alone_do_not_refuse(self):
        # Every combination, with a reset that works.
        cases = [dict(stop=s) for s in range(256)]
        for case, r in zip(cases, sweep('overlay', cases)):
            self.check(r, False, case)
            self.assertEqual((r['resets'], r['resets_while_running'], r['late_writes']), (1, 0, 0), case)

    def test_stop_and_reset_are_mandatory(self):
        # A complete set of acknowledgements does not stand in for either.
        cases = [dict(stop=s, reset=m) for m in NOT_ESTABLISHED for s in range(256)]
        for case, r in zip(cases, sweep('overlay', cases)):
            self.check(r, True, case)
            self.assertGreaterEqual(r['owned'], 9, case)

    def test_reasons(self):
        for reset, text in ((GATED, 'ANS was not reset'), (NO_DOMAIN, 'ANS was not reset'),
                            (RUN_STUCK, 'ANS did not stop')):
            _, log = run('overlay', reset=reset)
            self.assertIn(text, log)
            self.assertIn('refusing shutdown after setup failure; reboot required', log)
            self.assertNotIn('shutdown done', log)
        self.assertIn('will not reset disabled device 0.ANS2', run('overlay', reset=GATED)[1])

    def test_pinned_source_hides_the_failure(self):
        cases = [dict(stop=s, reset=m) for m in NOT_ESTABLISHED for s in range(256)]
        results = sweep('pinned', cases)
        for case, r in zip(cases, results):
            self.assertEqual((r['shutdown'], r['again']), (1, 1), case)
        # The late completion of a lost command lands in a queue that was already freed.
        r, log = run('pinned', stop=NO_DELETE_SQ | NO_DISABLE, reset=GATED)
        self.assertIn('shutdown done', log)
        self.assertGreater(r['late_hits'], 0)
        r, _ = run('overlay', stop=NO_DELETE_SQ | NO_DISABLE, reset=GATED)
        self.assertEqual((r['late_writes'], r['late_hits'], r['shutdown']), (1, 0, 0))
        print(f"pinned: {len(results)} unestablished stops reported as done, "
              f"{sum(r['late_hits'] > 0 for r in results)} with late writes to freed memory")

    def test_failed_start(self):
        for start in STARTS[1:]:
            for reset in (RESETS, *NOT_ESTABLISHED):
                case = dict(start=start, reset=reset)
                with self.subTest(**case):
                    pinned, overlay = run('pinned', **case)[0], run('overlay', **case)[0]
                    self.assertEqual((pinned['started'], overlay['started']), (0, 0))
                    self.assertEqual((pinned['shutdown'], pinned['kept']), (1, 0))
                    # No HELLO: Aura neither stops nor resets ANS, which still runs.
                    refused = start == NO_HELLO or reset != RESETS
                    self.check(overlay, refused, case)
                    # Six queue buffers, and three that the firmware asked for after its HELLO.
                    self.assertEqual(overlay['kept'], (6 if start == NO_HELLO else 9) if refused else 0)

    def test_same_register_writes_when_accepted(self):
        cases = [dict(stop=s) for s in range(256)]
        for case, old, new in zip(cases, sweep('pinned', cases), sweep('overlay', cases)):
            self.assertEqual((new['writes'], new['reads']), (old['writes'], old['reads'] + 1), case)

    def test_other_chips_are_unchanged(self):
        cases = [dict(chip=c, domain=d, stop=s, reset=m) for c, d in OTHERS.items() for m in range(7)
                 for s in (0, NO_SHST, NO_SLEEP_ACK, CRASH, NO_DELETE_SQ | NO_DISABLE, 127, 255)]
        cases += [dict(chip=c, domain=d, start=s, reset=m) for c, d in OTHERS.items() for m in range(7)
                  for s in STARTS[1:]]
        old, new = sweep('pinned', cases), sweep('overlay', cases)
        for case, a, b in zip(cases, old, new):
            self.assertEqual(a, b, case)  # includes a digest of every register access
            self.assertEqual(b['shutdown'], 1, case)

    def test_limit_an_ignored_reset_is_not_seen(self):
        # pmgr_reset() does not read anything back, so this one still passes as a reset.
        r, _ = run('overlay', reset=NO_EFFECT)
        self.assertEqual((r['shutdown'], r['resets']), (1, 0))

    def test_restore_trees_match_the_model(self):
        if not OPTIONS.trees:
            self.skipTest('--trees names no Aurora tree collection')
        trees = sorted(OPTIONS.trees.glob('extracted/*/t6000-j314s.txt'))
        self.assertEqual(len(trees), 4)
        for path in trees:
            text = path.read_text()
            self.assertIn('compatible = [arm-io,t6000]', text)
            for name, index, base in ('ans', 0, 0x18f400000), ('ans', 3, 0x193cc0000), \
                                     ('sart-ans', 0, 0x193c50000), ('pmgr', 0, 0x8e080000):
                start = text.index(f'\n        {name} {{\n')
                node = text[start:text.index('\n        }', start)]
                reg = re.search(r'\n            reg = \[(.*?)\]', node, re.S).group(1)
                self.assertEqual(int(re.findall(r'addr = (0x\w+)', reg)[index], 16), base, path)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--programs', type=Path, required=True)
    parser.add_argument('--trees', type=Path)
    OPTIONS, rest = parser.parse_known_args()
    unittest.main(argv=['test_shutdown.py'] + rest)
