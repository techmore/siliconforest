# SPDX-License-Identifier: MIT
"""Host tests with keys made in a temporary directory. Nothing boots or registers."""
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import make_module_pins as gen  # noqa: E402

CC, OPENSSL = os.environ.get('CC', 'cc'), os.environ.get('OPENSSL', 'openssl')
HEADERS = os.environ['SF_TRUSTCACHE_HEADERS']   # the pinned EXTERNAL_HEADERS/TrustCache
OK, FORMAT, UNPINNED = 0, 6, 7                  # enum sf_tc_reason
STATIC, ENGINEERING = 1, 2                      # TCType_t


def module(tag, entries=2):
    return struct.pack('<I16sI', 1, bytes([tag]) * 16, entries) + b''.join(
        bytes([tag, i]) + bytes(18) + b'\x02\0' for i in range(entries))


def line(kind, data):
    return b'%s %d %s\n' % (kind, len(data), hashlib.sha256(data).hexdigest().encode())


def body(*pins, sequence=b'5', header=gen.TEST_HEADER):
    return header + b'\nsequence ' + sequence + b'\n' + b''.join(pins)


def ssl(*args):
    return subprocess.run([OPENSSL, *map(str, args)], check=True, capture_output=True).stdout


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.dir = Path(tmp.name)
        cls.keys = {}
        for name in ('key', 'stranger'):
            ssl('genpkey', '-algorithm', 'ed25519', '-out', cls.dir / name)
            cls.keys[name] = ssl('pkey', '-in', cls.dir / name, '-pubout', '-outform', 'DER')[-32:].hex()
        cls.a, cls.b = module(1), module(2, 1)
        cls.good = body(line(b'engineering', cls.b), line(b'static', cls.a))

    def sign(self, data, key='key'):
        (self.dir / 'm').write_bytes(data)
        ssl('pkeyutl', '-sign', '-rawin', '-inkey', self.dir / key, '-in', self.dir / 'm', '-out', self.dir / 's')
        return (self.dir / 's').read_bytes()

    def policy(self, floor=5, key='key'):
        return json.dumps({'ed25519_public_key': self.keys[key], 'minimum_sequence': floor}).encode()

    def make(self, data, floor=5, key='key', test=True):
        return gen.generate(OPENSSL, self.policy(floor), data, self.sign(data, key), test)

    def refuse(self, message, call, *args, **kwargs):
        with self.assertRaisesRegex(ValueError, message):
            call(*args, **kwargs)


