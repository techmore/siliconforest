# SPDX-License-Identifier: MIT
"""Run the J314s device tree transfer. Started by default.nix; host processes only.

`control` is the combined lab loader of ../j314s-entry, `before` selects the development
platform and `after` adds the finished-tree check.
Handover has the trees both hand over alike, Refusals those only `after` stops.
"""
import json
import os
from pathlib import Path
import random
import re
import struct
import subprocess
import tempfile
import unittest

import fixtures
from fixtures import CONFIG, TREES, Case, adt_build, aurora, drop, pack, u32, words
from test_b1 import adt_parse, align, model_edit, tiny_fileset

BIN = Path(os.environ['SF_BIN'])
QEMU = os.environ['SF_QEMU']
SEED = bytes((i * 7 + 1) % 256 for i in range(256))  # harness.c
GATE = 'PDSF: J314s platform refused: '
USB = ('dart-usb%d atc-phy%d usb-drd%d acio%d acio-cpu%d dart-acio%d apciec%d dart-apciec%d apciec%d-piodma '
       'i2c0/hpmBusManager/hpm%d atc%d-dpxbar atc%d-dpphy atc%d-dpin0 atc%d-dpin1').split()
MAP = '/chosen/memory-map'
TAKEN = re.compile(r'PDSF: XNU memory (\w+)\.\.\w+; kernel (\w+), bootargs (\w+), adt (\w+),\n'
                   r'PDSF: trustcache (\w+), ramdisk (\w+), top (\w+);')
REPORT = {}


class Handoff:
    """What one run of the loader left at the handoff."""

    def __init__(self, log, image):
        self.log, self.image = log, image
        names = 'phys', 'kernel', 'bootargs', 'adt', 'tc', 'ramdisk', 'top'
        for name, text in zip(names, TAKEN.search(log).groups()):
            setattr(self, name, int(text, 16))
        assert len(image) == self.top - self.kernel
        self.page = self.at(self.bootargs, 0x480)
        self.size, = struct.unpack_from('<I', self.page, 0x68)
        self.tree = self.at(self.adt, self.size)

    def at(self, address, size):
        return self.image[address - self.kernel:][:size]


def load(stage, case):
    """Handoff, or the loader's last message"""
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / 'image'
        run = subprocess.run([QEMU, '-cpu', 'max', BIN / stage, out], input=case.data(),
                             capture_output=True, timeout=60)
        log = run.stdout.decode()
        if run.returncode or run.stderr:
            raise AssertionError((run.returncode, run.stderr, log[-800:]))
        if log.endswith('@handoff\n'):
            return Handoff(log, out.read_bytes())
        if not log.endswith('@return -1\n') or out.exists():
            raise AssertionError(log[-800:])
        return log.removesuffix('@return -1\n').splitlines(True)[-1]


def xnu(handoff):
    """Lines XNU's code printed. The last one is DONE or a panic."""
    run = subprocess.run([BIN / 'xnu-view', hex(handoff.kernel), hex(handoff.bootargs)],
                         input=handoff.image, capture_output=True, timeout=60)
    lines = run.stdout.decode().splitlines()
    if run.returncode not in (0, 78) or (run.returncode == 0) != (lines[-1] == 'DONE'):
        raise AssertionError((run.returncode, lines[-3:], run.stderr))
    return lines


def expected(case, got, serial=True, remove=None, smp=True):
    """The finished tree from test_b1's model of the launcher's edits, not from the loader."""
    tree = adt_parse(case.packed())[0]
    sep, tc, log = (case.maps.get(k, (0, 0))[1] for k in ('SEPFW', 'TrustCache', 'preoslog'))
    at = got.kernel + align(len(tiny_fileset_image()))
    places = {'SEPFW': (at, sep), 'preoslog': (at + align(sep), log),
              'TrustCache': (got.tc, tc), 'DeviceTree': (got.adt, align(len(case.packed()) + 1024)),
              'BootArgs': (got.bootargs, 0x4000), 'Kernel-mach_header': (got.kernel, 0)}
    sets = [('/chosen', 'random-seed', SEED, False), ('/chosen', 'kernel-ctrr-to-be-enabled', u32(0), False)]
    sets += [(MAP, k, words(*places[k]), k not in ('DeviceTree', 'BootArgs'))
             for k in ('SEPFW', 'TrustCache', 'DeviceTree', 'BootArgs', 'preoslog', 'Kernel-mach_header')]
    if case.disk:
        sets.append((MAP, 'RAMDisk', words(got.ramdisk, len(case.disk)), False))
    if serial:
        sets.append(('/defaults', 'serial-device', tree.find('/arm-io/uart0').get('AAPL,phandle'), False))
    gone = [] if remove is None else ['/arm-io/' + p % remove for p in USB]
    removed = model_edit(tree, sets=sets, remove=gone, prune=not smp, oslog=True,
                         dfp=None if remove is None else f'atc{remove}')
    return adt_build(tree), removed


