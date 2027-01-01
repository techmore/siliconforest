# SPDX-License-Identifier: MIT
"""Host tests of the queries, and mutations of them. XNU names the pinned tree."""
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

QUERIES = Path(__file__).resolve().parent.parent
PARENT = QUERIES.parent
XNU = Path(os.environ['XNU'])
CC = os.environ.get('CC', 'cc')
FLAGS = ['-std=gnu11', '-O1', '-g', '-Wall', '-Wextra', '-Wno-deprecated-declarations',
         '-fsanitize=address,undefined', '-fno-sanitize-recover=all']

# The fixture's stand-ins have no ubc_info and no blob list.
SHIM = {
    'struct vnode {\n': 'struct ubc_info { struct cs_blob *cs_blobs; uint32_t ui_flags, cs_add_gen; };\n'
                        'struct vnode {\n    struct ubc_info *v_ubcinfo;\n',
    'struct cs_blob {\n': 'struct cs_blob {\n    struct cs_blob *csb_next;\n',
}

# Each edit removes one guard. The C test must notice every one.
MUTATIONS = {
    'SMR': ('if (!nc_smr_enabled) return NULL;', ''),
    'hold': ('if (vp && !vnode_hold_smr(vp)) vp = NULL;', 'if (vp) vnode_hold_smr(vp);'),
    'pin count': (' || sf_snapshot_pins.count > 256', ''),
    'pin match': ('sf_cdhash_pinned(b->csb_cdhash) &&', ''),
    'no blob': ('!b || b->csb_next', 'b->csb_next'),
    'one blob': ('!b || b->csb_next', '!b'),
    'vnode mark': ('(uip->ui_flags & UI_CSBLOBINVALID) ||', ''),
    'generation': ('uip->cs_add_gen != cs_blob_generation_count', 'false'),
    'read-only blob': ('b->csb_ro_addr != b || ', ''),
    'blob vnode': ('b->csb_vnode != vp ||', ''),
    'cpu': ('b->csb_cpu_type != CPU_TYPE_ARM64 ||', ''),
    'blob flags': ('b->csb_flags != (CS_VALID | CS_ADHOC | CS_LINKER_SIGNED) ||', ''),
    'platform binary': ('b->csb_platform_binary || ', ''),
    'platform path': ('b->csb_platform_path || ', ''),
    'team': ('b->csb_teamid ||', ''),
    'object': ('b->csb_entitlements || ', ''),
    'XML': ('b->csb_entitlements_blob ||', ''),
    'DER': ('b->csb_der_entitlements_blob || ', ''),
    'reconstituted': ('b->csb_reconstituted ||', ''),
    'base': ('b->csb_base_offset || b->csb_start_offset', 'b->csb_start_offset'),
    'start': ('b->csb_base_offset || b->csb_start_offset', 'b->csb_base_offset'),
    'signature size': ('b->csb_mem_size >= 20 + 88 &&', ''),
    'directory': ('(const uint8_t *)b->csb_cd == sig + 20 &&', ''),
    'claims parse': ('== SF_CLAIMS_ABSENT', '!= 99'),
    'frozen vnode': ('sf_vnode_frozen(vp, vnode_vid(vp))', 'true'),
    'registered callback': (' || amfi->OSEntitlements.adjustContext != sf_adjust_no_claims', ''),
    'enforcing': ('!sf_enforcing()', 'false'),
    'text offset': (' && p->p_textoff == 0', ''),
    'process flags': ('(proc_getcsflags(p) & signed_valid) == signed_valid', 'true'),
    'process valid': ('CS_SIGNED | CS_VALID;', 'CS_SIGNED;'),
    'same image': ('p->p_textvp == vp;', 'true;'),
    'unlock': ('vnode_unlock(vp);', ''),
    'drop': ('vnode_drop(vp);', ''),
    'answer': ('absent ? KERN_NOT_FOUND', 'absent ? KERN_SUCCESS'),
    'out pointer': ('*object = NULL;', ''),
    'object panic': ('if (object) panic(', 'if (0) panic('),
}


