# SPDX-License-Identifier: MIT
"""The loader's wdt= watchdog across Aura's hand-off, before and after watchdog.py. No hardware."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

from watchdog import POLICY, startup, CALL, GATE, NEW_CALL, OWN, overlay

HERE = Path(__file__).resolve().parent
AURA = Path(os.environ['SF_AURA'])
SOURCE = (HERE.parent / 'm1-native-boot/b1/src/pdsf_boot.c').read_text()


class Watchdog(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.bin = Path(tmp.name)
        main = (AURA / 'src/main.c').read_text()
        start = main.index('static void watchdog_init(void)')
        (cls.bin / 'init.inc').write_text(main[start:main.index('\n}', start) + 2])
        start = main.index('    bool trial_armed = false;')
        end = main.index('    printf("Vectoring to next stage...', start)
        (cls.bin / 'handoff.inc').write_text(main[start:end])
        src = HERE.parent / 'm1-native-boot/b1/src'
        parser = (src / 'pdsf.c').read_text()
        strict, strict_parser = startup(SOURCE, parser)
        for name, text in (('release', SOURCE), ('lab', overlay(SOURCE)), ('startup', strict)):
            start = text.index('    if (cfg.wdt) {\n')
            block = text[start:text.index('\n    }\n', start) + 7]
            defines = ''.join(l + '\n' for l in text.splitlines() if l.startswith(('#define WDT_RESET_EN', '#define WDT_HZ')))
            own = (OWN if OWN in text else '').replace('wdt_arm(', 'pdsf_wdt_arm(')
            work = cls.bin / f'{name}.d'
            work.mkdir()
            (work / 'pdsf.c').write_text(strict_parser if name == 'startup' else parser)
            policy = POLICY if POLICY in text else ''
            (work / 'arm.inc').write_text(defines + own + '#include "pdsf.h"\n'
                'static int loader_arm(const char *config)\n{\n'
                '    struct pdsf_config cfg;\n    const char *err;\n'
                '    if (pdsf_config_parse(config, strlen(config), &cfg, &err)) return -2;\n' +
                policy + block.replace('wdt_arm(wdt_base', 'pdsf_wdt_arm(wdt_base') + '    return 0;\n}\n')
            subprocess.run(['cc', '-O2', '-Wall', '-Werror', '-I', work, '-I', cls.bin, '-I', src,
                            '-I', AURA / 'src', HERE / 'watchdog.c', work / 'pdsf.c', '-o', cls.bin / name], check=True)

    def handoff(self, name, version=2, seconds=60, trial=0, mode='normal'):
        config = 'bootargs=rd=md0\n' + ('' if seconds is None else f'wdt={seconds}\n')
        out = subprocess.check_output([self.bin / name, str(version), config, str(trial), mode], text=True, timeout=10)
        return tuple(map(int, out.split()))

    def test_release_loses_the_watchdog(self):
        self.assertEqual(self.handoff('release'), (4, 4, 0, 4, 0, 60))

    def test_lab_keeps_the_watchdog(self):
        self.assertEqual(self.handoff('lab'), (4, 4, 0, 4, 4, 60))

    def test_unrequested_is_unchanged(self):
        for name in ('release', 'lab'):
            self.assertEqual(self.handoff(name, seconds=0), (4, 4, 0, 4, 0, 178))

    def test_aura_overrides_timeout_at_handoff(self):
        for name in ('release', 'lab'):
            for opts in ({'trial': 1}, {'mode': 'resume'}):
                self.assertEqual(self.handoff(name, **opts), (4, 4, 0, 4, 4, 178))

    def test_startup_modes(self):
        for trial, seconds in ((0, 30), (0, 170), (1, 178)):
            self.assertEqual(self.handoff('startup', seconds=seconds, trial=trial), (4, 4, 0, 4, 4, seconds))
        for trial, seconds in ((0, 178), (1, 60), (0, None), (1, None)):
            self.assertEqual(self.handoff('startup', seconds=seconds, trial=trial)[2], -1)
        for seconds in (0, 29, 171, 177, 179, '60\nwdt=178'):
            self.assertEqual(self.handoff('startup', seconds=seconds)[2], -2)
        for mode in ('host', 'debug'):
            self.assertEqual(self.handoff('startup', mode=mode)[:3], (4, 0, -1))
        self.assertEqual(self.handoff('startup', mode='resume')[2], -1)
        self.assertEqual(self.handoff('startup', mode='resume', trial=1, seconds=178)[2], -1)

    def test_unknown_layout_refuses(self):
        for name in ('lab', 'startup'):
            self.assertEqual(self.handoff(name, version=0), (0, 0, -1, 0, 0, 0))
        self.assertEqual(self.handoff('startup', version=0, trial=1, seconds=178), (0, 0, -1, 0, 0, 0))

    def test_overlay_keeps_the_gate(self):
        text = overlay(SOURCE)
        self.assertEqual(text.count(GATE), 1)
        for bad in (SOURCE.replace(GATE, ''), SOURCE + CALL, text):
            with self.assertRaises(ValueError):
                overlay(bad)
        self.assertEqual(text.replace(NEW_CALL, CALL).replace('#include "wdt.h"\n', ''), SOURCE.replace(OWN, ''))


if __name__ == '__main__':
    unittest.main()
