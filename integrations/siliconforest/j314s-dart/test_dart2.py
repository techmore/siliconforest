"""Compile the offline codec and optionally compare it to the pinned Asahi driver."""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import unittest


HERE = Path(__file__).resolve().parent
CONTROL = HERE.parent / 'm1-dart'
LINUX = os.environ.get('SF_AURORA_LINUX')


def oracle(root):
    """Use the driver's actual scalar functions, with only the kernel types mocked."""
    pins = json.loads((CONTROL / 'PROVENANCE.json').read_text())['references']

    def pinned(name):
        path = 'drivers/iommu/' + name
        expected = next(p['sha256'] for p in pins if p['path'].endswith('/' + path))
        data = (root / path).read_bytes()
        if hashlib.sha256(data).hexdigest() != expected:
            raise ValueError('Unexpected source for ' + path)
        return data.decode()

    table = pinned('io-pgtable-dart.c')
    device = pinned('apple-dart.c')
    config = device.split('apple_dart_hw_t6000 = {', 1)[1].split('};', 1)[0]
    for field, value in [('oas', '42'), ('fmt', 'APPLE_DART2'),
                         ('ttbr_valid', 'DART_T8020_TTBR_VALID'),
                         ('ttbr_shift', 'DART_T8020_TTBR_SHIFT'),
                         ('ttbr_addr_field_shift', 'DART_T8020_TTBR_ADDR_FIELD_SHIFT')]:
        if f'.{field} = {value},' not in config:
            raise ValueError('unexpected T6000 field ' + field)
    lines = [table.split('#define pr_fmt', 1)[0], """
#include <errno.h>
typedef uint64_t phys_addr_t, dart_iopte, u64;
struct dart_io_pgtable {
    struct { int fmt; struct { size_t pgsize_bitmap; } cfg; } iop;
};
enum { APPLE_DART, APPLE_DART2 };
enum { IOMMU_READ = 1, IOMMU_WRITE = 2, IOMMU_CACHE = 4 };
#define WARN_ON(x) assert(!(x))
#define GENMASK_ULL(hi,lo) ((UINT64_MAX >> (63 - (hi))) & (UINT64_MAX << (lo)))
#define FIELD_PREP(m,v) (((uint64_t)(v) << __builtin_ctzll(m)) & (m))
#define BIT(n) (UINT64_C(1) << (n))
"""]
    lines.extend(line for line in table.splitlines() if line.startswith('#define APPLE_DART'))
    lines.extend(line for line in device.splitlines() if line.startswith('#define DART_T8020_TTBR_'))
    for name in ('paddr_to_iopte', 'iopte_to_paddr', 'dart_init_pte', 'dart_prot_to_pte'):
        lines.append(re.search(r'^static \w+ ' + name + r'\(.*?^}', table, re.M | re.S)[0])
    return '\n'.join(lines) + '\n'


class TestMappings(unittest.TestCase):
    def run_vectors(self, linux=None):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / 'vectors'
            command = [os.environ.get('CC', 'cc'), '-std=c11', '-Wall', '-Wextra',
                       '-Werror', '-pedantic', '-O2']
            if linux:
                (Path(tmp) / 'aurora_oracle.h').write_text(oracle(Path(linux)))
                command += ['-DWITH_AURORA', '-I', tmp, '-Wno-unused-parameter']
            subprocess.run([*command, 'dart2.c', 'test_dart2.c', CONTROL / 'dart_codec.c',
                            '-o', output], cwd=HERE, check=True)
            subprocess.run([output], check=True)

    def test_vectors(self):
        self.run_vectors()

    @unittest.skipUnless(LINUX, 'point SF_AURORA_LINUX at the pinned Aurora source tree')
    def test_aurora(self):
        self.run_vectors(LINUX)


if __name__ == '__main__':
    unittest.main()