def tiny_fileset_image():
    from test_b1 import macho_model
    return macho_model(tiny_fileset())[4]


def setter(path, name, data):
    return lambda tree: tree.find(path).set(name, data)


def cpu(number, name, data):
    return setter(f'/cpus/cpu{number}', name, data)


class Runs(unittest.TestCase):
    def good(self, case, **model):
        """Both loaders hand over the same bytes, and they are the modelled ones."""
        before, after = load('before', case), load('after', case)
        self.assertIsInstance(after, Handoff, after)
        self.assertEqual(after.image, before.image)
        self.assertEqual(after.log, before.log)
        tree, removed = expected(case, after, **model)
        self.assertEqual(after.tree, tree)
        self.assertIn(f'; {removed} nodes removed', after.log)
        return after

    def bad(self, label, panic, change, name='live-13.5', **fields):
        """Without the check the loader hands the tree over, and XNU's code stops on it."""
        case = Case(name)
        case.change = change
        for key, value in fields.items():
            self.assertTrue(hasattr(case, key))
            setattr(case, key, value)
        before = load('before', case)
        self.assertIsInstance(before, Handoff, before)
        last = xnu(before)[-1]
        if panic is None:
            self.assertEqual(last, 'DONE')
        else:
            self.assertRegex(last, '^PANIC .*' + panic)
        self.assertEqual(load('after', case), f'PDSF: J314s transfer refused: {label}\n')


class Handover(Runs):
    def test_public_trees(self):
        for name in TREES:
            for seed in range(2):
                with self.subTest(name=name, seed=seed):
                    case = Case(name, seed)
                    got = self.good(case)
                    lines = xnu(got)
                    self.assertEqual(lines[-1], 'DONE')
                    cpus = [line.split() for line in lines if line.startswith('cpu ')]
                    self.assertEqual([c[5] for c in cpus], list('0011112222'))
                    self.assertEqual([c[3] for c in cpus], ['0', '0x1'] + [
                        hex(cluster << 8 | core) for cluster in (1, 2) for core in range(4)])
                    self.assertEqual([c[1] for c in cpus if c[-1] == 'boot'], ['0'])
                    nodes = [n for _, n in aurora.walk(adt_parse(got.tree)[0])]
                    self.assertIn(f'registry {len(nodes)} nodes {sum(len(n.props) for n in nodes)} properties', lines)
                    self.assertIn('serial uart-1,samsung', lines)
                    self.assertIn('seed 256', lines)
                    size = len(case.packed())
                    REPORT.setdefault(name, {}).update(nodes=len(nodes), tree_bytes=size, finished_bytes=got.size,
                                        capacity=align(size + 1024))

    def test_boot_arguments(self):
        case = Case('live-13.5')
        got = self.good(case)
        want = bytearray(case.args(case.packed()))
        virt = 0xfffffe0010000000 + got.phys % (32 << 20)
        struct.pack_into('<4Q', want, 8, virt, got.phys, case.ram + case.ram_size - got.phys, got.top)
        struct.pack_into('<Q', want, 48, 2)
        struct.pack_into('<QI', want, 0x60, virt + got.adt - got.phys, got.size)
        want[0x6c:0x46c] = CONFIG.encode().ljust(1024, b'\0')
        self.assertEqual(got.page, want)

    def test_segment_lists(self):
        got = adt_parse(self.good(Case('live-13.5')).tree)[0]
        for path, count in fixtures.SEGMENTS.items():
            nub = got.find('/arm-io/' + path)
            names = nub.get('segment-names').rstrip(b'\0').split(b';')
            self.assertEqual((len(names), len(nub.get('segment-ranges'))), (count - 1, (count - 1) * 32))
            self.assertNotIn(b'__OS_LOG', names)

    def test_capacity(self):
        """Growth is largest when iBoot left out everything the loader adds."""
        def bare(tree):
            drop(tree.find('/chosen'), 'random-seed')
            drop(tree.find('/defaults'), 'serial-device')
            for nub in fixtures.SEGMENTS: # nothing to strip, so nothing is given back
                drop(tree.find('/arm-io/' + nub), 'segment-names')
        case = Case('live-13.5')
        case.change = bare
        size = len(case.packed())
        # The least room: the tree ends exactly 1024 bytes before a page does.
        for short in (0, 4, 4096):
            pad = (-(size + 36) - 1024 - short) % 0x4000

            def padded(tree):
                bare(tree)
                tree.find('/product').set('pad', bytes(pad))
            case.change = padded
            length = len(case.packed())
            self.assertEqual((length + 1024 + short) % 0x4000, 0)
            got = self.good(case)
            self.assertEqual(got.size - length, 528)
            self.assertGreaterEqual(align(length + 1024) - got.size, 496)
            self.assertEqual(xnu(got)[-1], 'DONE')
        REPORT['largest_growth'] = got.size - length

    def test_one_cpu(self):
        case = Case('live-13.5')
        case.config = pack.config_text('rd=md0 cpus=1', display=2)
        got = self.good(case, smp=False)
        self.assertEqual([c.name for c in adt_parse(got.tree)[0].find('/cpus').children], ['cpu0'])
        self.assertEqual(xnu(got)[-1], 'DONE')

    def test_usb_ports(self):
        for name in ('live-13.5', 'restore-27.3'):
            for port in (0, 1):
                with self.subTest(name=name, port=port):
                    case = Case(name)
                    case.config = pack.config_text(CONFIG, display=2, usb_nodes=f'remove{port}')
                    source = adt_parse(case.packed())[0]
                    for path in USB:  # all of them exist on this board
                        self.assertIsNotNone(source.find('/arm-io/' + path % port), path)
                    got = self.good(case, remove=port)
                    self.assertEqual(xnu(got)[-1], 'DONE')
                    # Nothing that stays is interrupted or translated by a removed node.
                    left = adt_parse(got.tree)[0]
                    had, has = ({n.get('AAPL,phandle') for _, n in aurora.walk(t)} for t in (source, left))
                    self.assertGreater(len(had - has), 10)
                    for path, n in aurora.walk(left):
                        for key in 'interrupt-parent', 'iommu-parent':
                            value = n.get(key) or b''
                            for i in range(0, len(value), 4):
                                self.assertNotIn(value[i:i + 4], had - has, (path, key))
        # The configuration knows the M1's two ports. J314s has a third.
        case.config = pack.config_text(CONFIG, display=2, usb_nodes='remove2')
        self.assertIn('usb-nodes is keep, remove0 or remove1', load('after', case))


