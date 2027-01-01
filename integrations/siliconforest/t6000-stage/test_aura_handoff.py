#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Cross-check Aura's ARM64 loader object against an offline graphics KC and QEMU trace."""
import argparse
import json
from pathlib import Path
import struct
import subprocess
import sys

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent / 't6000-collection'), str(HERE.parent / 'm1-native-boot/b1')]
import check_collection as kc
from test_b1 import macho_model

KEYS = 'phys_base virt_base mem_size guest_base sepfw preoslog bootargs adt tc ramdisk top'.split()
HEADER = struct.Struct('<15Q')


def check(probe, kernel, collection, report):
    raw = kc.bounded_file(collection)
    pair = kc.inspect_pair(kc.bounded_file(kernel), raw)
    kc.require(pair['version'].endswith('/DEVELOPMENT_ARM64_T6000'), 'Wrong kernel target')
    _, _, commands = kc.commands(raw)
    names = set()
    for cmd, pos, size in commands:
        if cmd == kc.FILESET_ENTRY:
            index, = struct.unpack_from('<I', raw, pos + 24)
            names.add(raw[pos + index:pos + size].partition(b'\0')[0])
    kc.require(b'com.apple.iokit.IOGraphicsFamily' in names, 'Missing IOGraphicsFamily')
    kc.require(report['control'] == 'DEVELOPMENT_ARM64_T6000' and
               report['collection_sha256'] == pair['collection_sha256'] and
               report['verified_pair']['kernel_sha256'] == pair['kernel_sha256'],
               'Trace does not describe this kernel and collection')

    output = subprocess.run([probe / 'bin/qemu-aarch64', '-cpu', 'max', probe / 'bin/test'],
                            input=raw, stdout=subprocess.PIPE, check=True, timeout=30).stdout
    low, high, entry, count, *values = HEADER.unpack_from(output)
    *expected, image = macho_model(raw)
    kc.require([low, high, entry, count] == expected and output[HEADER.size:] == image,
               'Aura mapping differs from the independent fileset model')
    kc.require(entry == pair['entry'] == int(report['linked_entry'], 16) and count == report['segments'],
               'Wrong linked entry or segment count')
    layout = dict(zip(KEYS, values, strict=True))
    kc.require(layout == {k: int(v, 16) for k, v in report['layout'].items()},
               'Aura layout differs from QEMU fixture')
    pc = layout['guest_base'] + entry - low
    trace = report['qemu_tcg']
    kc.require(pc == int(trace['entry'], 16) and layout['bootargs'] == int(trace['x0'], 16),
               'QEMU entry or boot argument pointer mismatch')
    return dict(status='OFFLINE_AURA_LAYOUT_MATCH', collection_sha256=pair['collection_sha256'],
                image_bytes=len(image), segments=count, entry=hex(pc), x0=hex(layout['bootargs']),
                blockers=['T8103-only boot gate', 'J293 CPU limit rejects cpus=10'],
                install_eligible=False, hardware_boot_observed=False)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('probe', 'kernel', 'collection', 'trace'):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    try:
        print(json.dumps(check(args.probe, args.kernel, args.collection,
                               json.loads(args.trace.read_text())), indent=2))
    except (ValueError, OSError, KeyError, TypeError, struct.error, subprocess.SubprocessError) as exc:
        print(json.dumps(dict(status='BLOCKED', error=str(exc), install_eligible=False)))
        sys.exit(77)
