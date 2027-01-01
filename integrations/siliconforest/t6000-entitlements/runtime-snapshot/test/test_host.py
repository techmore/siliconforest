# SPDX-License-Identifier: MIT
"""Host tests: backend in C, mutations of it, and the signed pin generator."""
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
SNAPSHOT = HERE.parent
sys.path.insert(0, str(SNAPSHOT))
import make_pins  # noqa: E402

CC = os.environ.get('CC', 'cc')
OPENSSL = os.environ.get('OPENSSL', 'openssl')
SANITIZE = ['-fsanitize=address,undefined', '-fno-sanitize-recover=all']

# Each edit removes one guard. The C test must notice every one.
MUTATIONS = {
    'receipt state at the callback': ('state != SF_RECEIPT_COMPLETE || ', ''),
    'receipt digest': ('memcmp(digest, r->digest, 32) || ', ''),
    'receipt binding': ('(r && !sf_receipt_bound(r, b))', 'false'),
    'receipt thread': ('r->thread == current_thread() && ', ''),
    'single use': ('if (r) r->state = SF_RECEIPT_DEAD;', ''),
    'hook ran': ('r->state == SF_RECEIPT_EVALUATED && ', ''),
    'MAC result': ('!mac_error && ', ''),
    'flags unchanged': ('cs_flags == b->csb_flags &&', ''),
    'signer unchanged': ('signer_type == b->csb_signer_type)', 'true)'),
    'vnode MAC switch': ('mac_proc_enforce && mac_vnode_enforce', 'mac_proc_enforce'),
    'process MAC switch': ('mac_proc_enforce && mac_vnode_enforce', 'mac_vnode_enforce'),
    'process code signing': (' && cs_process_global_enforcement()', ''),
    'system code signing': ('cs_system_enforcement() && ', ''),
    'page hash': ('ok = !memcmp(hash, slot + off / SF_SNAPSHOT_PAGE * 32, 32)', 'ok = true'),
    'signature bytes': ('!memcmp(page, sig + off, n)', 'true'),
    'short read': ('current_proc()) && !resid', 'current_proc())'),
    'file size': ('size != (off_t)limit + (off_t)b->csb_mem_size', 'false'),
    'root mount': ('(MNT_RDONLY | MNT_ROOTFS) && ', 'MNT_RDONLY && '),
    'writers': (' && !vnode_writecount(vp)', ''),
    'vnode identity during reads': ('vnode_isreg(vp) && vnode_vid(vp) == vid', 'vnode_isreg(vp)'),
    'kernel copy after reads': ('return !memcmp(digest, again, 32)', 'return true'),
    'pin before I/O': ('if (!sf_directory_matches(', 'if (0 && !sf_directory_matches('),
    'code end': ('b->csb_end_offset != (off_t)((limit + 4095) & ~4095U)', 'false'),
}


