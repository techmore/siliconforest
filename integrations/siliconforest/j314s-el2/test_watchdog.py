# SPDX-License-Identifier: MIT
"""The loader's wdt= watchdog across Aura's hand-off, before and after watchdog.py. No hardware."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

from watchdog import CALL, GATE, NEW_CALL, OWN, overlay

HERE = Path(__file__).resolve().parent
AURA = Path(os.environ['SF_AURA'])
SOURCE = (HERE.parent / 'm1-native-boot/b1/src/pdsf_boot.c').read_text()


class Watchdog(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.bin = Path(tmp.name)
        for name, text in (('release', SOURCE), ('lab', overlay(SOURCE))):
            start = text.index('    if (cfg.wdt) {\n')
            block = text[start:text.index('\n    }\n', start) + 7]
            defines = ''.join(l + '\n' for l in text.splitlines() if l.startswith(('#define WDT_RESET_EN', '#define WDT_HZ')))
            # The loader's own function shares its name with the one in wdt.c.
            own = (OWN if OWN in text else '').replace('wdt_arm(', 'pdsf_wdt_arm(')
            work = cls.bin / f'{name}.d'
            work.mkdir()
            (work / 'arm.inc').write_text(defines + own + 'static int loader_arm(unsigned seconds)\n{\n'
                '    struct { u32 wdt; } cfg = {seconds};\n' + block.replace('wdt_arm(wdt_base', 'pdsf_wdt_arm(wdt_base') +
                '    return 0;\n}\n')
            subprocess.run(['cc', '-O2', '-Wall', '-Werror', '-I', work, '-I', AURA / 'src', HERE / 'watchdog.c',
                            '-o', cls.bin / name], check=True)

    def handoff(self, name, version=2, seconds=60, trial=0):
        out = subprocess.check_output([self.bin / name, str(version), str(seconds), str(trial)], text=True, timeout=10)
        boot, arm, armed, after, alarm = out.split()
        return int(boot), int(arm), int(armed, 16), int(after, 16), int(alarm)

    def test_aura_calls(self):
        """The model's order is the one in the pinned main.c."""
        text = (AURA / 'src/main.c').read_text()
        self.assertEqual(text.count('else if (!aura_trial_enabled())\n        wdt_disarm_boot();'), 1)
        self.assertIn('else if (!aura_trial_enabled() && !aura_debug_enabled() && wdt_arm_boot())', text)
        self.assertLess(text.index('wdt_disarm_boot();'), text.index('next_stage.entry(next_stage.args[0]'))

    def test_release_loses_the_watchdog(self):
        self.assertEqual(self.handoff('release'), (0, 0, 4, 0, 60))

    def test_lab_keeps_the_watchdog(self):
        self.assertEqual(self.handoff('lab'), (0, 0, 4, 4, 60))

    def test_unrequested_is_unchanged(self):
        for name in ('release', 'lab'):
            self.assertEqual(self.handoff(name, seconds=0)[1:4], (0, 4, 0))

    def test_trial_is_unchanged(self):
        for name in ('release', 'lab'):
            self.assertEqual(self.handoff(name, trial=1)[1:], (0, 4, 4, 60))

    def test_unknown_layout_refuses(self):
        """Aura will not arm a version it does not know. The loader then stops before XNU."""
        self.assertEqual(self.handoff('lab', version=1)[:3], (-1, -1, 0))

    def test_overlay_keeps_the_gate(self):
        text = overlay(SOURCE)
        self.assertEqual(text.count(GATE), 1)
        for bad in (SOURCE.replace(GATE, ''), SOURCE + CALL, text):
            with self.assertRaises(ValueError):
                overlay(bad)
        self.assertEqual(text.replace(NEW_CALL, CALL).replace('#include "wdt.h"\n', ''), SOURCE.replace(OWN, ''))


if __name__ == '__main__':
    unittest.main()