class Refusals(Runs):
    def test_unfilled_templates(self):
        """One template is left in the tree at a time.

        Aura's lookups take the flag as length too, so one ahead of a node the loader needs already
        stops it, with a message about that node. One further on is handed over.
        """
        for name in TREES:
            if not name.startswith('restore'):
                continue
            flagged = [(path, p) for path, n in aurora.walk(fixtures.source(name)) for p in n.props if p[1] >> 31]
            self.assertGreaterEqual(len(flagged), 50)
            handed = 0
            for path, prop in flagged[::7] + flagged[-1:]:
                with self.subTest(name=name, path=path, prop=prop[0]):
                    def change(tree):
                        old = next(p for p in tree.find(path).props if p[0] == prop[0])
                        old[1:] = prop[1:]
                    case = Case(name)
                    case.change = change
                    before, after = load('before', case), load('after', case)
                    if isinstance(before, Handoff):
                        handed += 1
                        self.assertRegex(xnu(before)[-1], '^PANIC .*Device tree (pointer|property)')
                        self.assertEqual(after, 'PDSF: J314s transfer refused: ADT_TEMPLATE\n')
                    else:
                        self.assertRegex(before, '^PDSF: device tree lacks ')
                        self.assertEqual(after, before)
            self.assertGreater(handed, 0)
            REPORT[name] = dict(templates=len(flagged), tried=len(flagged[::7]) + 1, handed_over_before=handed)

    def test_stale_map_entries(self):
        stale = words(1 << 40, 0x4000)
        for name in ('BootCLUT', 'Pict-FailedBoot', 'Driver-synthetic'):
            with self.subTest(name=name):
                self.bad('MAP_STALE', 'illegal PA', setter(MAP, name, stale))

        def aux(tree, data=stale):
            tree.find(MAP).set('AuxKC', data)
            tree.find(MAP).set('AuxKC-mach_header', data)
        self.bad('MAP_STALE', 'illegal PA', aux)
        case = Case('live-13.5')
        case.change = lambda tree: aux(tree, words(0, 0))
        self.assertEqual(xnu(self.good(case))[-1], 'DONE')

    def test_ram_disk(self):
        self.bad('RAMDISK', None, lambda tree: None, disk=fixtures.RAMDISK + b'tail')
        # A firmware RAMDisk entry is replaced when the payload has one.
        case = Case('live-13.5')
        case.change = setter(MAP, 'RAMDisk', words(1 << 40, 0x4000))
        self.assertEqual(xnu(self.good(case))[-1], 'DONE')

    def test_boot_cpu_agrees_with_hold(self):
        def swapped(tree):
            tree.find('/cpus/cpu0').set('state', b'waiting\0')
            tree.find('/cpus/cpu9').set('state', b'running\0')
        self.bad('CPU_STATE', None, swapped)
        self.bad('CPU_STATE', None, cpu(0, 'state', b'run'))

    def test_cpu_nodes(self):
        unset = lambda name: lambda tree: drop(tree.find('/cpus/cpu7'), name)
        for label, panic, change in [
                ('CPU_STATE', 'boot_cpu != NULL', cpu(0, 'state', b'waiting\0')),
                ('CPU_STATE', 'boot_cpu == NULL', cpu(9, 'state', b'running\0')),
                ('CPU_STATE', 'boot_cpu == NULL', cpu(9, 'state', b'')),
                ('CPU_STATE', 'unable to retrieve state', unset('state')),
                ('CPU_REG', "Missing mandatory property 'reg'", unset('reg')),
                ('CPU_REG', None, cpu(9, 'reg', u32(0x202))),
                ('CPU_COUNT', None, lambda tree: tree.find('/cpus').children.pop())]:
            with self.subTest(label=label, panic=panic):
                self.bad(label, panic, change)
        # The public trees blank every state, as they stand no core is running.
        self.bad('CPU_STATE', 'boot_cpu != NULL',
                 lambda tree: [c.set('state', bytes(8)) for c in tree.find('/cpus').children])

    def test_serial(self):
        off = pack.config_text(CONFIG, display=2, serial=0)
        self.bad('SERIAL', 'serial device driver', setter('/defaults', 'serial-device', u32(0)), config=off)
        self.bad('SERIAL', 'serial device driver', setter('/arm-io/uart0', 'compatible', b'other\0'))
        # The live 13.5 tree names no serial device, and XNU then goes on without one.
        case = Case('live-13.5')
        case.config = off
        lines = xnu(self.good(case, serial=False))
        self.assertEqual(lines[-1], 'DONE')
        self.assertNotIn('serial uart-1,samsung', lines)

    def test_soc_type(self):
        self.bad('ARM_IO', 'null device_type', lambda tree: drop(tree.find('/arm-io'), 'device_type'))

    def test_memory_size(self):
        case = Case('live-13.5')
        for actual in (0, case.dram[1]):
            case.actual = actual
            self.good(case)
        self.bad('MEMORY_SIZE', None, lambda tree: None, actual=case.dram[1] + 1)
        self.bad('MEMORY_SIZE', None, lambda tree: None, actual=1 << 30)

    def test_unmodified_control_rejects_t6000(self):
        self.assertEqual(load('control', Case('live-13.5')),
                         'PDSF: this stage boots T8103 only (chip 0x6000)\n')

    def test_platform(self):
        for stage in ('before', 'after'):
            case = Case('live-13.5')
            for chip in (0, 0x6001, 0x8103):
                case.chip = chip
                self.assertEqual(load(stage, case), GATE + 'CHIP\n')
            case.chip = 0x6000
            for change in (setter('/', 'target-type', b'J316s\0'),
                           setter('/arm-io', 'compatible', b'arm-io,t8103\0'),
                           lambda tree: drop(tree, 'target-type')):
                case.change = change
                self.assertEqual(load(stage, case), GATE + 'BOARD\n')