def compile_and_run(source, *args, mutate=None):
    """Build a private copy of the tree, so a mutation never touches the source."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        for name in ('claims', 'runtime-policy', 'runtime-context'):
            shutil.copytree(SNAPSHOT.parent / name, root / name)
        here = root / 'runtime-snapshot'
        here.mkdir()
        shutil.copytree(HERE, here / 'test')
        shutil.copyfile(SNAPSHOT / 'sf_snapshot.h', here / 'sf_snapshot.h')
        (here / 'sf_snapshot.inc').write_text(source)
        for f in root.rglob('*'):
            f.chmod(0o755 if f.is_dir() else 0o644)
        # -iquote order matters: quoted includes find the originals, and the
        # shim directory supplies sf_pins.h and the <...> kernel headers.
        flags = ['-std=gnu11', '-O1', '-g', '-Wall', '-Wextra', '-Wno-deprecated-declarations']
        flags += [] if mutate else ['-Werror']
        for d in ('claims', 'runtime-policy', 'runtime-context'):
            flags += ['-iquote', str(root / d)]
        subprocess.run([CC, *flags, *SANITIZE, '-I', str(here / 'test/shim'),
                        str(here / 'test/test.c'), '-lcrypto', '-pthread', '-o', str(root / 't')],
                       check=True, capture_output=bool(mutate))
        return subprocess.run([root / 't', *args], capture_output=True, text=True)


class Backend(unittest.TestCase):
    source = (SNAPSHOT / 'sf_snapshot.inc').read_text()

    def test_backend(self):
        run = compile_and_run(self.source)
        self.assertEqual(run.returncode, 0, run.stderr)
        print(run.stdout, end='')

    @unittest.skipUnless(os.environ.get('SF_IMAGE'), 'SF_IMAGE not set')
    def test_real_image(self):
        run = compile_and_run(self.source, os.environ['SF_IMAGE'])
        self.assertEqual(run.returncode, 0, run.stderr)
        print(run.stdout, end='')

    def test_mutations(self):
        def attempt(edit):
            return compile_and_run(self.source.replace(*edit), mutate=True)
        for old, _ in MUTATIONS.values():
            self.assertEqual(self.source.count(old), 1, old)
        with ThreadPoolExecutor(min(4, os.cpu_count() or 1)) as pool:
            runs = list(pool.map(attempt, MUTATIONS.values()))
        for name, run in zip(MUTATIONS, runs):
            with self.subTest(name):
                self.assertNotEqual(run.returncode, 0, 'mutation survived')
                self.assertIn('FAIL', run.stderr)


class Pins(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.body = make_pins.HEADER + b'\n' + b'01' * 32 + b'\n' + b'02' * 32 + b'\n'
        for key in ('key', 'stranger'):
            self.ssl('genpkey', '-algorithm', 'ed25519', '-out', self.dir / key)
            self.ssl('pkey', '-in', self.dir / key, '-pubout', '-out', self.dir / (key + '.pub'))

    def ssl(self, *args):
        subprocess.run([OPENSSL, *map(str, args)], check=True, capture_output=True)

    def make(self, body, sign='key', verify='key', tamper=False):
        (self.dir / 'm').write_bytes(body)
        self.ssl('pkeyutl', '-sign', '-rawin', '-inkey', self.dir / sign,
                 '-in', self.dir / 'm', '-out', self.dir / 's')
        if tamper:
            (self.dir / 'm').write_bytes(body.replace(b'02' * 32, b'03' * 32))
        out = self.dir / 'pins.h'
        out.unlink(missing_ok=True)
        try:
            make_pins.main([str(out), '--openssl', OPENSSL, '--manifest', str(self.dir / 'm'),
                            '--signature', str(self.dir / 's'),
                            '--key', str(self.dir / (verify + '.pub'))])
        finally:
            self.written = out.exists()
        return out.read_text()

    def test_signed(self):
        text = self.make(self.body)
        self.assertIn('{ sf_snapshot_digests, 2 }', text)
        self.assertEqual(text.count('0x01'), 32)

    def refuse(self, *args, **kwargs):
        with self.assertRaises(ValueError):
            self.make(*args, **kwargs)
        self.assertFalse(self.written)

    def test_authentication(self):
        self.refuse(self.body, sign='stranger')
        self.refuse(self.body, tamper=True)
        self.ssl('genpkey', '-algorithm', 'RSA', '-out', self.dir / 'rsa')
        self.ssl('pkey', '-in', self.dir / 'rsa', '-pubout', '-out', self.dir / 'rsa.pub')
        self.refuse(self.body, verify='rsa')

    def test_format(self):
        head, a, b = make_pins.HEADER + b'\n', b'01' * 32 + b'\n', b'02' * 32 + b'\n'
        many = b''.join(b'%064x\n' % i for i in range(1, 258))
        for body in (head, a + b, head + b + a, head + a + a, head + a[:-1], head + b'0' * 64 + b'\n',
                     head + b'AB' * 32 + b'\n', head + b'01' * 20 + b'\n', head + a + b'\n', head + many):
            with self.subTest(body[:80]):
                self.refuse(body)

    def test_empty_and_partial(self):
        out = self.dir / 'pins.h'
        make_pins.main([str(out)])
        self.assertIn('sf_snapshot_pins = { NULL, 0 }', out.read_text())
        out.unlink()
        with self.assertRaises(SystemExit):
            make_pins.main([str(out), '--manifest', str(self.dir / 'key')])
        self.assertFalse(out.exists())


if __name__ == '__main__':
    unittest.main()
