# SPDX-License-Identifier: MIT
"""Check the J314s CPU argument overlay. Run by default.nix; host processes only."""
import importlib.util
import itertools
import os
from pathlib import Path
import random
import re
import struct
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
B1 = HERE.parent / 'm1-native-boot/b1'
sys.path.insert(0, str(B1))
import pdsf_pack as pack


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


cpuargs = load('cpuargs_overlay', HERE / 'overlay.py')
hold = load('hold_overlay', HERE.parent / 'j314s-hold/overlay.py')
CPUARGS, STRICT = cpuargs.CPUARGS.read_text(), hold.STRICT.read_text()
RELEASE = (B1 / 'src/pdsf_boot.c').read_text()
J293, J314S = 0x8103, 0x6000
ABSENT = -2000
GATE = 'PDSF: this stage boots T8103 only (chip 0x6000)'
KERNEL = 'PDSF: kernel: '  # the first refusal after the CPU arguments
REFUSED = 'PDSF: J314s bootargs: one cpus=1..10, one sfcpuheld=1 above one cpu, no cpumask'

GOOD = {'cpus=1': 1, **{f'cpus={n} sfcpuheld=1': n for n in range(2, 11)}}
BAD_VALUES = ['', '0', '00', '01', '010', '0x8', '0xa', '0b1', '+2', '-1', '-8', '8x', '10x',
              '2,', '8k', '11', '12', '18', '100', '4294967297', '4294967306', '9' * 90, '=8', '"8"', 'ten']
BAD = [f'cpus={v}{held}' for v in BAD_VALUES for held in ('', ' sfcpuheld=1')] + [
    '', '-v', 'sfcpuheld=1', 'cpus sfcpuheld=1', 'cpus', 'cpus =8 sfcpuheld=1', 'cpus = 8 sfcpuheld=1',
    'cpus=10 cpus=10 sfcpuheld=1', 'cpus=10 cpus=2 sfcpuheld=1', 'cpus=2 cpus=10 sfcpuheld=1',
    'cpus=11 cpus=10 sfcpuheld=1', 'cpus=10 cpus sfcpuheld=1', 'cpus cpus=10 sfcpuheld=1',
    'cpus=1 cpus=1', 'cpus=10', 'cpus=2', 'cpus=1 sfcpuheld=1', 'cpus=1 sfcpuheld=0',
    'cpus=10 sfcpuheld=0', 'cpus=10 sfcpuheld', 'cpus=10 sfcpuheld=11', 'cpus=10 sfcpuheld=1 sfcpuheld=0',
    'cpus=10 sfcpuheld=1 sfcpuheld=1', 'cpus=10 sfcpuheld=1 sfcpuheld', 'cpus=10 sfcpuheld=1 cpumask=0x3ff',
    'cpus=10 sfcpuheld=1 cpumask', 'cpus=1 cpumask=1', 'CPUS=10 sfcpuheld=1', 'xcpus=10 sfcpuheld=1',
    '-cpus=10 sfcpuheld=1', 'cpusx=10 sfcpuheld=1']
# Lookalikes that neither side counts
LOOSE = {'xcpus=3 cpus=10 cpusx=4 sfcpuheld=1 ncpus=2': 10, '  cpus=10   -v  sfcpuheld=1  ': 10,
         '-cpus cpus=9 sfcpuheld=1 CPUS=1': 9, 'sfcpuheld=1 debug=0x14e cpus=8': 8,
         'cpus=10 sfcpuheld=1 xcpumask=1 cpumaskx=1': 10}


def model(line):
    """An independent reading of the rules."""
    words = [word.partition('=') for word in line.split(' ') if word]
    values = {name: [value if equals else None for n, equals, value in words if n == name]
              for name in ('cpus', 'sfcpuheld', 'cpumask')}
    if len(values['cpus']) != 1 or values['cpumask']:
        return -1
    if values['cpus'][0] not in [str(n) for n in range(1, 11)]:
        return -1
    count = int(values['cpus'][0])
    return count if values['sfcpuheld'] == ['1'] * (count > 1) else -1


def function(text, head):
    start = text.index(head)
    return text[start:text.index('\n}\n', start) + 3] + '\n'


