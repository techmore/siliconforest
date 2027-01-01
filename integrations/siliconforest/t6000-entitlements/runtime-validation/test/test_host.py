# SPDX-License-Identifier: MIT
"""Host tests of the verifier, and mutations of it. XNU names the pinned tree."""
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

VALIDATION = Path(__file__).resolve().parent.parent
PARENT = VALIDATION.parent
XNU = Path(os.environ['XNU'])
CC = os.environ.get('CC', 'cc')
FLAGS = ['-std=gnu11', '-O1', '-g', '-Wall', '-Wextra', '-Wno-deprecated-declarations',
         '-fsanitize=address,undefined', '-fno-sanitize-recover=all']

# Each edit removes one guard. The C test must notice every one.
MUTATIONS = {
    'policy veto': ('if (!sf_dylinker_identity_verified(b, NULL)) return false;', ''),
    'magic': ('if (h.magic != MH_MAGIC_64 || ', 'if ('),
    'cpu type': ('h.cputype != CPU_TYPE_ARM64 || ', ''),
    'cpu subtype': ('h.cpusubtype != 0 ||', ''),
    'file type': ('h.filetype != MH_DYLINKER || ', ''),
    'command room': ('if (len - off < sizeof lc) return false;', 'if (off > len) return false;'),
    'command minimum': ('lc.cmdsize < sizeof lc || ', 'lc.cmdsize <= sizeof lc || '),
    'command alignment': ('lc.cmdsize % 8 || ', ''),
    'command end': (' || lc.cmdsize > len - off', ''),
    'segment size': ('if (lc.cmdsize < sizeof s) return false;', ''),
    'sections': ('s.nsects > (lc.cmdsize - sizeof s) / sizeof(struct section_64) ||', ''),
    'file offset': ('s.fileoff > file_size || ', ''),
    'file end': ('s.filesize > file_size - s.fileoff ||', ''),
    'empty segment': ('!s.vmsize || ', ''),
    'address overflow': ('s.vmsize > UINT64_MAX - SF_DYLINKER_PAGE_MASK - s.vmaddr ||', ''),
    'memory size': ('s.filesize > s.vmsize ||', ''),
    'file alignment': ('((s.fileoff | s.vmaddr) &', '(s.vmaddr &'),
    'address alignment': ('((s.fileoff | s.vmaddr) &', '(s.fileoff &'),
    'overlap': ('if (s.vmaddr < vm_end) return false;', ''),
    'unknown protection': ('(prot & ~(VM_PROT_READ | VM_PROT_WRITE | VM_PROT_EXECUTE)) ||', ''),
    'maximum protection': ('(s.initprot & ~s.maxprot) ||', ''),
    'write and execute': ('== (VM_PROT_WRITE | VM_PROT_EXECUTE))', '== 99)'),
    'protected pager': ('if (s.flags & SG_PROTECTED_VERSION_1) return false;', ''),
    'read-only segments': ('if ((s.flags & SG_READ_ONLY) && read_only++) return false;', '(void)read_only;'),
    'signed writable data': ('(prot & (VM_PROT_WRITE | VM_PROT_EXECUTE)) && s.fileoff',
                             '(prot & VM_PROT_EXECUTE) && s.fileoff'),
    'one code segment': ('code++ || s.fileoff || s.filesize < len', 'code++ > 9 || s.filesize < len'),
    'header mapped': ('s.fileoff || s.filesize < len', 's.filesize < len'),
    'zero-filled code': ('s.filesize != s.vmsize ||', ''),
    'partial code page': ('(s.filesize & SF_DYLINKER_PAGE_MASK) ||', ''),
    'code protection': ('s.initprot != (VM_PROT_READ | VM_PROT_EXECUTE))', '0)'),
    'second header mapping': ('} else if (!s.fileoff && s.filesize) {', '} else if (0) {'),
    'one thread': ('threads++ || ', '(threads = 1, false) || '),
    'thread size': ('lc.cmdsize != sizeof lc + sizeof state + sizeof regs', '0'),
    'thread flavor': ('state[0] != ARM_THREAD_STATE64 || ', ''),
    'thread count': (' || state[1] != ARM_THREAD_STATE64_COUNT', ''),
    'registers': ('if (r != SF_DYLINKER_PC && regs[r]) return false;', ''),
    'one name': ('ids++ || ', '(ids = 1, false) || '),
    'name after command': ('d.name.offset < sizeof d || ', 'd.name.offset <= sizeof d || '),
    'name offset': ('d.name.offset > lc.cmdsize ||', ''),
    'name room': ('lc.cmdsize - d.name.offset < sizeof SF_DYLINKER_PATH ||', ''),
    'name': ('memcmp(p + d.name.offset, SF_DYLINKER_PATH, sizeof SF_DYLINKER_PATH)', '0'),
    'name end': ('SF_DYLINKER_PATH, sizeof SF_DYLINKER_PATH)', 'SF_DYLINKER_PATH, sizeof SF_DYLINKER_PATH - 1)'),
    'one signature': ('signatures++ || ', '(signatures = 1, false) || '),
    'signature command': ('|| lc.cmdsize != sizeof d) return false;', ') return false;'),
    'signature offset': ('d.dataoff != limit || ', ''),
    'signature size': (' || d.datasize != file_size - limit', ''),
    **{name: (f'        case {name}:\n', '') for name in (
        'LC_SEGMENT', 'LC_MAIN', 'LC_LOAD_DYLINKER', 'LC_LOAD_DYLIB', 'LC_LOAD_WEAK_DYLIB',
        'LC_REEXPORT_DYLIB', 'LC_LAZY_LOAD_DYLIB', 'LC_LOAD_UPWARD_DYLIB', 'LC_ENCRYPTION_INFO',
        'LC_ENCRYPTION_INFO_64')},
    'unaccounted bytes': ('off == len && ', ''),
    'name present': ('ids == 1 && ', ''),
    'thread present': ('threads == 1 && ', ''),
    'signature present': ('signatures == 1 && ', ''),
    'code present': ('code == 1 &&', 'code == 0 &&'),
    'entry alignment': ('!(pc & 3) && ', ''),
    'entry start': ('pc >= code_start && ', ''),
    'entry end': (' && pc < code_end', ''),
    'header page hash': ('if (memcmp(hash, slot + off / SF_SNAPSHOT_PAGE * 32, 32)) return false;', ''),
    'later header pages': ('sf_dylinker_read(b, limit, buf, SF_SNAPSHOT_PAGE, len)', 'true'),
    'header bound': ('if (h.sizeofcmds <= max - sizeof h) {', '{'),
    'provider present': ('return amfi && ', 'return '),
    'interface version': ('amfi->TrustCache.version == TRUST_CACHE_INTERFACE_VERSION &&', ''),
    'our loader': ('amfi->TrustCache.loadModule == sf_tc_load_module &&', ''),
    'our query': ('&&\n        amfi->TrustCache.query == sf_tc_query', ''),
    'membership': ('query_trust_cache(kTCQueryTypeStatic, cdhash, &token) == KERN_SUCCESS &&',
                   '(query_trust_cache(kTCQueryTypeStatic, cdhash, &token), token = (TrustCacheQueryToken_t){'
                   ' &cache, sf_tc_state.modules[0].bytes + 24 }, 1) &&'),
    'hash type': ('hash_type == CS_HASHTYPE_SHA256 &&', ''),
    'entry flags': ('.error == kTCReturnSuccess && !flags;', '.error == kTCReturnSuccess;'),
    'arguments': ('if (!b || !b->csb_vnode', 'if (!b->csb_vnode'),
    'profile': ('if (!sf_dylinker_profile(b)) return SF_DYLINKER_PROFILE;', ''),
    'platform is not input': ('!b->csb_platform_binary && ', ''),
    'enforcement': ('if (!sf_enforcing()) return SF_DYLINKER_ENFORCEMENT;', ''),
    'runtime': ('if (!sf_dylinker_runtime()) return SF_DYLINKER_RUNTIME;', ''),
    'listed': ('if (!sf_dylinker_listed(b->csb_cdhash)) return SF_DYLINKER_UNLISTED;', ''),
    'snapshot': ('if (!sf_snapshot_verify(b, digest)) return SF_DYLINKER_SNAPSHOT;', 'if (sf_snapshot_verify(b, digest), 0) return SF_DYLINKER_SNAPSHOT;'),
    'macho': ('if (why != SF_DYLINKER_VERIFIED) return why;', '(void)why;'),
    'directory after reads': ('memcmp(digest, again, 32) || ', ''),
    'vnode after reads': ('!sf_vnode_frozen(b->csb_vnode, vid) || ', ''),
    'enforcement after reads': (' || !sf_enforcing())\n        return SF_DYLINKER_CHANGED',
                                ')\n        return SF_DYLINKER_CHANGED'),
}


