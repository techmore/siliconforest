"""Compare a J314s loader report with Linux DT properties, read-only."""
import argparse
import json
from pathlib import Path
import re
import struct
import sys

LIMIT = 1 << 64
PAGE = 1 << 14
BOUNDARIES = ('phys_base', 'guest_base', 'sepfw', 'preoslog', 'bootargs',
              'adt', 'tc', 'ramdisk', 'top')


def enabled(node):
    try:
        status = (node / 'status').read_bytes()
    except FileNotFoundError:
        return True
    if status == b'disabled\0':
        return False
    if status not in (b'ok\0', b'okay\0'):
        raise ValueError(f'unknown status on {node.name}')
    return True


def registers(node):
    raw = (node / 'reg').read_bytes()
    if not raw or len(raw) % 16:
        raise ValueError(f'incomplete reg on {node.name}')
    for start, size in struct.iter_unpack('>QQ', raw):
        if not size or start + size > LIMIT:
            raise ValueError(f'invalid reg range on {node.name}')
        yield start, start + size


def read_tree(root):
    compat = (root / 'compatible').read_bytes()
    if not compat.endswith(b'\0') or not {b'apple,j314s', b'apple,t6000'} <= set(compat.split(b'\0')):
        raise ValueError('expected apple,j314s and apple,t6000')
    reserved = root / 'reserved-memory'
    for parent in (root, reserved):
        for prop in ('#address-cells', '#size-cells'):
            if (parent / prop).read_bytes() != struct.pack('>I', 2):
                raise ValueError(f'expected two cells for {parent.name}/{prop}')
    if not enabled(reserved) or (reserved / 'ranges').read_bytes():
        raise ValueError('expected enabled, identity-mapped reserved-memory')
    banks = []
    for node in root.iterdir():
        if node.name == 'memory' or node.name.startswith('memory@'):
            if enabled(node):
                if (node / 'device_type').read_bytes() != b'memory\0':
                    raise ValueError(f'invalid memory node {node.name}')
                banks.extend(registers(node))
    exclusions = []
    for node in sorted(reserved.iterdir()):
        if node.is_dir() and enabled(node):
            # A dynamic size-only reservation has no known physical placement.
            exclusions.extend((a, b, node.name) for a, b in registers(node))
    if not banks or not exclusions:
        raise ValueError('missing active memory or reservations')
    return sorted(banks), exclusions


def spans(report):
    if not isinstance(report, dict) or report.get('control') != 'DEVELOPMENT_ARM64_T6000':
        raise ValueError('expected T6000 loader report')
    layout = report.get('layout')
    if not isinstance(layout, dict):
        raise ValueError('missing layout')

    def number(key):
        value = layout.get(key)
        if not isinstance(value, str) or not re.fullmatch(r'0x[0-9a-fA-F]{1,16}', value):
            raise ValueError(f'invalid layout.{key}')
        return int(value, 16)

    points = [number(key) for key in BOUNDARIES]
    end = points[0] + number('mem_size')
    if end > LIMIT or end < points[-1] or any(x % PAGE for x in [*points, end]):
        raise ValueError('invalid memory extent or page alignment')
    if any(a >= b for a, b in zip(points, points[1:])):
        raise ValueError('unordered layout')
    if number('adt') - number('bootargs') != PAGE:
        raise ValueError('expected one BootArgs page')
    names = ('prefix', 'collection', *BOUNDARIES[2:-1])
    spans = [*zip(names, points, points[1:]), ('guest_memory', points[0], end)]
    if 'panel_base' in layout or 'panel_size' in layout:
        base, size = number('panel_base'), number('panel_size')
        if size != 12096 * 1964 or base % PAGE or base + size > points[0]:
            raise ValueError('invalid J314s panel range or overlap with guest memory')
        spans.append(('panel', base, base + size))
    else:
        qemu = report.get('qemu_tcg', {})
        platform = qemu.get('platform', []) if isinstance(qemu, dict) else None
        if not isinstance(platform, list) or not all(isinstance(item, dict) for item in platform):
            raise ValueError('invalid platform captures')
        if any('panel' in item for item in platform):
            raise ValueError('legacy capture lacks panel bounds, regenerate the loader report')
    return spans


def check(root, report):
    banks, exclusions = read_tree(root)
    rows = []
    for name, start, end in spans(report):
        gaps, hits = [], []
        cursor = start
        for lo, hi in banks:
            if lo >= end:
                break
            if cursor < lo:
                gaps.append([hex(cursor), hex(lo)])
            cursor = max(cursor, hi)
        if cursor < end:
            gaps.append([hex(cursor), hex(end)])
        for lo, hi, node in exclusions:
            if lo < end and start < hi:
                hits.append(dict(node=node, start=hex(max(start, lo)), end=hex(min(end, hi))))
        rows.append(dict(name=name, start=hex(start), end=hex(end),
                         outside_ram=gaps, reserved=hits))
    conflict = any(row['outside_ram'] or row['reserved'] for row in rows)
    return dict(status='CONFLICT' if conflict else 'NO_DT_CONFLICT',
                memory_ranges=len(banks), reservation_ranges=len(exclusions),
                ranges=rows, hardware_boot_observed=False, install_eligible=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('report', type=Path)
    parser.add_argument('--dt', type=Path, default=Path('/sys/firmware/devicetree/base'))
    args = parser.parse_args()
    try:
        result = check(args.dt, json.loads(args.report.read_text()))
    except (OSError, ValueError) as exc:
        print(json.dumps(dict(status='BLOCKED', error=str(exc), install_eligible=False)))
        return 77
    print(json.dumps(result, indent=2))
    return int(result['status'] == 'CONFLICT')


if __name__ == '__main__':
    sys.exit(main())
