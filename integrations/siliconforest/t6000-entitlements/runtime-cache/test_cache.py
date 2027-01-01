# SPDX-License-Identifier: MIT
"""Host tests. Run inside shell.nix. Nothing here boots or loads a kernel."""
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
sys.path.insert(0, str(HERE.parent / 'trust'))
from check import compare_segment, directory  # noqa: E402

ROOT = Path('/nix/store/pnii32m9jdahyccyk4nln3ywbqf4bx6v-siliconforest-basesystem-arm64-virt-minimal-release-0.1')

# Each mutation drops one check. The C test must then fail.
MUTATIONS = {
    'authentication': ('\treturn SF_TC_UNPINNED;\n}', '\treturn SF_TC_OK;\n}'),
    'pin type': ('p->type == m->type && ', ''),
    'pin size': ('p->size == m->size &&', ''),
    'pin list bound': (' || list->count > SF_TC_MAX_MODULES', ''),
    'copy before use': ('tc->tc_data = m->bytes;', 'tc->tc_data = (void *)addr;'),
    'entry bound': (' || n > SF_TC_MAX_ENTRIES', ''),
    'length': ('n * SF_TC_ENTRY_SIZE > size - SF_TC_HEADER_SIZE', '0'),
    'order': ('kTCEntryHashSize) >= 0', 'kTCEntryHashSize) > 0'),
    'hash type': ('e[20] != 2 || ', ''),
    'flags': (' || e[21] ||', ' ||'),
    'uuid': ('if (!uuid) {\n\t\treturn false;', 'if (!uuid) {\n\t\treturn true;'),
    'seal': ('if (!sf_tc_writable()) {', 'if (0) {'),
    'wipe': ('__builtin_memset(m, 0, sizeof *m);', ''),
    'static slots': ('s->second_static ? 2u : 1u', '2u'),
    'engineering gate': ('type == kTCTypeEngineering && s->engineering', 'type == kTCTypeEngineering'),
    'capacity': ('s->count >= SF_TC_MAX_MODULES', '0'),
    'token bound': ('entry - first >= m->entries * SF_TC_ENTRY_SIZE', '0'),
    'token alignment': ('(entry - first) % SF_TC_ENTRY_SIZE', '0'),
    'query scope': ('query == kTCQueryTypeStatic && m->type == kTCTypeStatic',
                    'query == kTCQueryTypeStatic'),
    'object reuse': ('s->modules[i].owner == tc', '0'),
    'module owner': ('*data = m->bytes;', '*data = tc->tc_data;'),
    'module size': ('*size = m->size;', '*size = tc->tc_length;'),
    'uuid offset': ('out, m->bytes + 4, kUUIDSize', 'out, m->bytes + 5, kUUIDSize'),
    'uuid failure': ('__builtin_memset(out, 0, kUUIDSize);', ''),
    'uuid token': ('(void)sf_tc_token_entry(token, &m);',
                   'm = token ? sf_tc_module_for(token->trustCache) : NULL;'),
    'init once': ('|| sf_tc_state.ready ||', '||'),
}


class Cache(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        source = subprocess.check_output(
            ['nix-instantiate', '--eval', '--strict', '--json', '--expr',
             '(import ./default.nix).src.outPath'], cwd=HERE)
        cls.xnu = Path(json.loads(source)) / 'src/Kernel/xnu'
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        # Only the real TrustCache header, without the rest of EXTERNAL_HEADERS.
        cls.include = Path(cls.tmp.name) / 'include'
        shutil.copytree(cls.xnu / 'EXTERNAL_HEADERS/TrustCache', cls.include / 'TrustCache')
        cls.binary = cls.build(HERE, 'test')

    @classmethod
    def build(cls, source, name):
        out = Path(cls.tmp.name) / name
        subprocess.run([os.environ.get('CC', 'cc'), '-std=gnu11', '-O1', '-g', '-Wall', '-Wextra',
                        '-Werror', '-fsanitize=address,undefined', '-fno-sanitize-recover=all',
                        f'-I{cls.include}', str(source / 'test.c'), '-lcrypto', '-o', str(out)],
                       check=True)
        return out

    def test_unit(self):
        result = subprocess.run([self.binary], capture_output=True, text=True)
        self.assertEqual((result.returncode, result.stdout), (0, 'PASS\n'), result.stderr)

    def test_mutations(self):
        code = (HERE / 'cache.inc').read_text()
        def survives(item):
            name, (old, new) = item
            if code.count(old) != 1:
                return f'{name}: pattern matches {code.count(old)} times'
            tree = Path(self.tmp.name) / name.replace(' ', '-')
            tree.mkdir()
            shutil.copy(HERE / 'cache.h', tree)
            shutil.copy(HERE / 'test.c', tree)
            (tree / 'cache.inc').write_text(code.replace(old, new))
            run = subprocess.run([self.build(tree, tree.name + '.bin')], capture_output=True)
            return None if run.returncode else f'{name}: survived'

        with ThreadPoolExecutor(min(4, os.cpu_count() or 1)) as pool:
            failures = [r for r in pool.map(survives, MUTATIONS.items()) if r]
        self.assertEqual(failures, [])

    def test_lab_binaries(self):
        if not ROOT.exists():
            self.skipTest('local reference tree unavailable')
        hashes = sorted(directory((ROOT / p).read_bytes(), Path(p).name)[0]
                        for p in ('sbin/launchd', 'usr/lib/dyld'))
        # Test UUID. The pin is computed here, so this proves lookup, not trust.
        module = struct.pack('<I16sI', 1, b'host test module', 2) + b''.join(
            h + b'\x02\0' for h in hashes)
        compare_segment(struct.pack('<II', 1, 8) + module, hashes)
        args = [self.binary, hashlib.sha256(module).hexdigest(), *(h.hex() for h in hashes)]
        subprocess.run(args, input=module, check=True, capture_output=True)
        args[1] = '00' * 32
        self.assertNotEqual(subprocess.run(args, input=module, capture_output=True).returncode, 0)

    def test_no_registration(self):
        for name in ('cache.h', 'cache.inc', 'kernel.inc', 'runtime-init.patch'):
            text = (HERE / name).read_text()
            self.assertNotRegex(text, r'amfi_\w*register|\bamfi\s*=[^=]|TrustCacheInterface_t|amfi_t\b')


if __name__ == '__main__':
    unittest.main()