def compile_values(out, *edits):
    """values.c with this check, the schema and XNU's parser, under the sanitizers."""
    text = CPUARGS
    for old, new in edits:
        if text.count(old) != 1:
            raise ValueError(f'expected one {old!r}')
        text = text.replace(old, new)
    out.mkdir()
    (out / 'cpuargs.inc').write_text(text)
    xnu = (Path(os.environ['SF_XNU']) / 'pexpert/gen/bootargs.c').read_text()
    (out / 'xnu.inc').write_text(''.join(function(xnu, head) for head in (
        'static boolean_t\nisargsep(char c)\n', 'static int\nargstrcpy2(\n', 'static int\nargnumcpy(',
        'static int\ngetval(\n', 'static boolean_t\nPE_parse_boot_argn_internal(\n')))
    (out / 'values.c').write_text((HERE / 'values.c').read_text())
    chips = (Path(os.environ['SF_LAB']) / 'src/soc.h').read_text()
    (out / 'soc.h').write_text(''.join(re.findall(r'^#define T(?:8103|6000) .*\n', chips, re.M)))
    schema = HERE.parent / 't6000-stage'
    subprocess.run(['cc', '-O1', '-g', '-Wall', '-Wextra', '-Werror', '-Wno-sign-compare', '-Wno-unused',
                    '-DPDSF_HOST', '-fsanitize=address,undefined', '-fno-sanitize-recover=all',
                    f'-I{out}', f'-I{schema}', f'-I{B1 / "src"}', str(out / 'values.c'),
                    str(schema / 'aura-schema.c'), str(B1 / 'src/pdsf.c'), '-o', str(out / 'values')],
                   check=True)
    return out / 'values'


def values(program, lines):
    output = subprocess.run([program], input='\n'.join(lines) + '\n', stdout=subprocess.PIPE,
                            text=True, check=True).stdout
    rows = [tuple(map(int, row.split())) for row in output.splitlines()]
    if len(rows) != len(lines):
        raise AssertionError('lost a result')
    return rows


def stage(name, lines, chip, after=0):
    """The stage object's messages for each command line, without the payload address."""
    data = b''
    for line in lines:
        payload = (pack.record(pack.CONFIG, b'bootargs=' + line.encode() + b'\n') +
                   pack.record(pack.KERNEL, b'not a kernel') + pack.record(pack.RAMDISK, b'not a disk') +
                   pack.record(pack.END))
        data += struct.pack('<3I', chip, after, len(payload)) + payload
    output = subprocess.run([os.environ['SF_QEMU'], '-cpu', 'max', Path(os.environ['SF_STAGES']) / name],
                            input=data, stdout=subprocess.PIPE, check=True).stdout.decode()
    output = re.sub(r'(SiliconForest payload at )\w+', r'\1ADDRESS', output)
    runs = output.split('RETURN -1\n')
    if runs.pop() or len(runs) != len(lines):
        raise AssertionError('unexpected stage result:\n' + output[-500:])
    return [run.strip().splitlines() for run in runs]