class Generator(Base):
    def test_signed(self):
        text = self.make(self.good)
        for want in ('COUNT 2\n', 'SEQUENCE 5u', 'FLOOR 5u', 'TEST 1', '{ kTCTypeEngineering, 46,', '{ kTCTypeStatic, 68,'):
            self.assertIn(want, text)
        self.assertEqual(text.count('0x'), 64)

    def test_signature(self):
        sig = self.sign(self.good)
        call = lambda m, s: gen.generate(OPENSSL, self.policy(), m, s, True)
        call(self.good, sig)
        self.refuse('signature rejected', self.make, self.good, key='stranger')
        self.refuse('signature rejected', call, self.good.replace(b'sequence 5', b'sequence 6'), sig)
        self.refuse('signature rejected', call, self.good + b'\n', sig)
        self.refuse('signature rejected', call, self.good, bytes([sig[0] ^ 1]) + sig[1:])
        for bad in (b'', sig[:-1], sig + b'\0'):
            self.refuse('64-byte', call, self.good, bad)
        self.refuse('together', call, self.good, None)
        self.refuse('together', call, None, sig)

    def test_rollback(self):
        self.refuse('rollback floor 6', self.make, self.good, floor=6)
        self.make(self.good, floor=4)
        # Numeric comparison, not text.
        self.make(self.good.replace(b'sequence 5', b'sequence 10'), floor=9)
        self.refuse('rollback', self.make, self.good.replace(b'sequence 5', b'sequence 9'), floor=10)

    def test_purpose(self):
        prod = self.good.replace(gen.TEST_HEADER, gen.HEADER)
        self.assertIn('TEST 0', self.make(prod, test=False))
        self.refuse('header', self.make, self.good, test=False)
        self.refuse('header', self.make, prod, test=True)

    def test_format(self):
        a, b = line(b'static', self.a), line(b'engineering', self.b)
        digest = hashlib.sha256(self.a).hexdigest().encode()
        extra = [line(b'static', module(i)) for i in range(3, 8)]
        cases = {
            'header, length': [body(), body(a)[:-1], body(b, a)[:-1], body(a, header=gen.TEST_HEADER + b' ')],
            'sequence': [body(a, sequence=s) for s in (b'0', b'05', b'-5', b'+5', b'5 ', b'4294967296', b'')],
            'malformed, unsorted': [body(a, b), body(a, a), body(a, b'\n'), body(b'legacy 68 ' + digest + b'\n'),
                                    body(a.upper()), body(a.replace(b' ', b'  ')), body(a.replace(b'\n', b'\r\n'))],
            'too many': [body(*sorted(extra[:3])),
                         body(*sorted(line(b'engineering', module(i)) for i in range(3, 8)))],
            'repeated or zero': [body(b'engineering 68 ' + digest + b'\n', a), body(b'static 68 ' + b'0' * 64 + b'\n')],
            'size': [body(b'static %d ' % n + digest + b'\n') for n in (24, 23, 67, 24 + 257 * 22)],
        }
        for message, manifests in cases.items():
            for data in manifests:
                with self.subTest(message, tail=data[-90:]):
                    self.refuse(message, self.make, data)
        # OpenSSL refuses to sign an empty file.
        self.refuse('header', gen.parse, b'', gen.TEST_HEADER)
        self.make(body(b'static %d ' % (24 + 256 * 22) + digest + b'\n'))

    def test_policy(self):
        key = self.keys['key']
        def text(k, f):
            return json.dumps({'ed25519_public_key': k, 'minimum_sequence': f}).encode()
        cases = [text(key, f) for f in (None, 0, -1, 2**32, True, 1.0, '5')]
        cases += [text(k, 5) for k in (None, key.upper() + '0', key[:-2], '00' * 32, '01' + '00' * 31,
                                       '00' * 31 + '80', 'ec' + 'ff' * 30 + '7f')]
        cases += [b'{}', b'[]', b'nonsense', text(key, 5)[:-1] + b', "minimum_sequence": 1}',
                  text(key, 5)[:-1] + b', "note": 1}']
        for data in cases:
            with self.subTest(data):
                self.assertRaises(ValueError, gen.read_policy, data)

    def test_committed_policy_has_no_trust(self):
        # Provisioning must be a reviewed change that also updates this test.
        self.assertIsNone(gen.read_policy((HERE / 'policy.json').read_bytes()))
        out, m, s = self.dir / 'out.h', self.dir / 'pm', self.dir / 'ps'
        data = self.good.replace(gen.TEST_HEADER, gen.HEADER)
        m.write_bytes(data)
        s.write_bytes(self.sign(data))
        self.refuse('no production key', gen.main,
                    [str(out), '--openssl', OPENSSL, '--manifest', str(m), '--signature', str(s)])
        self.assertFalse(out.exists())
        gen.main([str(out)])
        self.assertIn('COUNT 0\n', out.read_text())


class Kernel(Base):
    """The generated header with the real runtime-cache code."""
    def build(self, header, *flags, edit=None):
        tree = Path(tempfile.mkdtemp(dir=self.dir))
        (tree / 'TrustCache').mkdir()
        shutil.copyfile(Path(HEADERS) / 'API.h', tree / 'TrustCache/API.h')
        for name in ('cache.h', 'cache.inc'):
            shutil.copyfile(HERE.parent / 'runtime-cache' / name, tree / name)
        (tree / 'sf_cache.h').write_text('#include "cache.h"\n')
        for name in ('module_pins.inc', 'test.c'):
            shutil.copyfile(HERE / name, tree / name)
        (tree / 'sf_module_pins.h').write_text(edit(header) if edit else header)
        run = subprocess.run([CC, '-std=gnu11', '-O1', '-g', '-Wall', '-Wextra', '-Werror', *flags,
                              '-fsanitize=address,undefined', '-fno-sanitize-recover=all', f'-I{tree}',
                              str(tree / 'test.c'), '-lcrypto', '-o', str(tree / 't')],
                             capture_output=True, text=True)
        return tree / 't', run

    def load(self, header, *steps, flags=('-DALLOW_TEST_LINK',)):
        binary, built = self.build(header, *flags)
        self.assertEqual(built.returncode, 0, built.stderr)
        args = []
        for i, (kind, data, reason) in enumerate(steps):
            path = binary.parent / f'module{i}'
            path.write_bytes(data)
            args += [str(kind), str(path), str(reason)]
        run = subprocess.run([binary, *args], capture_output=True, text=True)
        self.assertEqual((run.returncode, run.stdout), (0, 'PASS\n'), run.stderr)

    def test_signed_pins_load(self):
        changed = self.a[:24] + b'\0' + self.a[25:]
        self.load(self.make(self.good),
                  (STATIC, changed, UNPINNED), (STATIC, self.b, UNPINNED), (ENGINEERING, self.a, UNPINNED),
                  (STATIC, module(9), UNPINNED), (STATIC, self.a[:-1], FORMAT),
                  (STATIC, self.a, OK), (ENGINEERING, self.b, OK))

    def test_empty_denies(self):
        self.load(gen.render(), (STATIC, self.a, UNPINNED), (ENGINEERING, self.b, UNPINNED), flags=())

    def test_test_pins_do_not_link(self):
        _, run = self.build(self.make(self.good))
        self.assertNotEqual(run.returncode, 0)
        self.assertIn('sf_test_module_pins_must_not_link', run.stderr)
        prod = self.good.replace(gen.TEST_HEADER, gen.HEADER)
        self.load(self.make(prod, test=False), (STATIC, self.a, OK), flags=())

    def test_compile_time_bounds(self):
        header = self.make(self.good)
        for old, new, message in (('FLOOR 5u', 'FLOOR 6u', 'rolled back'), ('FLOOR 5u', 'FLOOR 0u', 'without a rollback'),
                                  ('COUNT 2', 'COUNT 1', 'pin count')):
            with self.subTest(new):
                self.assertEqual(header.count(old), 1)
                _, run = self.build(header, '-DALLOW_TEST_LINK', edit=lambda h: h.replace(old, new))
                self.assertNotEqual(run.returncode, 0)
                self.assertIn(message, run.stderr)


