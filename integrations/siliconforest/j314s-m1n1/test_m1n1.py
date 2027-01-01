# SPDX-License-Identifier: MIT
"""Run pinned m1n1 T6000 code against the J314s inventory. Host process only."""
from contextlib import chdir
import ctypes as c
import hashlib
import json
import multiprocessing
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
BOOT = HERE.parent / 'm1-native-boot'
sys.path.insert(0, str(HERE.parent / 'j314s-aic'))
from test_aurora_adt import HASHES, block, regs

M1N1 = Path(os.environ['SF_M1N1']).resolve()
RESTORE = Path(os.environ['SF_ADT_COLLECTION']).resolve()
PIN = '121fcbf35d4501814b58ca5347926a4173b6a512'
SOURCES = {
    'src/smp.c': '777fad853adef0458bb64a82d7c7ff5b57db7a8756d2ef5f3230d97bd33b374f',
    'src/mcc.c': '63c952e993cf3f436333ba65da27b9cd9930ef2394163c5a46f01fe232a8e220',
    'src/main.c': '2fd371e122fdd0128989831d637f681cb15bfeadf5be3de4d4441afe37f47f95',
    'src/chickens.c': '6c797ef821e92e1579ce5bc85919cc589d7798a35d7bdbeac66ec43666fc9f0b',
}
J293 = '05bdc597d70858e7114d9bd339af950ac0aacd314a7477dc59a34a15568a126c'
PATCHES = [BOOT / 'b1/patches', BOOT / 'install/patches', BOOT / 'install/patches/stage2']
STUB = 0x900000000
START = 0x54000
U32, U64 = c.c_uint32, c.c_uint64


class CPU(c.Structure):
    _fields_ = [(n, U32) for n in ('id', 'reg', 'running', 'dead', 'mute', 'pad')] + [('impl', U64)]


class Write(c.Structure):
    _fields_ = [('address', U64), ('value', U64)]


class Result(c.Structure):
    _fields_ = [(n, c.c_int) for n in ('init', 'hold', 'pending', 'pad')] + [
        ('alive', U32), ('writes', U32), ('start_base', U64), ('rvbar', U64 * 32),
        ('ack', U64 * 32), ('target', U64 * 32), ('write', Write * 64)]


def function(text, head):
    start = text.index(head)
    return text[start:text.index('\n}\n', start) + 3]


def tree(version, board='t6000-j314s'):
    data = (RESTORE / 'extracted' / version / f'{board}.txt').read_bytes()
    want = J293 if board == 't8103-j293' else HASHES[version]
    if hashlib.sha256(data).hexdigest() != want:
        raise ValueError('Unknown restore tree')
    return data.decode()


def translate(text, address):
    arm = text[text.index('\n    arm-io {\n'):]
    entry = re.compile(r'bus_addr = (0x\w+)\s+parent_addr = (0x\w+)\s+size = (0x\w+)')
    table = re.search(r'\n        ranges = \[(.*?)\]', arm, re.S)[1]
    hits = [parent + address - bus for bus, parent, size in
            ([int(v, 16) for v in m] for m in entry.findall(table)) if bus <= address < bus + size]
    if len(hits) != 1:
        raise ValueError('Ambiguous address')
    return hits[0]


def inventory(text, count):
    rows = []
    for i in range(count):
        node = block(text, f'cpu{i}')
        number = lambda key: int(re.search(rf'\n            {key} = (\d+)\n', node)[1])
        impl = int(re.search(r'cpu-impl-reg = \[(0x\w+),', node)[1], 16)
        # The public trees blank "state", so the running core is an assumption.
        rows.append(CPU(number('cpu-id'), number('reg'), i == 0, 0, 0, 0, impl))
    return rows


