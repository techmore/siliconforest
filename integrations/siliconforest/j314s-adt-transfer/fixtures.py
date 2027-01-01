# SPDX-License-Identifier: MIT
"""J314s-shaped handoffs built from Aurora's public trees.

Aurora has no live J314s tree. Two kinds stand in for it:
  restore  the J314s tree of a macOS restore image, before iBoot fills it in;
  live     the running J316s (16-inch, same T6000) tree, renamed to J314s.
fill() then supplies what iBoot does and Aurora redacts. Every address, size and CPU state it
writes is synthetic. Segment lists have the lengths the live tree shows for those nodes.
"""
import hashlib
import os
from pathlib import Path
import struct
import sys

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / 'j314s-handoff'), str(HERE.parent / 't6000-stage'),
                str(HERE.parent / 'm1-native-boot/b1')]
import aurora
import pdsf_pack as pack
from test_b1 import adt_build, tiny_fileset
from test_handoff import Boot
from test_stage import node, u32, words

TREES = {
    'restore-13.5': ('extracted/13.5/t6000-j314s.txt',
                     '939241e38d387fa12ba6265fdcd7a6ad6e2a3b5c6533413999f84cd10d5bcd92'),
    'restore-26.6.2': ('extracted/26.6.2/t6000-j314s.txt',
                       'bca35fa976d6cea24ae4f2604e4aa916e50ab6340470863c87e63e86983b0e59'),
    'restore-27.2': ('extracted/27.2/t6000-j314s.txt',
                     'ce153312a1d01a5b0aa24aa0bf6c08e3004bc1b78a33cac7b54af93c6689701f'),
    'restore-27.3': ('extracted/27.3/t6000-j314s.txt',
                     'f9e9e7014abc5000ece82eb486fee86432649fe4db298650d8ca704c83509ce1'),
    'live-13.5': ('live/13.5/t6000-j316s.txt', '4dbf32c78d1e2d755e797e77175f8d860e31b4915771acf15eb608ca5e6aea96'),
}
CONFIG = 'rd=md0 cpus=10 sfcpuheld=1'
RAMDISK = b'root' * 1024 * 16
# Entries in segment-ranges by nub, from the lengths in the live tree (32 bytes each).
SEGMENTS = {'dcp/iop-dcp-nub': 6, 'aop/iop-aop-nub': 4, 'dcpext0/iop-dcpext0-nub': 3,
            'dcpext1/iop-dcpext1-nub': 3, 'sio/iop-sio-nub': 2, 'ans/iop-ans-nub': 2}


def source(name):
    path, digest = TREES[name]
    data = (Path(os.environ['SF_ADT_COLLECTION']) / path).read_bytes()
    if hashlib.sha256(data).hexdigest() != digest:
        raise ValueError(f'unknown tree: {path}')
    return aurora.parse(data.decode())


def drop(target, name):
    target.props = [p for p in target.props if p[0] != name]


def graft(target, other):
    """Replace or append every property and child of `other` but the name."""
    for name, _, data in other.props[1:]:
        target.set(name, data)
    for new in other.children:
        old = target.find(new.name)
        if old:
            graft(old, new)
        else:
            target.children.append(new)


class Case(Boot):
    """Boot's synthetic memory map, with the tree of one Aurora dump. Change fields, then data()."""

    def __init__(self, name, seed=0):
        super().__init__(seed)
        self.name = name
        self.ram_size = min(self.ram_size, 8 << 30)
        self.config = pack.config_text(CONFIG, display=2)
        self.disk = RAMDISK
        self.chip, self.flip = 0x8103, 0x6000
        self.change = lambda tree: None
        self.actual = self.dram[1]

    def tree(self):
        tree = source(self.name)
        for _, n in aurora.walk(tree):
            for p in n.props: # iBoot fills in or removes the syscfg references
                if p[1] >> 31:
                    p[1], p[2] = 32, bytes(32)
        tree.set('target-type', b'J314s\0')
        chosen = node('chosen', **{'dram-base': words(self.dram[0]), 'dram-size': words(self.dram[1])})
        chosen.children = [node('memory-map', **{k: words(*v) for k, v in self.maps.items()}),
                           node('carveout-memory-map', **{k: words(*v) for k, v in self.carveouts.items()})]
        graft(tree.find('/chosen'), chosen)
        tree.find('/vram').set('reg', words(*self.vram))
        tree.find('/arm-io').set('device_type', b'soc\0\0\0')
        # Entries whose names Aurora hides, pointing at low firmware memory as on a live machine
        hidden = [p for p in tree.find('/chosen/memory-map').props
                  if p[0].startswith('redacted-') and len(p[2]) == 16]
        for i, p in enumerate(hidden):
            p[2] = words(self.ram + i * 0x4000, 0x1000)
        for i, cpu in enumerate(tree.find('/cpus').children):
            cpu.set('state', b'waiting\0' if i else b'running\0')
            cpu.set('cluster-type', b'P\0' if i > 1 else b'E\0')
        at = self.logs[0][0]
        for path, count in SEGMENTS.items():
            nub = tree.find('/arm-io/' + path)
            nub.props = [p for p in nub.props
                         if not (p[0].startswith('redacted-') and len(p[2]) == count * 32)]
            names = [b'__TEXT', b'__DATA', b'__OS_LOG', b'__PDATA', b'__HEAP', b'__SHARED'][:max(count, 3)]
            if count == 2:
                names = [b'__TEXT', b'__OS_LOG']
            nub.set('segment-names', b';'.join((names + [b'__EXTRA'])[:count]) + b'\0')
            nub.set('segment-ranges', b''.join(
                struct.pack('<QQQII', at + i * 0x8000, 0, at + i * 0x8000, 0x4000, 10) for i in range(count)))
            at += count * 0x8000
        self.change(tree)
        return tree

    def packed(self):
        return adt_build(self.tree())

    def args(self, adt):
        page = bytearray(super().input(adt)[64:64 + 0x480])
        struct.pack_into('<Q', page, 0x478, self.actual)
        return bytes(page)

    def data(self):
        adt = self.packed()
        records = (pack.record(pack.CONFIG, self.config) + pack.record(pack.KERNEL, tiny_fileset()) +
                   (pack.record(pack.RAMDISK, self.disk) if self.disk else b'') + pack.record(pack.END))
        return (struct.pack('<5Q', self.chip, self.flip, self.adt_at, len(adt), len(records)) +
                self.args(adt) + adt + records)