def one(pattern, text):
    found = re.findall(pattern, text, re.M | re.S)
    if len(found) != 1:
        raise AssertionError(f'{len(found)} matches: {pattern}')
    return found[0]


def extract():
    """Callback types and the functions around the callbacks, as XNU has them."""
    header = (XNU / 'libkern/libkern/amfi/amfi.h').read_text()
    types = re.findall(r'^typedef [^;{]*\(\*(?:amfi_OSEntitlements_(?!query)|OSEntitlements_)\w+\)\([^;]*;',
                       header, re.M)
    types.append(one(r'^typedef struct _OSEntitlementsInterface \{.*?^\} OSEntitlementsInterface_t;', header))
    code = []
    for path, names in {
        'bsd/kern/kern_cs.c': ('csblob_invalidate_flags', 'csvnode_invalidate_flags',
                               'csblob_entitlements_dictionary_copy', 'csblob_os_entitlements_get'),
        'bsd/kern/ubc_subr.c': ('cs_blob_cleanup',),
        'iokit/bsddev/IOKitBSDInit.cpp': ('IOTaskHasStringEntitlement', 'IOTaskHasEntitlement',
                                          'IOTaskHasEntitlementAsBooleanOrObject'),
    }.items():
        text = (XNU / path).read_text()
        for name in names:
            body = one(rf'^[^\n;]+\n{name}\([^;{{]*\)\n\{{.*?^\}}$', text)
            code.append('static ' + re.sub(r'^(static|extern "C") ', '', body))
    return '\n'.join(types), '\n'.join(code)


def build(source, tmp, strict):
    root = Path(tmp)
    for name in ('claims', 'runtime-policy', 'runtime-context', 'runtime-snapshot'):
        shutil.copytree(PARENT / name, root / name)
    here = root / 'runtime-queries'
    shutil.copytree(QUERIES, here)
    for f in root.rglob('*'):
        f.chmod(0o755 if f.is_dir() else 0o644)
    shim = root / 'runtime-snapshot/test/shim'
    text = (shim / 'xnu.h').read_text()
    for old, new in SHIM.items():
        assert text.count(old) == 1, old
        text = text.replace(old, new)
    (shim / 'xnu.h').write_text(text)
    types, code = extract()
    (here / 'test/xnu_types.h').write_text(types)
    (here / 'test/xnu_extract.h').write_text(code)
    (here / 'sf_queries.inc').write_text(source)
    quoted = [x for d in ('claims', 'runtime-policy', 'runtime-context')
              for x in ('-iquote', str(root / d))]
    subprocess.run([CC, *FLAGS, *(['-Werror'] if strict else ['-w']), *quoted, '-I', str(shim),
                    str(here / 'test/test.c'), '-lcrypto', '-pthread', '-o', str(root / 't')],
                   check=True, capture_output=not strict)
    return subprocess.run([root / 't'], capture_output=True, text=True)


class Queries(unittest.TestCase):
    source = (QUERIES / 'sf_queries.inc').read_text()

    def test_queries(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = build(self.source, tmp, True)
        self.assertEqual(run.returncode, 0, run.stderr)
        print(run.stdout, end='')

    def test_mutations(self):
        def attempt(edit):
            with tempfile.TemporaryDirectory() as tmp:
                return build(self.source.replace(*edit), tmp, False)
        for old, _ in MUTATIONS.values():
            self.assertEqual(self.source.count(old), 1, old)
        with ThreadPoolExecutor(min(8, os.cpu_count() or 1)) as pool:
            runs = list(pool.map(attempt, MUTATIONS.values()))
        for name, run in zip(MUTATIONS, runs):
            with self.subTest(name):
                self.assertNotEqual(run.returncode, 0, 'mutation survived')
                self.assertRegex(run.stderr, 'FAIL|runtime error|AddressSanitizer')

    def test_no_publication(self):
        self.assertNotRegex(self.source, r'_register\b|\bamfi_t\b|\bamfi\s*=[^=]|return KERN_SUCCESS')


if __name__ == '__main__':
    unittest.main()
