# SPDX-License-Identifier: MIT
import json
from pathlib import Path
import re
import subprocess
import unittest

HERE = Path(__file__).resolve().parent


class Preflight(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        source = subprocess.check_output(
            ['nix-instantiate', '--eval', '--strict', '--json', '--expr',
             '(import ./default.nix).src.outPath'], cwd=HERE)
        cls.xnu = Path(json.loads(source)) / 'src/Kernel/xnu'
        cls.code = (HERE / 'preflight.c').read_text()

    def test_direct_calls(self):
        # Include monitor-only and MTE code so header/source changes demand review.
        calls = set()
        for component in ('bsd', 'iokit', 'libkern', 'osfmk', 'security'):
            for path in (self.xnu / component).rglob('*'):
                if path.suffix in ('.c', '.cpp', '.h') and path.is_file():
                    calls.update(re.findall(r'\bamfi->([\w.]+)\s*\(', path.read_bytes().decode(errors='ignore')))
        required = set(re.findall(r'^\s*NEED\(([\w.]+)\)', self.code, re.M))
        alternatives = {'OSEntitlements.adjustContextWithMonitor',
                        'OSEntitlements.adjustContextWithoutMonitor',
                        'has_mte_opt_out', 'has_mte_soft_mode'}
        self.assertEqual(calls, required | alternatives)
        self.assertIn('OSEntitlements.adjustContext', required)

    def test_no_publication(self):
        self.assertNotIn('_register(', self.code)
        self.assertNotRegex(self.code, r'\b(?:amfi|libCoreEntitlements)\s*=(?!=)')
        self.assertNotRegex(self.code, r'return\s+(NULL|0|true|KERN_SUCCESS)\b')
        self.assertTrue(self.code.rstrip().endswith(
            'return "unverified CE V2 and placeholder TrustCache runtime";\n}'))

    def test_pinned_blockers(self):
        tc = (self.xnu / 'EXTERNAL_HEADERS/TrustCache/API.h').read_text()
        self.assertIn('runtime->tcr_private = (void *)0;', tc)
        self.assertIn('mutableRuntime->tcmr_private = (void *)0;', tc)
        ce = (self.xnu / 'EXTERNAL_HEADERS/CoreEntitlements/V2/API.h').read_text()
        self.assertRegex(ce, r'typedef struct _CEKernelAPI\s+CEKernelAPI_t;')


if __name__ == '__main__':
    unittest.main()