class Overlay(unittest.TestCase):
    def test_gate_stays_first(self):
        import overlay
        before, after = (Path(os.environ[k]).read_text() for k in ('SF_BEFORE', 'SF_AFTER'))
        self.assertEqual(overlay.overlay(before), after)
        for text in (after, before.replace(overlay.GATE, ''), before.replace(overlay.GATE, overlay.GATE * 2),
                     before.replace(overlay.GATE, '').replace(overlay.HOLD, overlay.GATE + overlay.HOLD),
                     before.replace(overlay.FINISH, ''), before.replace(overlay.HOLD, '')):
            with self.assertRaises(ValueError):
                overlay.overlay(text)


class Check(unittest.TestCase):
    """transfer.c alone, under the sanitizers, on a finished handoff."""

    @classmethod
    def setUpClass(cls):
        cls.case = Case('live-13.5')
        cls.got = got = load('after', cls.case)
        size = len(cls.case.packed())
        sizes = [cls.case.maps[k][1] for k in ('SEPFW', 'preoslog', 'TrustCache')]
        sep = got.kernel + align(len(tiny_fileset_image()))
        cls.layout_in = [0, 0, 0, 0, 0, size, align(size + 1024), *sizes, len(cls.case.disk)]
        cls.layout = [got.phys, 0, 0, got.kernel, sep, sep + align(sizes[0]), got.bootargs,
                      got.adt, got.tc, got.ramdisk, got.top]

    def pack(self, tree=None, page=None, layout_in=None, layout=None):
        tree = self.got.tree if tree is None else tree
        page = bytearray(page or self.got.page)
        struct.pack_into('<I', page, 0x68, len(tree))
        return struct.pack('<2I22Q', len(tree), 1, *(layout_in or self.layout_in),
                           *(layout or self.layout)) + page + tree

    def check(self, cases):
        run = subprocess.run([BIN / 'check'], input=b''.join(cases), capture_output=True, timeout=300)
        self.assertEqual((run.returncode, run.stderr), (0, b''))
        labels = run.stdout.decode().split()
        self.assertEqual(len(labels), len(cases))
        return labels

    def test_every_moved_entry(self):
        cases = [self.pack()]
        want = ['OK']
        for field in (4, 5, 6, 7, 8, 9):
            layout = list(self.layout)
            layout[field] += 0x4000
            cases.append(self.pack(layout=layout))
            want.append('RAMDISK' if field == 9 else 'MAP_ENTRY')
        for field in (6, 7, 8, 9, 10):
            layout_in = list(self.layout_in)
            layout_in[field] += 4096
            cases.append(self.pack(layout_in=layout_in))
            want.append('RAMDISK' if field == 10 else 'MAP_ENTRY')
        layout_in = list(self.layout_in)
        layout_in[10] = 0  # a disk root with a RAMDisk entry left by the firmware
        cases.append(self.pack(layout_in=layout_in))
        want.append('MAP_STALE')
        layout_in[6] = self.got.size - 1
        cases.append(self.pack(layout_in=layout_in))
        want.append('ADT_INVALID')
        for seed, label in ((bytes(256), 'RANDOM_SEED'), (SEED[:64], 'RANDOM_SEED')):
            tree = adt_parse(self.got.tree)[0]
            tree.find('/chosen').set('random-seed', seed)
            cases.append(self.pack(adt_build(tree)))
            want.append(label)
        cases.append(self.pack(self.got.tree + bytes(4)))
        want.append('ADT_INVALID')
        self.assertEqual(self.check(cases), want)

    def test_damaged_trees(self):
        """No read leaves the tree, and XNU can walk every damaged tree that is accepted."""
        rng = random.Random(314)
        tree, offsets = self.got.tree, []

        def words_of(offset):
            """Offsets of the count and length words, where damage matters"""
            props, nodes = struct.unpack_from('<2I', tree, offset)
            offsets.extend((offset, offset + 4))
            offset += 8
            for _ in range(props):
                offsets.append(offset + 32)
                offset += 36 + (struct.unpack_from('<I', tree, offset + 32)[0] + 3 & ~3)
            for _ in range(nodes):
                offset = words_of(offset)
            return offset
        self.assertEqual(words_of(0), len(tree))
        trees = [tree[:n] for n in [*range(64), *rng.sample(range(64, len(tree)), 200)]]
        for i in range(1500):
            damaged = bytearray(tree)
            at = rng.choice(offsets) * 8 if i % 2 else rng.randrange(len(tree) * 8)
            bit = at + (rng.randrange(32) if i % 2 else 0)
            damaged[bit // 8] ^= 1 << bit % 8
            trees.append(bytes(damaged))
        labels = self.check([self.pack(t) for t in trees])
        self.assertNotIn('OK', labels[:264])
        accepted = [t for t, label in zip(trees, labels) if label == 'OK']
        self.assertGreater(len(accepted), 100)
        for damaged in accepted:
            last = subprocess.run([BIN / 'xnu-view', hex(self.got.adt - 0x4000), hex(self.got.bootargs)],
                                  input=self.got.page.ljust(0x4000, b'\0') + damaged,
                                  capture_output=True, timeout=60).stdout.decode().splitlines()[-1]
            self.assertNotRegex(last, 'Device tree')
        REPORT['damaged'] = dict(tried=len(trees), accepted=len(accepted))


if __name__ == '__main__':
    result = unittest.main(exit=False, verbosity=2).result
    print(json.dumps(REPORT, indent=1))
    raise SystemExit(not result.wasSuccessful())