def one(pattern, text):
    found = re.findall(pattern, text, re.M | re.S)
    if len(found) != 1:
        raise AssertionError(f'{len(found)} matches: {pattern}')
    return found[0]


def prepare(root):
    """A private tree with the pinned headers and functions beside our sources."""
    for name in ('claims', 'runtime-policy', 'runtime-context', 'runtime-snapshot', 'runtime-cache'):
        shutil.copytree(PARENT / name, root / name)
    shutil.copytree(VALIDATION, root / 'runtime-validation')
    for f in root.rglob('*'):
        f.chmod(0o755 if f.is_dir() else 0o644)
    test = root / 'runtime-validation/test'
    amfi = (XNU / 'libkern/libkern/amfi/amfi.h').read_text()
    (test / 'xnu_types.h').write_text(
        one(r'^#include <TrustCache/API\.h>\n.*?^\} TrustCacheInterface_t;', amfi))
    cache = (XNU / 'bsd/kern/kern_trustcache.c').read_text()
    (test / 'xnu_extract.h').write_text('\n'.join(
        'static ' + re.sub('^static ', '', one(rf'^[^\n;]+\n{name}\([^;{{]*\)\n\{{.*?^\}}$', cache))
        for name in ('xnu_query_trust_cache', 'query_trust_cache')))
    (test / 'sf_cache.h').write_text('#include "cache.h"\n')
    include = root / 'include'
    for name, source in {
        'TrustCache/API.h': 'EXTERNAL_HEADERS/TrustCache/API.h',
        'mach-o/loader.h': 'EXTERNAL_HEADERS/mach-o/loader.h',
        'mach/vm_prot.h': 'osfmk/mach/vm_prot.h',
    }.items():
        (include / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(XNU / source, include / name)
    # Only names that the three headers and the verifier need. The object build
    # checks the verifier against the real ones.
    status = (XNU / 'osfmk/mach/arm/thread_status.h').read_text()
    flavor = one(r'^#define ARM_THREAD_STATE64 +\d+', status)
    for name, text in {
        'mach/machine.h': 'typedef int cpu_subtype_t;\n',
        'mach/machine/thread_status.h': flavor + '\n#define ARM_THREAD_STATE64_COUNT 68\n',
        'architecture/byte_order.h': '',
        'sys/trust_caches.h': '#include <TrustCache/API.h>\n',
        'sys/cdefs.h': '#include_next <sys/cdefs.h>\n',
    }.items():
        (include / name).parent.mkdir(parents=True, exist_ok=True)
        (include / name).write_text('#pragma once\n' + text)


def build(source, root, strict):
    (root / 'runtime-validation/sf_dylinker.inc').write_text(source)
    test = root / 'runtime-validation/test'
    quoted = [x for d in ('claims', 'runtime-policy', 'runtime-context', 'runtime-cache',
                          'runtime-validation/test') for x in ('-iquote', str(root / d))]
    subprocess.run([CC, *FLAGS, *(['-Werror'] if strict else ['-w']), *quoted,
                    '-I', str(root / 'runtime-snapshot/test/shim'), '-I', str(root / 'include'),
                    str(test / 'test.c'), '-lcrypto', '-pthread', '-o', str(root / 't')],
                   check=True, capture_output=not strict)


def attempt(source, *args, strict=False):
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        prepare(root)
        build(source, root, strict)
        return subprocess.run([root / 't', *args], capture_output=True, text=True, errors='replace')


class Dylinker(unittest.TestCase):
    source = (VALIDATION / 'sf_dylinker.inc').read_text()

    def test_synthetic(self):
        run = attempt(self.source, strict=True)
        self.assertEqual(run.returncode, 0, run.stderr)
        print(run.stdout, end='')

    @unittest.skipUnless(os.environ.get('SF_IMAGE'), 'SF_IMAGE not set')
    def test_real_dyld(self):
        run = attempt(self.source, os.environ['SF_IMAGE'], strict=True)
        self.assertEqual(run.returncode, 0, run.stderr)
        print(run.stdout, end='')

    def test_mutations(self):
        for old, _ in MUTATIONS.values():
            self.assertEqual(self.source.count(old), 1, old)
        with ThreadPoolExecutor(min(8, os.cpu_count() or 1)) as pool:
            runs = list(pool.map(lambda e: attempt(self.source.replace(*e)), MUTATIONS.values()))
        for name, run in zip(MUTATIONS, runs):
            with self.subTest(name):
                self.assertNotEqual(run.returncode, 0, 'mutation survived')
                self.assertRegex(run.stderr, 'FAIL|runtime error|AddressSanitizer')
        print(f'{len(MUTATIONS)} mutations tried')

    def test_pinned_loader(self):
        """The XNU behaviour that makes this evidence necessary, as pinned."""
        loader = (XNU / 'bsd/kern/mach_loader.c').read_text()
        self.assertRegex(loader, r'if \(!myresult->platform_binary\) \{\s+'
                                 r'result->csflags &= ~CS_NO_UNTRUSTED_HELPERS;')
        self.assertRegex(loader, r'#if CONFIG_ENFORCE_SIGNED_CODE\s+if \(!\(result->csflags & '
                                 r'CS_NO_UNTRUSTED_HELPERS\)\) \{\s+ret = LOAD_FAILURE;')
        self.assertIn('#define DEFAULT_DYLD_PATH "/usr/lib/dyld"', loader)

    def test_evidence_only(self):
        """No registration, flag change or write through the blob."""
        for name in ('sf_dylinker.inc', 'sf_dylinker.h', 'objects.nix', 'kernel.nix'):
            text = (VALIDATION / name).read_text()
            code = re.sub(r'/\*.*?\*/|//[^\n]*', '', text, flags=re.S)
            self.assertNotRegex(code, r'CS_PLATFORM_BINARY|\bamfi\s*=[^=]|zalloc_ro_update|fail-closed')
            if name.startswith('sf_'):
                self.assertNotRegex(code, r'_register\b|csb_\w+\s*(\|=|&=|=[^=])|sf_mac_receipt|sf_trusted_snapshot')


if __name__ == '__main__':
    unittest.main()
