#!/usr/bin/env python3
"""Offline T6000 kernel and fileset comparison. Never authorizes a boot."""
import argparse
from dataclasses import dataclass
import json
from pathlib import Path
import re
import struct
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'm1-bringup'))
from normal_image import KC_LINK, MAX_IMAGE, bounded_file, commands, require, sha

KERNEL_LINK = 0xfffffe0007004000
PAGE = 0x4000
SEGMENT, UNIXTHREAD, UUID = 0x19, 5, 0x1b
FIXUPS, FILESET_ENTRY = 0x80000034, 0x80000035
PARK = b'DARWIN_LAB_M1_EARLY_CONSOLE checkpoint=entry-before-vm'


@dataclass(frozen=True)
class Segment:
    name: str
    vm: int
    size: int
    offset: int
    length: int
    prot: int

    def maps(self, address, length, offset):
        return (self.vm <= address and address + length <= self.vm + self.length
                and self.offset + address - self.vm == offset)


def segments(data, cmds):
    out = []
    for cmd, pos, size in cmds:
        if cmd != SEGMENT:
            continue
        require(size >= 72, 'Truncated segment')
        name = data[pos + 8:pos + 24].rstrip(b'\0').decode('ascii')
        vm, span, offset, length, maximum, prot, count, _ = struct.unpack_from('<4Q4I', data, pos + 24)
        require(name and name != 'PYLD' and size == 72 + count * 80 and
                length <= span and offset + length <= len(data) and
                vm + span < 1 << 64 and not prot & ~maximum, 'Invalid segment ' + name)
        out.append(Segment(name, vm, span, offset, length, prot))
    return out


def one(items, label):
    require(len(items) == 1, 'Expected exactly one ' + label)
    return items[0]


def entry(data, cmds):
    _, pos, size = one([c for c in cmds if c[0] == UNIXTHREAD], 'ARM64 thread')
    require(size == 288 and struct.unpack_from('<2I', data, pos + 8) == (6, 68),
            'Invalid ARM_THREAD_STATE64')
    return struct.unpack_from('<Q', data, pos + 272)[0]


def kernel(data, base=0):
    kind, flags, cmds = commands(data, base)
    require(kind == 2 and bool(flags & 0x80000000) == bool(base), 'Expected ARM64 kernel executable')
    segs = segments(data, cmds)
    require(cmds[0][0] == SEGMENT and segs[0].name == '__TEXT' and
            segs[0].vm == KERNEL_LINK and segs[0].offset == base, 'Unexpected XNU slide anchor')
    by_name = {s.name: s for s in segs}
    require(len(by_name) == len(segs) and {'__DATA_CONST', '__TEXT_EXEC', '__DATA'} <= by_name.keys(),
            'Ambiguous or missing kernel segments')
    text = segs[0]
    start = cmds[-1][1] + cmds[-1][2]
    require(start <= base + text.length, 'Kernel commands outside __TEXT')
    # Look inside this member's file-backed text only. A target label in a kext,
    # a filename, or unused bytes at EOF is not a kernel build identity.
    banners = set(re.findall(rb'Darwin Kernel Version [^\0\n]{1,512}\x00',
                             data[start:base + text.length]))
    banner = one(list(banners), 'distinct XNU version string')[:-1]
    require(re.search(rb'/((DEBUG|DEVELOPMENT)_ARM64_T6000)$', banner),
            'Wrong kernel identity: ' + banner.rsplit(b'/', 1)[-1].decode('ascii', 'replace'))
    require(text.vm + text.size <= by_name['__DATA_CONST'].vm, 'Kernel __TEXT overlaps __DATA_CONST')
    _, pos, size = one([c for c in cmds if c[0] == UUID], 'kernel UUID')
    uuid = data[pos + 8:pos + size]
    require(size == 24 and any(uuid), 'Invalid kernel UUID')
    pc = entry(data, cmds)
    code = by_name['__TEXT_EXEC']
    require(pc % 4 == 0 and code.prot & 4 and code.vm <= pc <= code.vm + code.length - 4,
            'Entry outside file-backed __TEXT_EXEC')
    require(struct.unpack_from('<I', data, code.offset + pc - code.vm)[0] not in (0, 0x14000000),
            'Empty or self-loop entry')
    return dict(version=banner.decode('ascii'), uuid=uuid.hex(), entry=pc,
                code_sha256=sha(data[code.offset:code.offset + code.length]),
                layout={name: (s.vm, s.size, s.length, s.prot) for name, s in by_name.items()
                        if name in ('__TEXT', '__TEXT_EXEC', '__DATA')})


