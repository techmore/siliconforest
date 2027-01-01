#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Cross-check J314s ARM64 handoff data for a compressed KC and raw ext4 root."""
import argparse
import hashlib
import json
from pathlib import Path
import struct
import subprocess
import sys

from test_aura_handoff import HEADER, KEYS, kc, macho_model
import pdsf_pack as pack

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 't6000-loader'))
from check import topology_tree
from nvram_fixture import with_options
from timer_fixture import with_timer
from vm_fixture import with_boot_seed, with_dram, with_memory_map, adt_parse, adt_build
from ram_root import describe, prepare


def check(probe, kernel, collection, root, report, display=False):
    raw = kc.bounded_file(collection)
    pair = kc.inspect_pair(kc.bounded_file(kernel), raw)
    kc.require(pair['version'].endswith('/DEVELOPMENT_ARM64_T6000') and pair['members'] == 11 and
               b'com.apple.filesystems.ext4' in raw and b'com.apple.kec.pthread' in raw,
               'Expected T6000 storage collection with ten extensions')
    kc.require(report['verified_pair']['kernel_sha256'] == pair['kernel_sha256'] and
               report['collection_sha256'] == pair['collection_sha256'], 'Wrong trace identity')
    root = prepare(root)
    layout = {k: int(v, 16) for k, v in report['layout'].items()}
    if display:
        kc.require(layout.pop('panel_base', None) == (1 << 40) + (192 << 20) and
                   layout.pop('panel_size', None) == 12096 * 1964, 'Panel layout mismatch')
    tree = topology_tree(defaults=True).ljust(0x5c284, b'\0')
    tree = with_options(with_timer(with_memory_map(with_dram(tree, 1 << 40, 8 << 30), layout)))
    cmd = [probe / 'bin/qemu-aarch64', '-cpu', 'max', probe / 'bin/j314s-inspect', '--j314s-md0', root]
    command = 'rd=md0 cpus=10 sfcpuheld=1'
    cfg = pack.config_text(command, bootargs_revision=3, display=2 if display else 0)
    disk = root.read_bytes()
    digest = hashlib.sha256(disk).hexdigest()
    records = pack.records(cfg, raw, disk, level=1)
    del disk
    kc.require(len(records) < 128 << 20, 'Compressed records exceed lab limit')

    def run(data):
        return subprocess.run(cmd, input=with_boot_seed(tree) + data, capture_output=True, timeout=120)

    # The input and result include a fresh seed. Never persist either tree.
    result = run(records)
    kc.require(result.returncode == 0 and b'T8103 only (chip 0x6000)' in result.stderr,
               f'Unexpected startup result: {result.stderr!r}')
    low, high, entry, count, *values = HEADER.unpack_from(result.stdout)
    *bounds, image = macho_model(raw)
    kc.require([low, high, entry, count] == bounds, 'Mach-O mismatch')
    kc.require(dict(zip(KEYS, values, strict=True)) == layout, 'Reservation mismatch')
    pc = layout['guest_base'] + entry - low
    kc.require(pc == int(report['qemu_tcg']['entry'], 16) and
               layout['bootargs'] == int(report['qemu_tcg']['x0'], 16), 'Entry or x0 mismatch')
    ba = result.stdout[HEADER.size:HEADER.size + 0x480]
    expected = bytearray(0x480)
    struct.pack_into('<HH4x4Q', expected, 0, 3, 2, layout['virt_base'], layout['phys_base'],
                     layout['mem_size'], layout['top'])
    if display:
        struct.pack_into('<6Q', expected, 40, (1 << 40) + (192 << 20), 2, 12096, 3024, 1964, 0x1001e)
    adt = result.stdout[HEADER.size + len(ba):]
    built, length = adt_parse(adt)
    struct.pack_into('<QI', expected, 96, layout['virt_base'] + layout['adt'] - layout['phys_base'], length)
    expected[108:108+len(command)] = command.encode()
    kc.require(ba == expected, 'Boot arguments mismatch')
    kc.require(adt[length:] == image, 'Mapped fileset mismatch')
    reference, _ = adt_parse(describe(tree, layout, root))
    node = built.find('/chosen')
    seed = node.get('random-seed')
    kc.require(seed and len(seed) == 256 and any(seed), 'Missing boot seed')
    node.props = [prop for prop in node.props if prop[0] != 'random-seed']
    kc.require(adt_build(built) == adt_build(reference), 'Memory map or topology mismatch')
    damaged = bytearray(records)
    offset = 0
    for kind in (pack.CONFIG, pack.KERNEL, pack.RAMDISK):
        header = pack.HEADER.unpack_from(records, offset)
        kc.require(header[2] == kind, 'Record order mismatch')
        payload = offset + pack.HEADER.size
        offset = (payload + header[5] + 15) & ~15
    damaged[payload] ^= 1
    bad = run(damaged)
    kc.require(bad.returncode == 77 and not bad.stdout and b'blocked: record CRC' in bad.stderr,
               'Unexpected damaged root result')
    return dict(status='OFFLINE_AURA_MD0_MATCH', packed_bytes=len(records), root_bytes=root.stat().st_size,
                root_sha256=digest, entries=pair['members'], entry=hex(pc), x0=hex(layout['bootargs']),
                ramdisk=hex(layout['ramdisk']), top=hex(layout['top']), adt_bytes=length,
                display=display, damaged_root_rejected=True, install_eligible=False, hardware_boot_observed=False)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('probe', 'kernel', 'collection', 'root', 'trace'):
        parser.add_argument(name, type=Path)
    parser.add_argument('--display', action='store_true')
    args = parser.parse_args()
    try:
        print(json.dumps(check(args.probe, args.kernel, args.collection, args.root,
                               json.loads(args.trace.read_text()), args.display), indent=2))
    except (ValueError, OSError, KeyError, TypeError, struct.error, subprocess.SubprocessError) as exc:
        print(json.dumps(dict(status='BLOCKED', error=str(exc), install_eligible=False)))
        sys.exit(77)