def build():
    src = Path('src')
    src.mkdir()
    for name in ('src/smp.c', 'src/smp.h', 'src/smp_asm.h', 'src/soc.h', 'src/types.h', 'config.h'):
        shutil.copyfile(M1N1 / name, name)
    for directory in PATCHES:
        for patch in sorted(directory.glob('*.patch')):
            subprocess.run(['git', 'apply', '--include=src/smp*', str(patch)], check=True)
    for name in ('adt', 'aic', 'aic_regs', 'cpu_regs', 'memory', 'pmgr', 'utils', 'xnuboot'):
        (src / f'{name}.h').write_text('#include "host.h"\n')
    for name in ('host.h', 'harness.c'):
        shutil.copyfile(HERE / name, src / name)
    mcc = (M1N1 / 'src/mcc.c').read_text()
    defines = re.findall(r'^#define (?:T6000_\w+|MAX_MCC_INSTANCES|PLANE_TZ_MAX_REGS) .*?(?<!\\)\n', mcc, re.M | re.S)
    (src / 'mcc.inc').write_text(
        'static bool mcc_initialized;\n' + ''.join(defines) +
        mcc[mcc.index('struct tz_regs {'):mcc.index('struct tz_regs t8122_tz_regs')] +
        'static struct tz_regs t602x_tz_regs;\n' +
        mcc[mcc.index('struct mcc_regs {'):mcc.index('static int mcc_get_count(')] +
        function(mcc, 'int mcc_init_t6000('))
    header = (BOOT / 'b1/src/pdsf.h').read_text()
    (src / 'pdsf_geometry.h').write_text(
        re.search(r'^enum \{ PDSF_J293_CPUS.*\n', header, re.M)[0] + 'int pdsf_ack_offset(int, int);\n')
    hold = function((BOOT / 'b1/src/pdsf_boot.c').read_text(), 'static int hold_secondaries(u64 stub)')
    if hold.count('PDSF_J293_CPUS') != 1:
        raise ValueError('The hold capacity changed: review this test')
    # "rehearsal" exists only in this temporary directory.
    for name, text in (('release', hold),
                       ('rehearsal', hold.replace('PDSF_J293_CPUS', 'PDSF_J314S_CPUS'))):
        (src / 'hold.inc').write_text(text)
        subprocess.run(['clang', '-std=gnu11', '-O1', '-g', '-Wall', '-Wextra', '-Werror',
                        '-Wno-unused-parameter', '-Wno-sign-compare', '-Wno-unused-function',
                        '-Wno-pointer-to-int-cast', '-shared', '-fPIC', '-DPDSF_HOST',
                        'src/harness.c', str(BOOT / 'b1/src/pdsf.c'),
                        '-o', f'{name}.so'], check=True)


def child(pipe, library, chip, el3, pmgr, rows):
    with open('boot.log', 'ab') as log:
        os.dup2(log.fileno(), 1)
    result = Result()
    c.CDLL(library).run_hold(chip, el3, U64(pmgr), U64(START), (CPU * len(rows))(*rows), len(rows),
                             c.byref(result))
    pipe.send_bytes(bytes(result))


def run(rows, pmgr, library='rehearsal', chip=0x6000, el3=0):
    here, there = multiprocessing.Pipe(False)
    process = multiprocessing.Process(target=child, args=(
        there, f'./{library}.so', chip, el3, pmgr, rows))
    process.start()
    there.close()
    try:
        data = here.recv_bytes() if here.poll(20) else None
    except EOFError:
        data = None
    process.join(5)
    if process.is_alive():
        process.kill()
    if data is None or process.exitcode:
        raise AssertionError('Harness failed:\n' + Path('boot.log').read_text()[-2000:])
    return Result.from_buffer_copy(data)


