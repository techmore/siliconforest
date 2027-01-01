# SPDX-License-Identifier: MIT
"""Run pinned m1n1's NVMe reader, with and without the patch, on a fake controller."""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(HERE.parent / 'j314s-aic'))
from test_aurora_adt import HASHES, block, regs

M1N1 = Path(os.environ['SF_M1N1']).resolve()
RESTORE = Path(os.environ['SF_ADT_COLLECTION']).resolve()
DEPS = Path(os.environ['SF_CARGO_DEPS']).resolve()
PIN = '121fcbf35d4501814b58ca5347926a4173b6a512'
PATCH = HERE / 'patches/0001-nvme-Retain-Rust-destinations-after-uncertain-DMA.patch'
PATCH_SHA256 = '4f8bab84ff508614edbd3d8ffe606dce777264ce477d05b1f6bc54c241420fdb'
# Pinned file, then the same file with the patch. The patched nvme.rs is the
# file at upstream 3b1db824; nvme.c and nvme.h differ there for other reasons.
SOURCES = {
    'rust/src/nvme.rs': ('dc09cc0957f051e5e9c540fe85560752407f9024c401a2defdf055c7ec27f0cf', '8a6bd6f5c3bbe26951f615f732155e4b76826236eddc76950d4bd4b067db63f7'),
    'src/nvme.c': ('6b4f3c143993314fdd10e3b576e9507a38dc0b313071557efd95b8856637b076', 'a5625ef61ccb2e6ee16f381f4ebce351ad1a61e41d7386b315970c16f8782a3c'),
    'src/nvme.h': ('744f46b9c7951b97a663e1b3a0c9015ace6609810a35aaca463fe51885166f91', '1b04316e8bede21858ca341313f269a033b9794fdb923996133aed5f8b7bfa14'),
}
COMPLETE, TIMEOUT, STATUS_ERROR, WRONG_TAG = range(4)
# Access, failing I/O command, pages that command owns. Command 1 of "window"
# is a single block; multi-block reads are followed by two check reads.
FAILURES = [('single', 1, 1), ('window', 2, 64), ('pair', 1, 2), ('bulk', 1, 256)]
FORGET = 'core::mem::forget(buf);'


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


