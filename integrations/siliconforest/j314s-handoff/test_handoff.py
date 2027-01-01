#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Offline checks of the J314s handoff planner against an independent Python model.

  python3 -B test_handoff.py --probe RESULT -v
  python3 -B test_handoff.py --probe RESULT --linux-dt /sys/firmware/devicetree/base

RESULT is the output of `nix-build --no-out-link`. All addresses in the suite are synthetic and
random. --linux-dt rehearses with the ranges of this laptop's current boot and prints no address.
"""
import argparse
from collections import namedtuple
import json
from pathlib import Path
import random
import struct
import subprocess
import sys
import unittest

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent / 't6000-stage'), str(HERE.parent / 'm1-native-boot/b1')]
from test_b1 import adt_build
from test_stage import node, sample, words

PAGE, MIB, GIB = 1 << 14, 1 << 20, 1 << 30
REQUIRED = (2, 4, 50, 57, 94, 95, 157)
STRIDE, WIDTH, HEIGHT = 12096, 3024, 1964
PROBE = None


def up(value, to=PAGE):
    return (value + to - 1) & -to


class Boot:
    """One synthetic handoff. Fields can be changed before run()."""

    def __init__(self, seed=0):
        r = random.Random(seed)
        self.dram = (1 << 40, r.choice((16, 32)) * GIB)
        self.ram = self.dram[0] + r.randrange(1, 4096) * PAGE
        top = self.dram[0] + self.dram[1] - r.randrange(400, 800) * MIB
        self.ram_size = top - self.ram
        self.virt = 0xfffffe0007004000
        # Apple's order: low firmware, usable RAM with coprocessor logs in it, carveouts on top.
        at = self.ram + 48 * MIB
        self.logs = [(at + i * MIB, 0x24000 - i * 0x123) for i in range(3)]
        self.maps = {'SEPFW': (at + 16 * MIB, 0x5b0000), 'TrustCache': (at + 24 * MIB, 0x51234),
                     'preoslog': (at + 32 * MIB, 0x40000), 'MemoryMapReserved-3': (0, 0)}
        self.adt_at = at + 40 * MIB
        self.data_top = at + 48 * MIB
        self.stage_top = self.data_top + r.randrange(1, 64 * MIB) // 16 * 16
        self.carveouts = {}
        for region in REQUIRED:
            top = up(top + r.randrange(0, 64) * PAGE)
            self.carveouts[f'region-id-{region}'] = (top, r.randrange(1, 1024) * PAGE)
            top += sum(self.carveouts[f'region-id-{region}'][1:])
        self.vram = (up(top, MIB), 0x57ac000)
        self.sram = [(0x293c00000, 0x80000)]
        self.extra = []
        self.video = [self.vram[0], 1, STRIDE, WIDTH, HEIGHT, 0x1001e]
        self.reserve, self.fixed, self.display, self.tamper = 64 * MIB, 0, 2, 0
        self.image, self.ramdisk = 40 * MIB + 12345, 80 * MIB
        self.revision, self.size_delta = 3, 0
        self.edit = lambda tree: None

    def tree(self):
        tree = sample()
        chosen = node('chosen', **{'dram-base': words(self.dram[0]), 'dram-size': words(self.dram[1])})
        chosen.children = [
            node('memory-map', **{k: words(*v) for k, v in self.maps.items()}),
            node('carveout-memory-map', **{k: words(*v) for k, v in self.carveouts.items()})]
        dcp = node('dcp')
        dcp.children = [node('iop-dcp-nub', **{'segment-ranges': b''.join(
            struct.pack('<QQQII', base, 0, base, size, 10) for base, size in self.logs + self.sram)})]
        tree.find('/arm-io').children.append(dcp)
        tree.children += [chosen, node('vram', reg=words(*self.vram)), node('pram', reg=words(0, 0))]
        self.edit(tree)
        return adt_build(tree)

    def input(self, adt=None):
        adt = self.tree() if adt is None else adt
        ba = bytearray(0x480)
        struct.pack_into('<HH4x4Q6QI4xQI', ba, 0, self.revision, 2, self.virt, self.ram, self.ram_size,
                         self.data_top, *self.video, 0, self.virt + self.adt_at - self.ram,
                         len(adt) + self.size_delta)
        ba[0x6c:0x74] = b'firmware'
        params = struct.pack('<8Q', self.stage_top, self.reserve, self.fixed, self.image,
                             self.ramdisk, self.display, self.tamper, len(self.extra))
        return params + bytes(ba) + b''.join(words(*r) for r in self.extra) + adt


Result = namedtuple('Result', 'reserved outside layout args')


def execute(data, sanitized):
    bin_ = PROBE / 'bin'
    cmd = [bin_ / 'probe-sanitized'] if sanitized else [bin_ / 'qemu-aarch64', '-cpu', 'max', bin_ / 'probe']
    run = subprocess.run(cmd, input=data, capture_output=True, timeout=60)
    if run.returncode not in (0, 77) or run.stderr:
        raise AssertionError(f'probe status {run.returncode}: {run.stderr[-2000:]!r}')
    return run


def parse(run):
    lines = run.stdout.decode().splitlines()
    if run.returncode:
        assert len(lines) == 1, lines
        return lines[0].removeprefix('REFUSED ')
    _, count, outside = lines[0].split()
    ranges = [tuple(int(x, 16) for x in line.split()) for line in lines[1:1 + int(count)]]
    layout, args = lines[1 + int(count):]
    return Result(ranges, int(outside), [int(x, 16) for x in layout.split()], bytes.fromhex(args))


def probe(boot, adt=None):
    data = boot.input(adt)
    results = [parse(execute(data, sanitized)) for sanitized in (False, True)]
    assert results[0] == results[1], results
    return results[0]


def model(boot):
    """Expected (ranges, layout) from the same inputs, sharing no code with the planner."""
    adt = boot.tree()
    dram_end = sum(boot.dram)
    sources = [*boot.maps.values(), *(v for k, v in boot.carveouts.items() if k != 'region-id-24'),
               (boot.adt_at, len(adt)), *boot.logs, boot.vram, *boot.extra]
    ranges = sorted((a // PAGE * PAGE, up(a + n)) for a, n in sources
                    if n and boot.dram[0] <= a < dram_end)
    ram_end = boot.ram + boot.ram_size
    floor = max([boot.stage_top + boot.reserve] + [b for a, b in ranges if a < ram_end])
    base = boot.fixed or up(floor, 32 * MIB)
    sep, tc, log = (boot.maps[k][1] for k in ('SEPFW', 'TrustCache', 'preoslog'))
    guest = base + 16 * MIB + up(len(adt)) + up(tc)
    fields = [base, 0xfffffe0010000000 + base % (32 * MIB), ram_end - base, guest]
    at = guest + up(boot.image)
    for size in (sep, log, PAGE, up(len(adt) + 1024), tc, boot.ramdisk):
        fields.append(at)
        at += up(size)
    return ranges, fields + [at]


class Handoff(unittest.TestCase):
    def refuse(self, reason, **fields):
        boot = Boot()
        for key, value in fields.items():
            self.assertTrue(hasattr(boot, key))
            setattr(boot, key, value)
        self.assertEqual(probe(boot), reason)

    def edit(self, reason, change):
        self.refuse(reason, edit=change)

    def accept(self, boot):
        got = probe(boot)
        self.assertIsInstance(got, Result, got)
        ranges, layout = model(boot)
        self.assertEqual(sorted(got.reserved), ranges)
        self.assertEqual(got.layout, layout)
        self.assertEqual(got.outside, len(boot.sram))
        expected = bytearray(boot.input()[64:64 + 0x480])
        struct.pack_into('<4Q', expected, 8, layout[1], layout[0], layout[2], layout[10])
        struct.pack_into('<Q', expected, 48, boot.display)
        struct.pack_into('<Q', expected, 96, layout[1] + layout[7] - layout[0])
        self.assertEqual(got.args, expected)  # every other firmware byte survives
        for start, end in ranges:
            self.assertTrue(end <= layout[0] or start >= layout[0] + layout[2])
        return got

    def test_varied_firmware(self):
        bases = set()
        for seed in range(24):
            with self.subTest(seed=seed):
                got = self.accept(Boot(seed))
                bases.add(struct.unpack_from('<Q', got.args, 40)[0])
        self.assertGreater(len(bases), 20)

    def test_framebuffer_on_either_side(self):
        boot = Boot()
        self.assertGreater(boot.vram[0], boot.ram + boot.ram_size)
        self.accept(boot)
        # Below the guest, as in the emulator fixture, but far above the stage. XNU must move up.
        base = up(boot.stage_top + 512 * MIB, MIB)
        boot.vram = (base, boot.vram[1])
        boot.video[0] = base
        self.assertGreaterEqual(self.accept(boot).layout[0], base + boot.vram[1])

    def test_moves_above_reservations(self):
        for name in ('logs', 'carveouts', 'extra'):
            with self.subTest(name=name):
                boot = Boot()
                before = self.accept(boot).layout[0]
                hole = (before + 100 * MIB, PAGE)
                if name == 'carveouts':
                    boot.carveouts['region-id-200'] = hole
                else:
                    getattr(boot, name).append(hole)
                self.assertGreater(self.accept(boot).layout[0], hole[0])

    def test_reservation_near_top(self):
        boot = Boot()
        self.refuse('NO_ROOM', extra=[(boot.ram + boot.ram_size - PAGE, PAGE)])
        self.accept_extra((boot.ram + boot.ram_size, PAGE))

    def accept_extra(self, extra):
        boot = Boot()
        boot.extra = [extra]
        self.accept(boot)

    def test_boundary_is_exclusive(self):
        boot = Boot()
        boot.fixed = up(boot.stage_top + boot.reserve, 32 * MIB)
        boot.extra = [(boot.fixed - PAGE, PAGE)]
        self.accept(boot)
        boot.extra = [(boot.fixed - PAGE, PAGE + 1)]
        self.assertEqual(probe(boot), 'FIXED_BASE')

    def test_usable_ram_region(self):
        boot = Boot()
        boot.carveouts['region-id-24'] = (boot.ram, boot.ram_size)
        self.accept(boot)
        boot.carveouts['region-id-24'] = (boot.ram, boot.ram_size - PAGE)
        self.assertEqual(probe(boot), 'USABLE_RAM')

    def test_every_gpu_and_coprocessor_region(self):
        for name in ('region', 'gpu-region', 'gfx-shared-region', 'gfx-shared-l2-region', 'gfx-handoff'):
            with self.subTest(name=name):
                boot = Boot()
                at = self.accept(boot).layout[0] + 64 * MIB

                def add(tree, size=words(PAGE)):
                    sgx = node('sgx', **{name + '-base': words(at), name + '-size': size})
                    tree.find('/arm-io').children.append(sgx)
                boot.edit = add
                self.assertGreater(probe(boot).layout[0], at)
                boot.edit = lambda tree: add(tree, b'\0' * 4)
                self.assertEqual(probe(boot), 'DEVICE_REGION')

    def test_video(self):
        base = Boot().vram[0]
        for reason, field, value in [
                ('VIDEO_NOT_VRAM', 0, base + PAGE), ('VIDEO_NOT_VRAM', 0, base & 0xffffffff),
                ('VIDEO_NOT_VRAM', 0, (1 << 40) + 192 * MIB),  # the emulator's fixed address
                ('VIDEO_NOT_VRAM', 2, STRIDE * 8), ('VIDEO_STRIDE', 2, STRIDE - 4),
                ('VIDEO_STRIDE', 2, STRIDE + 2), ('VIDEO_STRIDE', 2, 1 << 62),
                ('VIDEO_PANEL', 3, WIDTH - 1), ('VIDEO_PANEL', 4, 1890), ('VIDEO_PANEL', 4, 0),
                ('VIDEO_DEPTH', 5, 32), ('VIDEO_DEPTH', 5, 0x1011e), ('VIDEO_DEPTH', 5, 0x2001e)]:
            with self.subTest(field=field, value=value):
                boot = Boot()
                boot.video[field] = value
                self.assertEqual(probe(boot), reason)
        self.edit('VRAM', lambda t: t.children.remove(t.find('/vram')))
        self.refuse('VRAM', vram=(base, 0))

    def test_finished_page(self):
        for tamper in range(1, 13):
            with self.subTest(tamper=tamper):
                self.refuse('VIDEO_CHANGED' if tamper <= 6 else 'BOOT_ARGS_LAYOUT', tamper=tamper)
        self.refuse('DISPLAY_MODE', display=0)

    def test_boot_args(self):
        boot = Boot()
        self.refuse('BOOT_ARGS', revision=0)
        self.refuse('BOOT_ARGS', revision=4)
        self.refuse('BOOT_ARGS', ram=boot.ram + 4096)
        self.refuse('BOOT_ARGS', ram_size=0)
        self.refuse('BOOT_ARGS', ram_size=(1 << 64) - PAGE)
        self.refuse('BOOT_ARGS', data_top=boot.ram + boot.ram_size + PAGE)
        self.refuse('ADT_POINTER', adt_at=boot.ram - PAGE)
        self.refuse('ADT_POINTER', adt_at=boot.ram + boot.ram_size - 8)
        self.refuse('ADT_POINTER', size_delta=4)
        self.refuse('ADT_POINTER', virt=(1 << 64) - 8 - (boot.adt_at - boot.ram))
        self.refuse('DRAM', dram=(boot.dram[0] - PAGE, boot.dram[1]))
        self.refuse('DRAM', dram=(boot.dram[0], 32 * GIB + PAGE))
        self.refuse('DRAM', dram=(boot.dram[0], 8 * GIB))
        self.refuse('DRAM', dram=(boot.dram[0], 4096 * GIB))
        self.refuse('STAGE_TOP', stage_top=boot.data_top - 16)
        self.refuse('STAGE_TOP', stage_top=(1 << 64) - 16)
        self.refuse('NO_ROOM', image=1 << 63)
        self.refuse('NO_ROOM', ramdisk=boot.ram_size)

    def test_tree(self):
        carve, maps = '/chosen/carveout-memory-map', '/chosen/memory-map'
        nub = '/arm-io/dcp/iop-dcp-nub'

        def put(path, name, value):
            return lambda tree: tree.find(path).set(name, value)

        def drop(path, name):
            def change(tree):
                target = tree.find(path)
                target.props = [p for p in target.props if p[0] != name]
            return change

        def twice(path, name):
            def change(tree):
                target = tree.find(path)
                target.props.append(next(list(p) for p in target.props if p[0] == name))
            return change

        def flag(tree):
            next(p for p in tree.find(carve).props if p[0] == 'region-id-94')[1] |= 1 << 31

        self.edit('BOARD', put('/', 'target-type', b'J293\0'))
        self.edit('BOARD', put('/arm-io', 'compatible', b'arm-io,t8103\0'))
        self.edit('DRAM', drop('/chosen', 'dram-size'))
        self.edit('DRAM', twice('/chosen', 'dram-base'))
        for region in REQUIRED:
            self.edit('REQUIRED_CARVEOUT', drop(carve, f'region-id-{region}'))
            self.edit('REQUIRED_CARVEOUT', put(carve, f'region-id-{region}', words(0, 0)))
        self.edit('REQUIRED_CARVEOUT', twice(carve, 'region-id-2'))
        self.edit('MAP_ENTRY', put(carve, 'region-id-9', words(1)))
        self.edit('MAP_ENTRY', flag)
        self.edit('RANGE_WRAPS', put(carve, 'region-id-9', words(1 << 40, (1 << 64) - 1)))
        self.edit('RANGE_CROSSES_DRAM', put(carve, 'region-id-9', words((1 << 40) - PAGE, 2 * PAGE)))
        self.edit('FIRMWARE_BLOBS', drop(maps, 'SEPFW'))
        self.edit('FIRMWARE_BLOBS', put(maps, 'TrustCache', words(1 << 40, PAGE)))
        self.edit('DCP_FIRMWARE', drop(nub, 'segment-ranges'))
        self.edit('SEGMENT_RANGES', put(nub, 'segment-ranges', bytes(31)))
        self.edit('CARVEOUT_MAP', lambda t: t.find('/chosen').children.pop())
        self.edit('MEMORY_MAP', lambda t: t.find('/chosen').children.pop(0))

        def many(tree):
            for i in range(300, 500):
                tree.find(carve).set(f'region-id-{i}', words(1 << 40, PAGE))
        self.edit('TOO_MANY_RANGES', many)

    def test_restore_tree_placeholders(self):
        # Aurora's extracted restore trees have zeroes where iBoot fills in addresses.
        self.refuse('VRAM', vram=(0, 0))
        self.refuse('REQUIRED_CARVEOUT', carveouts={})

    def test_damaged_trees(self):
        boot, rng = Boot(), random.Random(314)
        adt = boot.tree()
        for n in [*range(0, 64), *rng.sample(range(64, len(adt)), 200)]:
            self.assertIn(parse(execute(boot.input(adt[:n]), True)), ('ADT_INVALID', 'ADT_POINTER'))
        accepted = 0
        for _ in range(400):
            damaged = bytearray(adt)
            for _ in range(rng.choice((1, 1, 4))):
                damaged[rng.randrange(len(adt))] ^= 1 << rng.randrange(8)
            got = parse(execute(boot.input(bytes(damaged)), True))
            if isinstance(got, Result):
                accepted += 1
                base, size = got.layout[0], got.layout[2]
                self.assertTrue(all(b <= base or a >= base + size for a, b in got.reserved))
        self.assertGreater(accepted, 0)


def rehearse(root, image, ramdisk):
    """Rebuild a handoff from the Linux tree Aura made this boot. It is not the original Apple tree."""
    def cells(path):
        raw = path.read_bytes()
        return list(struct.iter_unpack('>QQ', raw))

    def value(path):
        return struct.unpack('>I', path.read_bytes())[0]

    fb, = (root / 'chosen').glob('framebuffer@*')
    reserved = [(n.name.split('@')[0], *cells(n / 'reg')[0])
                for n in (root / 'reserved-memory').iterdir() if (n / 'reg').exists()]
    reserved = [r for r in reserved if r[1] and r[2]]
    banks = [r for n in root.glob('memory@*') for r in cells(n / 'reg')]
    boot = Boot()
    boot.ram, boot.ram_size = max(banks, key=lambda r: r[1])
    end, middle = boot.ram + boot.ram_size, boot.ram + boot.ram_size // 2
    highest = max(a + n for _, a, n in reserved)
    boot.dram = (1 << 40, up(highest, GIB) - (1 << 40))
    boot.data_top = boot.stage_top = max(a + n for _, a, n in reserved if a < middle)
    boot.vram, = [r[1:] for r in reserved if r[0] == 'framebuffer']
    scan, = cells(fb / 'reg')
    boot.video = [scan[0], 1, value(fb / 'stride'), value(fb / 'width'), value(fb / 'height'), 0x1001e]
    names = {'dcp_data': 50, 'region57': 57, 'region94': 94, 'region95': 95, 'region157': 157}
    named = {f'region-id-{names[n]}': (a, s) for n, a, s in reserved if n in names}
    others = {f'region-id-{300 + i}': (a, s) for i, (_, a, s) in enumerate(reserved)}
    # Linux does not show the TZ windows, trust cache, log or Apple tree addresses.
    spare = sum(boot.dram) - PAGE
    boot.carveouts = {**named, **others, 'region-id-2': (spare, PAGE), 'region-id-4': (spare, PAGE)}
    sep, = [r[1:] for r in reserved if r[0] == 'sep-firmware']
    boot.maps = {'SEPFW': sep, 'TrustCache': (sep[0], 0x58000), 'preoslog': (sep[0], 0x40000)}
    boot.adt_at = boot.ram
    boot.logs = [(a, s) for n, a, s in reserved if n in ('os-log', 'asc-firmware')]
    boot.sram, boot.image, boot.ramdisk = [], image, ramdisk
    got = probe(boot)
    if isinstance(got, str):
        return dict(status='REFUSED', reason=got)
    guest = got.layout[0], got.layout[0] + got.layout[2]
    clear = all(a + n <= guest[0] or a >= guest[1] for _, a, n in reserved)
    # The same image where the emulator fixture puts it: 1 TiB plus 256 MiB, 8 GiB of RAM.
    fixture = (1 << 40) + 256 * MIB, (1 << 40) + 8 * GIB
    return dict(
        status='REHEARSAL_PLACED' if clear else 'CONFLICT',
        linux_reservations=len(reserved), model_matches=got.layout == model(boot)[1],
        reservations_inside_usable_ram=sum(boot.ram <= a < end for _, a, _ in reserved),
        framebuffer_above_usable_ram=boot.vram[0] >= end,
        usable_ram_starts_at_dram_base=boot.ram == boot.dram[0],
        matches_fixture_base=guest[0] == fixture[0], matches_fixture_end=guest[1] == fixture[1],
        stand_ins=['TZ windows', 'TrustCache', 'preoslog', 'ADT address', 'DRAM size', 'text scale'],
        original_boot_args_observed=False, install_eligible=False, hardware_boot_observed=False)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--probe', type=Path, required=True)
    parser.add_argument('--linux-dt', type=Path)
    parser.add_argument('--collection', type=Path, help='size the rehearsal with this kernel collection')
    parser.add_argument('--ramdisk', type=Path, help='and this root image')
    args, rest = parser.parse_known_args()
    PROBE = args.probe.resolve()
    if args.linux_dt:
        image, ramdisk = 40 * MIB, 80 * MIB
        if args.collection:
            from test_b1 import macho_model
            low, high, *_ = macho_model(args.collection.read_bytes())
            image = high - low
        if args.ramdisk:
            ramdisk = args.ramdisk.stat().st_size
        result = rehearse(args.linux_dt, image, ramdisk)
        print(json.dumps(result, indent=2))
        sys.exit(0 if result['status'] == 'REHEARSAL_PLACED' and result['model_matches'] else 77)
    unittest.main(argv=sys.argv[:1] + rest)