# Each edit removes one guard. The Generator tests must notice every one.
MUTATIONS = {
    'signature': ('if check.returncode:', 'if False:'),
    'signature length': ('if len(signature) != 64:', 'if False:'),
    'policy key': ("SPKI + key)", "SPKI + key[:-1] + bytes([key[-1] ^ 1]))"),
    'provisioning': ('if trust is None:', 'if False:'),
    'floor': ('if sequence < floor:', 'if False:'),
    'floor boundary': ('if sequence < floor:', 'if sequence <= floor:'),
    'purpose': ('TEST_HEADER if test else HEADER', 'manifest.split(b"\\n")[0]'),
    'header': ('lines[0] != header or ', ''),
    'final newline': ("lines[-1] != b'' or ", ''),
    'sequence range': (' or int(sequence[1]) >= 2**32', ''),
    'order': (' or lines[2:-1] != sorted(set(lines[2:-1]))', ''),
    'module count': ('len(pins) > MAX_MODULES or ', ''),
    'static count': (" or sum(p[0] == b'static' for p in pins) > MAX_STATIC", ''),
    'one type per digest': ('len({p[2] for p in pins}) != len(pins) or ', ''),
    'zero digest': (" or any(p[2] == b'0' * 64 for p in pins)", ''),
    'entry multiple': ('(size - 24) % 22 or ', ''),
    'entry count': (' <= MAX_ENTRIES:', ':'),
    'degenerate key': ('if (int.from_bytes', 'if 0 and (int.from_bytes'),
    'floor range': ('not 1 <= floor < 2**32', 'False'),
    'floor type': ('type(floor) is not int', 'False'),
    'repeated field': ('len(dict(pairs)) != len(pairs)', 'False'),
}


class Mutations(unittest.TestCase):
    def test_mutations(self):
        code = (HERE / 'make_module_pins.py').read_text()

        def attempt(edit):
            with tempfile.TemporaryDirectory() as tmp:
                for name in ('policy.json', 'test_module_pins.py'):
                    shutil.copyfile(HERE / name, Path(tmp) / name)
                (Path(tmp) / 'make_module_pins.py').write_text(code.replace(*edit))
                return subprocess.run([sys.executable, '-B', str(Path(tmp) / 'test_module_pins.py'), 'Generator'],
                                      capture_output=True, text=True)

        for old, _ in MUTATIONS.values():
            self.assertEqual(code.count(old), 1, old)
        baseline = attempt(('', '', 0))
        self.assertEqual(baseline.returncode, 0, baseline.stderr)
        with ThreadPoolExecutor(min(4, os.cpu_count() or 1)) as pool:
            runs = list(pool.map(attempt, MUTATIONS.values()))
        for name, run in zip(MUTATIONS, runs):
            with self.subTest(name):
                self.assertNotEqual(run.returncode, 0, 'mutation survived')
                self.assertIn('Ran 7 tests', run.stderr)


if __name__ == '__main__':
    unittest.main()