class NVMe(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temporary = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temporary.cleanup)
        cls.tmp = Path(temporary.name)
        cargo = cls.tmp / 'cargo'
        cargo.mkdir()
        config = (DEPS / '.cargo/config.toml').read_text()
        assert config.count('"cargo-vendor-dir"') == 1
        (cargo / 'config.toml').write_text(config.replace('"cargo-vendor-dir"', f'"{DEPS}"'))
        cls.env = dict(os.environ, CARGO_HOME=str(cargo), RUSTC_BOOTSTRAP='1',
                       CARGO_TARGET_DIR=str(cls.tmp / 'target'))
        cls.trees, cls.programs = {}, {}
        for name in ('pinned', 'patched'):
            tree = cls.tmp / name
            for directory in ('src', 'rust'):
                shutil.copytree(M1N1 / directory, tree / directory, symlinks=True)
            subprocess.run(['chmod', '-R', 'u+w', str(tree)], check=True)
            cls.trees[name] = tree
        subprocess.run(['git', 'apply', str(PATCH)], cwd=cls.trees['patched'], check=True)
        for name, tree in cls.trees.items():
            cls.programs[name] = cls.program(name, tree, (tree / 'rust/src/nvme.rs').read_text())

    @classmethod
    def program(cls, name, tree, rust):
        """Link the tree's nvme.c and the given nvme.rs with the fake controller."""
        work = cls.tmp / f'{name}-program'
        (work / 'c').mkdir(parents=True)
        for header in ('asc', 'nvme', 'pmgr', 'rtkit', 'sart', 'types', 'iova', 'dart'):
            shutil.copyfile(tree / f'src/{header}.h', work / f'c/{header}.h')
        for header in ('adt', 'utils'):  # assert, malloc and string come from the C library
            (work / f'c/{header}.h').write_text('#include "host.h"\n')
        shutil.copyfile(tree / 'src/nvme.c', work / 'c/nvme.c')
        for file in ('host.h', 'controller.c'):
            shutil.copyfile(HERE / file, work / 'c' / file)
        for file in ('nvme', 'controller'):
            subprocess.run(['clang', '-std=gnu11', '-O1', '-g', '-Wall', '-Wextra', '-Werror',
                            '-Wno-unused-parameter', '-fno-stack-protector', '-include', 'host.h', '-Ic', '-c',
                            f'c/{file}.c', '-o', f'{file}.o'], cwd=work, check=True)
        shutil.copytree(tree / 'rust/versions', work / 'versions')
        shutil.copyfile(tree / 'rust/Cargo.lock', work / 'Cargo.lock')
        manifest = (tree / 'rust/Cargo.toml').read_text()
        library = '[lib]\ncrate-type = [ "staticlib" ]\n'
        assert manifest.count(library) == 1
        # Same package name and dependencies, so the pinned Cargo.lock still holds.
        (work / 'Cargo.toml').write_text(manifest.replace(
            library, '[[bin]]\nname = "late_dma"\npath = "src/late_dma.rs"\n'))
        (work / 'src').mkdir()
        shutil.copyfile(HERE / 'late_dma.rs', work / 'src/late_dma.rs')
        (work / 'src/nvme.rs').write_text(rust)
        env = dict(cls.env, CARGO_TARGET_DIR=str(work / 'target'),
                   RUSTFLAGS=f'-Clink-arg={work}/nvme.o -Clink-arg={work}/controller.o')
        cls.cargo(work, env, 'build', '--bin', 'late_dma')
        return work / 'target/debug/late_dma'

    @staticmethod
    def cargo(directory, env, *args):
        result = subprocess.run(['cargo', *args, '--locked', '--offline', '--features', 'chainload'],
                                cwd=directory, env=env, text=True, capture_output=True)
        if result.returncode:
            raise AssertionError(f'cargo {args[0]} failed:\n{result.stdout}\n{result.stderr}')
        return result.stdout

    def run_case(self, program, access, command, mode):
        result = subprocess.run([self.programs[program], access, str(command), str(mode)],
                                text=True, capture_output=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr[-2000:])
        return json.loads(result.stdout)

    def test_sources(self):
        lock = json.loads((ROOT / 'sources.lock').read_text())['sources']['m1n1']
        self.assertEqual(lock['rev'], PIN)
        self.assertEqual(sha(PATCH), PATCH_SHA256)
        touched = re.findall(r'^\+\+\+ b/(.*)$', PATCH.read_text(), re.M)
        self.assertEqual(sorted(touched), sorted(SOURCES))
        for name, (pinned, patched) in SOURCES.items():
            self.assertEqual(sha(self.trees['pinned'] / name), pinned, name)
            self.assertEqual(sha(self.trees['patched'] / name), patched, name)

    def test_upstream_rust_tests(self):
        out = self.cargo(self.trees['patched'] / 'rust', self.env, 'test', '--lib', 'nvme::')
        for name in ('bounded_read_ahead_and_bulk_reads', 'completed_errors_release_destinations',
                     'uncertain_destinations_survive_storage_drop'):
            self.assertIn(f'test nvme::tests::{name} ... ok', out)
        self.assertIn('test result: ok. 3 passed; 0 failed; 0 ignored', out)

    def test_j314s_uses_the_modelled_controller_path(self):
        for version, digest in HASHES.items():
            with self.subTest(version=version):
                data = (RESTORE / 'extracted' / version / 't6000-j314s.txt').read_bytes()
                self.assertEqual(hashlib.sha256(data).hexdigest(), digest)
                node = block(data.decode(), 'ans')
                self.assertNotIn('nvme-secure-bar', node)
                self.assertIn('\n            nvme-linear-sq = ', node)
                self.assertIn('\n            clock-gates = [481]\n', node)
                self.assertEqual(regs(node)[3], (0x193cc0000, 0x60010))

    def test_good_reads(self):
        for program in self.programs:
            for access, commands in (('single', 1), ('window', 4), ('pair', 3), ('bulk', 3)):
                with self.subTest(program=program, access=access):
                    r = self.run_case(program, access, 0, COMPLETE)
                    self.assertTrue(r['ok'] and r['again'] and r['fresh'])
                    self.assertEqual((r['issued'], r['held']), (commands, 0))

    def test_pinned_source_has_the_bug(self):
        for access, command, pages in FAILURES:
            with self.subTest(access=access):
                r = self.run_case('pinned', access, command, TIMEOUT)
                self.assertEqual((r['ok'], r['held'], r['freed_hits']), (False, pages, pages))

    def test_late_dma_hits_only_retained_memory(self):
        for mode in (TIMEOUT, WRONG_TAG):
            for access, command, pages in FAILURES:
                with self.subTest(mode=mode, access=access):
                    r = self.run_case('patched', access, command, mode)
                    self.assertEqual((r['ok'], r['held'], r['freed_hits']), (False, pages, 0))
                    self.assertTrue(r['written'])
                    # Nothing more is queued, and the other buffers are released.
                    self.assertEqual((r['issued'], r['retried'], r['again']), (command, 0, False))
                    self.assertEqual(r['frees'], 2 if access in ('pair', 'bulk') else 1)
                    self.assertTrue(r['stopped'] and r['restarted'] and r['fresh'])

    def test_timeout_in_the_check_read(self):
        # The controller owns nvme.c's own static page here. The destination is
        # kept as well, because the queue state does not say which page is owned.
        for command in (2, 3):
            r = self.run_case('patched', 'bulk', command, TIMEOUT)
            self.assertEqual((r['ok'], r['held'], r['freed_hits'], r['frees']), (False, 1, 0, 2))

    def test_completed_error_is_not_retained(self):
        r = self.run_case('patched', 'single', 1, STATUS_ERROR)
        self.assertEqual((r['ok'], r['held'], r['frees'], r['again']), (False, 0, 2, True))
        # A multi-block error falls back to single blocks and succeeds.
        r = self.run_case('patched', 'bulk', 1, STATUS_ERROR)
        self.assertEqual((r['ok'], r['issued'], r['frees'], r['again']), (True, 257, 3, True))

    def test_each_retention_is_needed(self):
        rust = (self.trees['patched'] / 'rust/src/nvme.rs').read_text()
        parts = rust.split(FORGET)
        self.assertEqual(len(parts), 3)
        for name, broken, intact in (('window', 'window', 'bulk'), ('bulk', 'bulk', 'window')):
            first = name == 'window'
            text = parts[0] + ('drop(buf);' if first else FORGET) + parts[1] + \
                (FORGET if first else 'drop(buf);') + parts[2]
            self.programs[f'no-{name}'] = self.program(f'no-{name}', self.trees['patched'], text)
            pages = {a: (c, p) for a, c, p in FAILURES}
            command, count = pages[broken]
            self.assertEqual(self.run_case(f'no-{name}', broken, command, TIMEOUT)['freed_hits'], count)
            self.assertEqual(self.run_case(f'no-{name}', intact, pages[intact][0], TIMEOUT)['freed_hits'], 0)


if __name__ == '__main__':
    unittest.main()