def collection(data):
    kind, _, cmds = commands(data)
    require(kind == 12, 'Expected MH_FILESET collection')
    members = {}
    for cmd, pos, size in cmds:
        if cmd != FILESET_ENTRY:
            continue
        require(size >= 40, 'Short fileset entry')
        vm, base, index, reserved = struct.unpack_from('<QQII', data, pos + 8)
        require(not reserved and 32 <= index < size, 'Invalid fileset entry')
        name, nul, _ = data[pos + index:pos + size].partition(b'\0')
        require(name and nul and name not in members, 'Invalid or duplicate member')
        member_kind, flags, member_cmds = commands(data, base)
        require(flags & 0x80000000 and member_kind in (2, 8, 11), 'Invalid embedded member')
        members[name] = (vm, base, member_cmds[-1][1] + member_cmds[-1][2] - base)
    require(b'com.apple.kernel' in members, 'Missing kernel member')
    vm, base, _ = members[b'com.apple.kernel']
    require(vm == KERNEL_LINK and base and base % PAGE == 0, 'Unexpected kernel member placement')
    info = kernel(data, base)
    segs = segments(data, cmds)
    require(segs and min(s.vm for s in segs) == KC_LINK and
            max(s.vm + s.size for s in segs) - KC_LINK <= MAX_IMAGE, 'Invalid collection link/span')
    require(any(s.maps(KC_LINK, cmds[-1][1] + cmds[-1][2], 0) for s in segs),
            'Unmapped collection header')
    for vm, base, length in members.values():
        require(any(s.maps(vm, length, base) for s in segs), 'Unmapped fileset member header')
    for i, later in enumerate(segs):
        for prior in segs[:i]:
            lo = max(prior.vm, later.vm)
            hi = min(prior.vm + prior.length, later.vm + later.length)
            require(lo >= hi or prior.offset - prior.vm == later.offset - later.vm,
                    'Conflicting collection mappings')
            require(max(prior.vm, later.vm + later.length) >=
                    min(prior.vm + prior.length, later.vm + later.size), 'Destructive zero-fill')
    _, pos, size = one([c for c in cmds if c[0] == FIXUPS], 'chained fixups command')
    require(size == 16, 'Invalid chained fixups command')
    off, length = struct.unpack_from('<II', data, pos + 8)
    require(length >= 28 and off + length <= len(data), 'Truncated fixups')
    pc = entry(data, cmds)
    require(pc == info['entry'], 'Kernel and collection entry mismatch')
    target = one([s for s in segs if s.prot & 4 and s.vm <= pc <= s.vm + s.length - 4],
                 'file-backed entry mapping')
    _, _, kernel_cmds = commands(data, members[b'com.apple.kernel'][1])
    code = next(s for s in segments(data, kernel_cmds) if s.name == '__TEXT_EXEC')
    require(target.maps(code.vm, code.length, code.offset), 'Wrong executable mapping')
    return info, len(members)


def inspect_pair(raw, kc):
    for data in (raw, kc):
        require(32 <= len(data) <= MAX_IMAGE and PARK not in data, 'Invalid size or diagnostic park')
    bare = kernel(raw)
    embedded, count = collection(kc)
    require(bare == embedded, 'Standalone and embedded kernels differ')
    return dict(**bare, members=count, kernel_sha256=sha(raw), collection_sha256=sha(kc),
                status='OFFLINE_LAYOUT_MATCH', hardware_boot_observed=False, install_eligible=False)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('kernel', type=Path)
    parser.add_argument('collection', type=Path)
    args = parser.parse_args()
    try:
        print(json.dumps(inspect_pair(bounded_file(args.kernel), bounded_file(args.collection)), indent=2))
    except (ValueError, OSError, struct.error) as exc:
        print(json.dumps(dict(status='BLOCKED', error=str(exc), install_eligible=False)))
        sys.exit(77)