class CpuArgs(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        cls.values = compile_values(Path(cls.tmp.name) / 'values')
        rng = random.Random(314)
        words = ['-v', 'serial=3', ' ', 'cpus', 'cpus=', 'cpus=0', 'cpus=01', 'cpus=11', 'cpus=0x9', 'xcpus=2',
                 'cpus=1', 'cpus=2', 'cpus=8', 'cpus=9', 'cpus=10', 'cpus=10', 'sfcpuheld=1', 'sfcpuheld=1',
                 'sfcpuheld=1', 'sfcpuheld', 'sfcpuheld=0', 'cpumask=3', 'cpumask', '=', '=8']
        cls.fuzz = [' '.join(rng.choices(words, k=rng.randrange(1, 7))) for _ in range(20000)]
        # Every value of up to three characters from the ones either parser treats specially.
        cls.short = [f'cpus={"".join(v)}{held}' for held in ('', ' sfcpuheld=1') for n in range(4)
                     for v in itertools.product('0128 9xbk-=', repeat=n)]

    def test_exact_counts(self):
        cases = GOOD | LOOSE
        self.assertEqual([row[0] for row in values(self.values, list(cases))], list(cases.values()))
        self.assertEqual([model(line) for line in cases], list(cases.values()))
        every = [f'cpus={n}{held}' for n in range(1200) for held in ('', ' sfcpuheld=1')]
        accepted = [line for line, row in zip(every, values(self.values, every)) if row[0] != -1]
        self.assertEqual(accepted, list(GOOD))

    def test_malformed_and_duplicates(self):
        for line, row in zip(BAD, values(self.values, BAD)):
            with self.subTest(line=line):
                self.assertEqual((row[0], model(line)), (-1, -1))

    def test_against_model_schema_and_xnu(self):
        lines = self.fuzz + self.short + list(GOOD) + list(LOOSE) + BAD
        accepted = 0
        for line, (ours, schema, cpus, held, mask) in zip(lines, values(self.values, lines)):
            self.assertEqual(ours, model(line), line)
            if ours == -1:
                continue
            accepted += 1
            # XNU must read the same count, the hold exactly when it is used, and no mask.
            self.assertEqual((schema, cpus, held, mask),
                             (ours, ours, 1 if ours > 1 else ABSENT, ABSENT), line)
        self.assertGreater(accepted, 500)

    def test_checks_are_load_bearing(self):
        for name, edit, line in (
                ('duplicate', ('seen[0] != 1', '0'), 'cpus=2 cpus=10 sfcpuheld=1'),
                ('held', ('seen[1] != (cpus > 1)', '0'), 'cpus=10 sfcpuheld=1 sfcpuheld=0'),
                ('mask', ('|| seen[2]', ''), 'cpus=10 sfcpuheld=1 cpumask=1'),
                ('hold-value', ('!pdsf_cmdline_has(cmdline, "sfcpuheld=1")', '0'), 'cpus=10 sfcpuheld=0')):
            with self.subTest(name=name):
                program = compile_values(Path(self.tmp.name) / name, edit)
                self.assertEqual([values(p, [line])[0][0] for p in (self.values, program)], [-1, 10])

    def test_gate_refuses_t6000(self):
        lines = [f'rd=md0 {line}' for line in [*GOOD, *LOOSE, *BAD]]
        for name in ('release', 'lab'):
            for run in stage(name, lines, J314S):
                self.assertEqual(run[1:], [GATE])

    def test_t8103_is_unchanged(self):
        lines = [f'rd=md0 {line}' for line in [*GOOD, *LOOSE, *BAD, *self.fuzz[:2000]]]
        release, lab = (stage(name, lines, J293) for name in ('release', 'lab'))
        self.assertEqual(release, lab)
        last = {line[7:]: run[-1] for line, run in zip(lines, lab)}
        self.assertTrue(last['cpus=8 sfcpuheld=1'].startswith(KERNEL))
        self.assertTrue(last['cpus=1 sfcpuheld=1'].startswith(KERNEL))
        self.assertTrue(last['cpus=11 cpus=10 sfcpuheld=1'].startswith('PDSF: bootargs: cpus= is 1..8'))
        for n in (9, 10):
            self.assertEqual(last[f'cpus={n} sfcpuheld=1'], 'PDSF: bootargs: cpus= is 1..8')
        self.assertEqual(last['cpus=2'], 'PDSF: more than one processor needs sfcpuheld=1 in bootargs')

    def test_t6000_path_in_the_linked_object(self):
        lines = [f'rd=md0 {line}' for line in [*GOOD, *LOOSE, *BAD, *self.fuzz[:2000]]]
        for line, run in zip(lines, stage('lab', lines, J293, after=J314S)):
            if model(line) == -1:
                self.assertEqual(run[-1], REFUSED, line)
            else:
                self.assertTrue(run[-1].startswith(KERNEL), (line, run))
        # XNU also splits at a tab. The config parser refuses one before this code.
        run, = stage('lab', ['rd=md0 cpus=10 sfcpuheld=1\tcpus=2'], J293, after=J314S)
        self.assertEqual(run[-1], 'PDSF: config: bootargs: not printable ASCII')

    def test_overlay_keeps_the_gate_and_release_source(self):
        held = hold.overlay(RELEASE, STRICT)
        text = cpuargs.overlay(held, CPUARGS)
        self.assertEqual(text.count(cpuargs.GATE), 1)
        self.assertEqual(cpuargs.GATE, hold.GATE)
        body = text[text.index(cpuargs.ENTRY):]
        self.assertLess(body.index(cpuargs.GATE), body.index('j314s_cmdline_cpus('))
        self.assertLess(body.index('j314s_cmdline_cpus('), body.index('j314s_hold_secondaries('))
        # Undoing the insertions gives the hold overlay, then the release source.
        undone = text.replace(CPUARGS + '\n', '').replace(cpuargs.NEW_LIMIT, cpuargs.LIMIT)
        self.assertEqual(undone, held)
        self.assertEqual(undone.replace(STRICT + '\n', '').replace(hold.STRICT_CALL, hold.CALL), RELEASE)
        # The linked object was built from this text, plus the stage's own hold adapter.
        built = (Path(os.environ['SF_LAB']) / 'src/pdsf_boot.c').read_text()
        adapter = ('if (sf_finish_hold(cpu, stub + EL2_HOLD_ENTRY, reg, stub, (u64)ack, magic)) '
                   'fail("hold dispatch mismatch\\n");')
        self.assertEqual(built, text.replace('smp_forget_call(cpu);', adapter))

    def test_overlay_refuses_other_sources(self):
        held = hold.overlay(RELEASE, STRICT)
        gate, limit = cpuargs.GATE, cpuargs.LIMIT
        for name, bad in {
                'no hold': RELEASE, 'twice': cpuargs.overlay(held, CPUARGS), 'no gate': held.replace(gate, ''),
                'late gate': held.replace(gate, '').replace(limit, limit + gate),
                'open gate': held.replace('chip_id != T8103', 'chip_id != T8103 && chip_id != T6000'),
                'other limit': held.replace('cpus= is 1..8', 'cpus= is 1..10')}.items():
            with self.subTest(name=name), self.assertRaises(ValueError):
                cpuargs.overlay(bad, CPUARGS)


if __name__ == '__main__':
    unittest.main()
