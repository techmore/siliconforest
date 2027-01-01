# SPDX-License-Identifier: MIT
"""Check placement and preserve every original source line in the pinned XNU."""
from pathlib import Path
import shutil
import subprocess
import json
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
KERN = Path('src/Kernel/xnu/bsd/kern')


class GuardPlacement(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        source = subprocess.check_output(
            ['nix-instantiate', '--eval', '--strict', '--json', '--expr',
             '(import ./default.nix).src.outPath'], cwd=HERE)
        cls.original = Path(json.loads(source)) / KERN
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.kern = Path(temp.name) / KERN
        cls.kern.mkdir(parents=True)
        for name in ('mach_loader.c', 'ubc_subr.c'):
            shutil.copyfile(cls.original / name, cls.kern / name)
        subprocess.run(['patch', '--batch', '--fuzz=0', '-p1', '-i',
                        HERE / 'fail-closed.patch'], cwd=temp.name, check=True)

    def check_guard(self, unit, code, before, after):
        name = unit + '.c'
        text = (self.kern / name).read_text()
        guard = ('\tif (!sf_lab_entitlement_provider_present()) {\n'
                 '\t\tprintf("T6000 lab: missing AMFI/CoreEntitlements provider, '
                 f'denying {unit} request\\n");\n'
                 f'\t\treturn {code};\n'
                 '\t}\n\n')
        self.assertEqual(text.count(guard), 1)
        i = text.index(guard)
        self.assertIn(before, text[:i])
        self.assertIn(after, text[i:])
        stripped = text.replace(guard, '').replace('#include "sf_lab_provider.h"\n', '')
        self.assertEqual(stripped, (self.original / name).read_text())

    def test_loader(self):
        self.check_guard('mach_loader', 'LOAD_PROTECT', 'MH_CIGAM_64',
                         'if (depth > 2)')

    def test_blob(self):
        self.check_guard('ubc_subr', 'EPERM', '*ret_blob = NULL;',
                         'error = cs_blob_init_validated(addr, size, &tmp_blob, &cd);')


if __name__ == '__main__':
    unittest.main()
