"""Test header selection and unchanged protection code in the pinned XNU source."""
import hashlib
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
XNU = os.environ.get('SF_T6000_XNU')
DIGEST = '7c347897b13570d4193980bffabdfc1d2eda5ba43a846b60dbbaf8916957eb47'
FLAGS = ['-DARM64_BOARD_CONFIG_T6000=1', '-DDARWIN_LAB_M1_BRINGUP=1',
         '-DKERNEL_INTEGRITY_CTRR=1', '-DHAS_CTRR=1']


@unittest.skipUnless(XNU, 'set SF_T6000_XNU to the pinned XNU source')
class DependencyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.root = Path(tmp.name)
        source = 'osfmk/arm64/amcc_rorgn.c'
        data = (Path(XNU) / source).read_bytes()
        if hashlib.sha256(data).hexdigest() != DIGEST:
            raise ValueError('unrecognized AMCC source')
        copy = cls.root / source
        copy.parent.mkdir(parents=True)
        copy.write_bytes(data)
        subprocess.run(['git', 'apply', '-p4', HERE / 'amcc.patch'], cwd=cls.root, check=True)
        before, after = data.decode().split('#include <memmap_types.h>\n')
        patched = copy.read_text()
        if not patched.startswith(before) or not patched.endswith(after):
            raise ValueError('patch modifies code outside the private include')
        cls.selection = patched[len(before):-len(after)]

    def compile_selection(self, *flags):
        return subprocess.run([os.getenv('CLANG', 'clang'), '-nostdinc', '-x', 'c', '-fsyntax-only',
                               '-I', str(HERE.parent.parent / 't6000-headers'), *flags, '-'],
                              input=self.selection, text=True, capture_output=True)

    def test_apple_control_masks(self):
        result = self.compile_selection(*FLAGS)
        self.assertEqual(result.returncode, 0, result.stderr)
        for mask in ('PXN', 'MMUON_WRPROTECT'):
            result = self.compile_selection(*FLAGS, '-DCTRR_CTL_EL1_A_' + mask + '=0')
            self.assertNotEqual(result.returncode, 0)
            self.assertIn('Conflicting CTRR protection masks', result.stderr)

    def test_integrity_required(self):
        for omitted in FLAGS[2:]:
            result = self.compile_selection(*(f for f in FLAGS if f != omitted))
            self.assertNotEqual(result.returncode, 0)
            self.assertIn('requires CTRR support', result.stderr)

    def test_other_targets_keep_original_dependency(self):
        for omitted in FLAGS[:2]:
            result = self.compile_selection(*(f for f in FLAGS if f != omitted))
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("'memmap_types.h' file not found", result.stderr)

    def test_platform_header_wins(self):
        # A sentinel diagnostic proves header selection without simulating a provider.
        (self.root / 'memmap_types.h').write_text('#error ORIGINAL_HEADER_SELECTED\n')
        result = self.compile_selection(*FLAGS, '-I', str(self.root))
        self.assertIn('ORIGINAL_HEADER_SELECTED', result.stderr)
        self.assertNotIn('Conflicting CTRR', result.stderr)


if __name__ == '__main__':
    unittest.main()
