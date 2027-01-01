# SPDX-License-Identifier: MIT
"""Run the stage's payload file path on Aura's own heap, before and after the heap overlay.

Addresses are synthetic. No device is contacted."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent / name) for name in ('j314s-handoff', 'j314s-transport', 'm1-native-boot/b1')]
import test_handoff as handoff
import test_transport as transport
from test_b1 import adt_parse, macho_model
from test_stage import node, u32, words

PAGE, MIB, GIB = 1 << 14, 1 << 20, 1 << 30
OPTIONS = None
TIMEOUT, STATUS_ERROR, WRONG_TAG, SHORT, EMPTY = 1, 2, 3, 4, 5


class Machine(handoff.Boot):
    """A firmware handoff whose heap starts at data_top."""

    def __init__(self, seed=0):
        super().__init__(seed)
        self.data_top += 0x3440  # Aura aligns the heap itself
        self.edit = self.complete

    @staticmethod
    def complete(tree):
        tree.children.append(node('defaults'))
        tree.find('/arm-io/uart0').set('AAPL,phandle', u32(99))
        tree.find('/arm-io/uart0').set('compatible', b'uart-1,samsung\0')
        tree.find('/arm-io').set('device_type', b'soc\0')
        for i, cpu in enumerate(tree.find('/cpus').children):
            cpu.set('state', b'waiting\0' if i else b'running\0')
            cluster = 0 if i < 2 else 1 if i < 6 else 2
            cpu.set('reg', u32((cluster << 8) + i - (0, 2, 6)[cluster]))
        for path in ('/', '/arm-io'):
            tree.find(path).set('#address-cells', u32(2))
            tree.find(path).set('#size-cells', u32(2))

    def lab(self):
        """The emulator fixture: 8 GiB from the DRAM base and the panel at 192 MiB."""
        self.dram = self.ram, self.ram_size = (1 << 40, 8 * GIB)
        self.data_top = self.ram + 0x0a123440
        at = self.ram + 64 * MIB
        self.maps = {'SEPFW': (at, 0x5d8000), 'TrustCache': (at + 16 * MIB, 0x58000),
                     'preoslog': (at + 24 * MIB, 0x40000)}
        self.logs, self.adt_at = [(at + 32 * MIB, 0x24000)], at + 40 * MIB
        self.dram = (1 << 40, 16 * GIB)  # the carveouts lie above usable RAM
        top = self.ram + self.ram_size
        for name, (_, size) in self.carveouts.items():
            self.carveouts[name] = (top, size)
            top += size
        self.vram = (self.ram + 192 * MIB, handoff.up(12096 * 1964))
        self.video[0] = self.vram[0]
        return self

    def in_ram(self):
        found = [r for r in (*self.maps.values(), *self.logs, self.vram, *self.carveouts.values())
                 if r[1] and self.ram <= r[0] < self.ram + self.ram_size]
        return found


class Payload:
    """A signed file on a partition, with what it should turn into."""

    def __init__(self, folder, name, file, kernel, root, single=False):
        self.single = single
        self.folder, self.name, self.root = folder, name, root
        self.size = file.stat().st_size
        self.disk = transport.Disk(folder / f'{name}.img', file.read_bytes())
        self.low, self.high, self.entry, _, self.image = macho_model(kernel.read_bytes())
        self.patches = {}

    def patch(self, kind):
        if kind not in self.patches:
            path = self.folder / f'{self.name}-{kind}.patch'
            changes = self.disk.fragment() if kind == 'fragmented' else {}
            with path.open('w') as file:
                for offset, value in changes.items():
                    file.writelines(f'{offset + i} {b:x}\n' for i, b in enumerate(value)
                                    if self.disk.data[offset + i] != b)
            self.patches[kind] = path
        return self.patches[kind]


def run(program, payload, machine, *, disk='plain', check=True, **keys):
    """One process. Returns its report, after checking everything a booted one placed."""
    with tempfile.TemporaryDirectory(dir=payload.folder) as tmp:
        tmp = Path(tmp)
        adt = machine.tree()
        (tmp / 'ba').write_bytes(machine.input(adt)[64:64 + 0x480])
        (tmp / 'adt').write_bytes(adt)
        dump = tmp / 'dump' if check else '-'
        command = [OPTIONS.programs / 'qemu-aarch64', '-cpu', 'max', OPTIONS.programs / program,
                   payload.disk.path, payload.patch(disk), transport.UUID, tmp / 'ba', tmp / 'adt',
                   hex(machine.adt_at), payload.root, dump,
                   *(f'range={a}:{n}' for a, n in machine.in_ram()),
                   *(f'{k}={v}' for k, v in keys.items())]
        p = subprocess.run([str(x) for x in command], capture_output=True, timeout=600)
        log = p.stderr.decode(errors='replace')
        if p.returncode:
            raise AssertionError(f'status {p.returncode}: {log[-2000:]}')
        r = json.loads(p.stdout)
        r['log'] = log
        if r['result'] == 'booted' and check:
            verify(r, payload, machine, adt, dump.read_bytes())
        return r


def firmware(base, size):
    return bytes((a ^ a >> 8 ^ a >> 16 ^ 0xa5) & 0xff for a in range(base, base + size))


def verify(r, payload, machine, adt, dump):
    """Compare the placed bytes and addresses with models that share no code with the stage."""
    lay, heap = r['layout'], r['heap']
    machine.stage_top, machine.reserve = heap['layout'], r.get('reserve', machine.reserve)
    machine.image, machine.ramdisk = payload.high - payload.low, payload.root.stat().st_size
    fields = handoff.model(machine)[1]
    got = [lay[k] for k in ('base', 'guest', 'bootargs', 'adt', 'tc', 'ramdisk', 'top')]
    assert got == [fields[i] for i in (0, 3, 6, 7, 8, 9, 10)], (got, fields)
    assert (r['el2_bad'], r['root_bad'], r['held']) == (0, 0, 0 if payload.single else 9), r
    assert dump[:len(payload.image)] == payload.image, 'mapped collection'
    for name, at in (('SEPFW', fields[4]), ('TrustCache', lay['tc'])):
        base, size = machine.maps[name]
        if not r['damaged']:
            assert dump[at - lay['guest']:][:size] == firmware(base, size), name
    args = dump[lay['bootargs'] - lay['guest']:]
    command = b'rd=md0 cpus=1' if payload.single else b'rd=md0 cpus=10 sfcpuheld=1'
    assert args[0x6c:].startswith(command + b'\0'), args[0x6c:0x90]
    size, = struct.unpack_from('<I', args, 0x68)
    offset = lay['adt'] - lay['guest']
    tree, end = adt_parse(dump[offset:offset + size])
    assert end == size
    cpus = [cpu.name for cpu in tree.find('/cpus').children]
    assert cpus == ['cpu%d' % i for i in range(1 if payload.single else 10)], cpus
    assert struct.unpack_from('<4Q', args, 8) == (fields[1], lay['base'], fields[2], lay['top'])
    assert machine.ram <= lay['el2'] < lay['el2'] + PAGE <= heap['layout'] <= lay['base']
    assert heap['end'] <= lay['base']


class Heap(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temporary = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temporary.cleanup)
        cls.dir = Path(temporary.name)

    @classmethod
    def payload(cls, name='small'):
        f = OPTIONS.fixtures
        return Payload(cls.dir, name, f / name, f / 'kernel', f / 'root')

    def clean(self, r, result='booted'):
        """Ended as expected and wrote over no firmware."""
        self.assertEqual((r['result'], r['damaged']), (result, 0), (r['why'], r['log'][-1500:]))
        return r

    def test_boots(self):
        p = self.payload()
        for program in ('before', 'after'):
            for seed in range(4):
                with self.subTest(program=program, seed=seed):
                    r = self.clean(run(program, p, Machine(seed)))
                    self.assertEqual(r['gates'], 0)

    def test_platform_before_storage(self):
        p = self.payload()
        for program in ('before', 'after'):
            for chip, target, reason in ((0x8103, b'J314s\0', 'CHIP'), (0x6001, b'J314s\0', 'CHIP'),
                                         (0x6000, b'J316s\0', 'BOARD')):
                with self.subTest(program=program, chip=chip, target=target):
                    machine = Machine()
                    machine.edit = lambda tree: tree.set('target-type', target)
                    r = self.clean(run(program, p, machine, chip=chip), 'refused')
                    self.assertIn('J314s platform refused: ' + reason, r['why'])
                    self.assertEqual((r['gates'], r['commands'], r['heap']['file'], r['held']), (1, 0, 0, 0))

    def test_wrong_boot_core_stops_before_hold(self):
        p, machine = self.payload(), Machine()
        def swap(tree):
            Machine.complete(tree)
            tree.find('/cpus/cpu0').set('state', b'waiting\0')
            tree.find('/cpus/cpu9').set('state', b'running\0')
        machine.edit = swap
        self.clean(run('before', p, machine))
        r = self.clean(run('after', p, machine), 'refused')
        self.assertIn('J314s transfer refused: CPU_STATE', r['why'])
        self.assertEqual(r['held'], 0)

    def test_firmware_in_the_heaps_way(self):
        p = self.payload()
        startup = self.clean(run('after', p, Machine()))['heap']['startup']
        for offset in (0, 2 * MIB, 5 * MIB, 9 * MIB, 40 * MIB):
            machine = Machine()
            machine.logs.append((handoff.up(startup) + offset, 0x24000))
            with self.subTest(offset=offset):
                old = run('before', p, machine)
                # It boots, having written over the firmware range.
                self.assertEqual(old['result'], 'booted')
                self.assertEqual(old['damaged'] > 0, offset < 10 * MIB)
                new = self.clean(run('after', p, machine))
                self.assertGreater(new['layout']['el2'], sum(machine.logs[-1]))

    def test_startup_already_over_firmware(self):
        machine = Machine()
        machine.logs.append((handoff.up(machine.data_top) + 8 * MIB, PAGE))
        r = run('after', self.payload(), machine)
        self.assertEqual((r['result'], r['commands']), ('refused', 0))
        self.assertIn('HEAP_OVER_FIRMWARE', r['why'])
        self.assertEqual(run('before', self.payload(), machine)['result'], 'booted')

    def test_lab_fixture_panel(self):
        """The emulator's panel lies 31 MiB above its heap start."""
        p = self.payload()
        self.assertGreater(run('before', p, Machine().lab(), extra=0)['damaged'], 0)
        r = self.clean(run('after', p, Machine().lab(), extra=0))
        self.assertGreater(r['layout']['base'], sum(Machine().lab().vram))
        # With 4 MiB more, startup has reached the panel before the loader runs.
        r = run('after', p, Machine().lab())
        self.assertEqual((r['result'], r['commands']), ('refused', 0))
        self.assertIn('HEAP_OVER_FIRMWARE', r['why'])

    def sweep(self, program, p, sizes):
        def one(size):
            machine = Machine()
            machine.ram_size = size
            r = run(program, p, machine, check=False)
            stage = 'loader' if r['heap']['file'] else 'reader'
            return size, r['result'], f"{stage}: {r['why']}", r['damaged']
        with ThreadPoolExecutor(OPTIONS.jobs) as pool:
            return list(pool.map(one, sizes))

    def test_every_ram_size(self):
        """Shrink RAM from enough to none. Only refusals are allowed, and one way each."""
        p, machine = self.payload(), Machine()
        r = self.clean(run('after', p, machine))
        low, high = r['heap']['startup'] - machine.ram, r['layout']['top'] - machine.ram
        low = handoff.up(low)
        outcomes = self.sweep('after', p, range(low, high + MIB, MIB))
        # Then every page around each change of outcome.
        edges = [b[0] for a, b in zip(outcomes, outcomes[1:]) if a[1:] != b[1:]]
        self.assertGreaterEqual(len(edges), 3)
        for edge in edges:
            outcomes += self.sweep('after', p, range(edge - MIB, edge + PAGE, 4 * PAGE))
        outcomes.sort()
        kinds = []
        for size, result, why, damaged in outcomes:
            self.assertIn(result, ('refused', 'booted'), (size - low, why))
            self.assertEqual(damaged, 0)
            kind = 'booted' if result == 'booted' else why
            if kind not in kinds[-1:]:
                kinds.append(kind)
        self.assertEqual(len(kinds), len(set(kinds)), kinds)
        self.assertEqual(kinds[-1], 'booted')
        self.assertEqual(self.sweep('after', p, [high - PAGE, high])[0][1], 'refused')
        self.assertEqual(self.sweep('after', p, [high])[0][1], 'booted')
        print('after:', kinds, file=sys.stderr)
        old = self.sweep('before', p, range(low, high + MIB, 2 * MIB))
        self.assertTrue(any(result == 'fault' and 'past RAM' in why for _, result, why, _ in old), old)

    def test_failed_reads_then_another_attempt(self):
        p = self.payload()
        total = self.clean(run('after', p, Machine(), disk='fragmented'))['commands']
        cases = [(n, mode) for n in {1, 2, 3, total // 2, total - 1, total}
                 for mode in (TIMEOUT, STATUS_ERROR, WRONG_TAG, SHORT, EMPTY)]

        def one(case):
            first = run('after', p, Machine(), disk='fragmented', fail=f'{case[0]}:{case[1]}')
            second = run('after', p, Machine(), disk='fragmented', fail=f'{case[0]}:{case[1]}', attempts=2)
            return first, second
        with ThreadPoolExecutor(OPTIONS.jobs) as pool:
            for case, (first, second) in zip(cases, pool.map(one, cases)):
                with self.subTest(command=case[0], mode=case[1]):
                    self.assertIn(first['result'], ('refused', 'booted'))
                    self.assertEqual(first['damaged'], 0)
                    self.clean(second)

    def test_bad_collections_repeated(self):
        """Inflation buffers are never given back. Repeats must end in a refusal."""
        for name, why in (('understated', 'inflate failed'), ('overstated', 'no heap for the inflated')):
            with self.subTest(name):
                p, machine = self.payload(name), Machine()
                machine.ram_size = 400 * MIB
                r = self.clean(run('after', p, machine, attempts=3), 'refused')
                self.assertIn(why, r['why'])
        p, machine = self.payload('understated'), Machine()
        machine.ram_size = handoff.up(machine.data_top - machine.ram) + 56 * MIB
        r = self.clean(run('after', p, machine, attempts=100), 'refused')
        self.assertEqual(r['attempts'], 100)
        self.assertRegex(r['why'], 'NO_HEAP|could not read')

    def test_fragmented_heap(self):
        p = self.payload()
        flat = self.clean(run('after', p, Machine()))['heap']
        for frag in (40, 400, 1500):
            with self.subTest(frag=frag):
                heap = self.clean(run('after', p, Machine(), frag=frag, disk='fragmented'))['heap']
                # Holes can only save space for the file path, apart from page rounding.
                self.assertLessEqual(heap['layout'] - heap['startup'],
                                     flat['layout'] - flat['startup'] + MIB)

    def test_allocations_after_layout(self):
        """The smallest reserve leaves 16 MiB. More than the gap panics below XNU's memory."""
        p = self.payload('small-reserve-16')
        machine = Machine()
        machine.reserve = 16 * MIB
        r = self.clean(run('after', p, machine, after=15 * MIB))
        self.assertLessEqual(r['heap']['end'], r['layout']['base'])
        r = self.clean(run('after', p, machine, after=64 * MIB), 'panic')
        self.assertIn('out of memory', r['why'])
        self.assertLessEqual(r['heap']['end'], r['layout']['base'])


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--programs', type=Path, required=True)
    parser.add_argument('--fixtures', type=Path, required=True)
    parser.add_argument('--jobs', type=int, default=4)
    OPTIONS, rest = parser.parse_known_args()
    unittest.main(argv=sys.argv[:1] + rest)
