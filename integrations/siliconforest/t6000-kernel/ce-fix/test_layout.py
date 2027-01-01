#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Check which consumers see the pinned XNU layouts. No replacement CE types."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

PATCH = Path(__file__).resolve().with_name('opaque-pmap.patch')
HEADER = 'osfmk/vm/pmap_cs.h'
IMPLEMENTATIONS = ('osfmk/arm/pmap/pmap.c', 'bsd/kern/code_signing/ppl.c')
BOARD = '-DARM64_BOARD_CONFIG_T6000=1'
NEED = '-DSF_PMAP_CS_NEEDS_LAYOUT=1'


def preprocess(header, *flags):
    # Isolate only the declarations, leaving all field tokens unexpanded.
    start = header.index('#include <libkern/coretrust/coretrust.h>')
    end = header.index('typedef struct pmap_cs_lookup_results', start)
    body = header[header.index('\n', start):end]
    return subprocess.check_output([os.getenv('CLANG', 'clang'), '-x', 'c', '-E', '-P', '-nostdinc',
                                    *flags, '-'], text=True, input=body, timeout=20).strip()


class Layout(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        xnu = Path(os.environ['SF_T6000_XNU']).resolve(strict=True)
        task = tempfile.TemporaryDirectory(prefix='pmap-layout-')
        cls.addClassCleanup(task.cleanup)
        work = Path(task.name)
        cls.tree = work / 'src/Kernel/xnu'
        for name in (HEADER, *IMPLEMENTATIONS):
            dest = cls.tree / name
            dest.parent.mkdir(exist_ok=True, parents=True)
            shutil.copyfile(xnu / name, dest)
        cls.original = (xnu / HEADER).read_text()
        subprocess.run(['git', 'apply', str(PATCH)], cwd=work, check=True,
                       env={**os.environ, 'GIT_CEILING_DIRECTORIES': str(work.parent)})
        cls.updated = (cls.tree / HEADER).read_text()

    def test_full_definitions_for_layout_owners(self):
        for name in IMPLEMENTATIONS:
            src = (self.tree / name).read_text()
            self.assertIn('#define SF_PMAP_CS_NEEDS_LAYOUT 1', src[:src.index('#include')])
        original = preprocess(self.original, BOARD)
        for field in ('profile_ctx_storage', 'entitlements_ctx_storage', 'core_entitlements_ctx'):
            self.assertIn('CEContext_t ' + field + ';', original)
        self.assertEqual(preprocess(self.updated, BOARD, NEED), original)

    def test_original_other_boards(self):
        flags = ['-DARM64_BOARD_CONFIG_T8103=1']
        for mode in ([], [NEED]):
            self.assertEqual(preprocess(self.original, *flags), preprocess(self.updated, *flags, *mode))

    def test_opaque_consumers(self):
        visible = preprocess(self.updated, BOARD)
        self.assertNotIn('CEContext_t', visible)
        for tag in ('_pmap_cs_profile', '_pmap_profile_payload', 'pmap_cs_code_directory'):
            self.assertIn(f'typedef struct {tag} {tag.lstrip("_")}_t;', visible)
        self.assertIn('pmap_cs_trust_t;', visible)


if __name__ == '__main__':
    unittest.main()