class M1n1(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        build()
        cls.text = tree('27.3')
        cls.rows = inventory(cls.text, 10)
        cls.pmgr = translate(cls.text, regs(block(cls.text, 'pmgr'))[0][0])

    def copy(self, **changes):
        rows = [CPU.from_buffer_copy(r) for r in self.rows]
        for name, ids in changes.items():
            for i in range(10):
                setattr(rows[i], name, i in ids)
        return rows

    def test_pin(self):
        lock = json.loads((ROOT / 'sources.lock').read_text())['sources']['m1n1']
        self.assertEqual(lock['rev'], PIN)
        for name, digest in SOURCES.items():
            self.assertEqual(hashlib.sha256((M1N1 / name).read_bytes()).hexdigest(), digest, name)
        # The harness copies these two facts instead of including the table.
        chickens = (M1N1 / 'src/chickens.c').read_text()
        self.assertRegex(chickens, r'\{MIDR_PART_T6000_ICESTORM, .*&features_m1\}')
        self.assertRegex(chickens, r'\{MIDR_PART_T6000_FIRESTORM, .*&features_m1\}')
        m1 = chickens[chickens.index('features_m1 = {'):chickens.index('features_m2 = {')]
        for field in ('apple_sysregs_unlocked', 'fast_ipi'):
            self.assertIn(f'.{field} = true', m1)
        self.assertNotIn('unsafe_wfi', m1)

    def test_all_cores_start_and_hold(self):
        for version in HASHES:
            with self.subTest(version=version):
                text = tree(version)
                rows = inventory(text, 10)
                pmgr = translate(text, regs(block(text, 'pmgr'))[0][0])
                self.assertEqual(pmgr, 0x28e080000)
                r = run(rows, pmgr)
                self.assertEqual((r.init, r.hold, r.alive, r.pending), (0, 9, 0x3ff, 0))
                expected = []
                for i in range(1, 10):
                    cluster, core = (0, i) if i < 2 else (1, i - 2) if i < 6 else (2, i - 6)
                    expected += [(START + 4, 1 << (4 * cluster + core)),
                                 (START + 8 + 4 * cluster, 1 << core)]
                    self.assertEqual(r.rvbar[i], STUB)
                    self.assertEqual(r.ack[i], 0x50444e4200000000 | i)
                    self.assertEqual(r.target[i], 0)
                self.assertEqual([(w.address, w.value) for w in r.write[:r.writes]], expected)
                # The boot core's locked vector and slot stay untouched.
                self.assertEqual((r.rvbar[0], r.ack[0]), (0x800000001, 0))

    def test_release_still_refuses_t6000(self):
        source = (BOOT / 'b1/src/pdsf_boot.c').read_text()
        body = function(source, 'int pdsf_boot_records(')
        guard = body.index('    if (chip_id != T8103)\n        fail(')
        for later in ('tinf_crc32(', 'inflate_to(', 'pdsf_macho_load(', 'hold_secondaries('):
            self.assertLess(guard, body.index(later), later)
        # Behind the guard, the release capacity refuses the ninth core too.
        r = run(self.copy(), self.pmgr, 'release')
        self.assertEqual(r.hold, -1)
        self.assertEqual([bool(a) for a in r.ack[:10]], [False] + [True] * 7 + [False] * 2)

    def test_j293_control(self):
        text = tree('27.3', 't8103-j293')
        pmgr = translate(text, regs(block(text, 'pmgr'))[0][0])
        r = run(inventory(text, 8), pmgr, 'release', 0x8103)
        self.assertEqual((r.init, r.hold, r.alive, r.pending), (0, 7, 0xff, 0))

    def test_missing_acknowledgement_blocks_next_stage(self):
        r = run(self.copy(mute=[9]), self.pmgr)
        self.assertEqual((r.hold, r.pending), (-1, 1))
        self.assertEqual(r.target[9], STUB + 8)
        main = (M1N1 / 'src/main.c').read_text()
        final = main[main.index('\nnext_stage:\n'):]
        self.assertLess(final.index('if (smp_has_pending_calls())'), final.index('next_stage.entry(next'))

    def test_boot_core_must_be_unique(self):
        self.assertEqual(run(self.copy(running=[]), self.pmgr).init, -1)
        self.assertEqual(run(self.copy(running=[0, 2]), self.pmgr).init, -1)

    def test_partial_start_is_only_visible_in_the_count(self):
        # Release code logs and skips a core that never starts. Its caller
        # tests only for a negative count, so nine requested may be eight held.
        self.assertIn('if (smp && hold_secondaries((u64)el2) < 0)',
                      (BOOT / 'b1/src/pdsf_boot.c').read_text())
        r = run(self.copy(dead=[6]), self.pmgr)
        self.assertEqual((r.hold, r.alive, r.pending), (8, 0x3bf, 0))
        self.assertEqual(r.ack[6], 0)
        self.assertNotEqual(r.rvbar[6], STUB)

    def test_stage2_el3_limit(self):
        # The size patch leaves one EL3 stack. With EL3 no secondary starts.
        r = run(self.copy(), self.pmgr, el3=1)
        self.assertEqual((r.hold, r.alive, r.writes), (0, 1, 0))

    def test_memory_controller_windows(self):
        for version in HASHES:
            text = tree(version)
            node = block(text, 'mcc')
            self.assertIn('compatible = [mcc,t6000]', node)
            windows = [(translate(text, a), n) for a, n in regs(node)]
            self.assertEqual(windows, [(0x200000000 + (i << 24), 1 << 24) for i in range(4)])
            words = (U64 * 128)()
            lib = c.CDLL('./release.so')
            self.assertEqual(lib.run_mcc((U64 * 4)(*[a for a, _ in windows]), 4, words), 4)
            for i, (base, size) in enumerate(windows):
                row = list(words[8 * i:8 * i + 8])
                self.assertEqual(row, [base, 0x40000, 4, base + 0x100000,
                                       base + 0x200000, 0x200000, 4, 0x6a0])
                self.assertLessEqual(row[4] + row[5] * row[6], base + size)


if __name__ == '__main__':
    multiprocessing.set_start_method('fork')
    with tempfile.TemporaryDirectory() as tmp, chdir(tmp):
        unittest.main()
