# SPDX-License-Identifier: MIT
"""Cross-check Aura's die-zero ANS2 reset lookup with Linux. No register access."""
import argparse
import json
from pathlib import Path
import struct
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'j314s-recovery'))
import recovery_check as rc

EXPECTED = 0x28e5803b8


def one(items, label):
    rc.require(len(items) == 1, 'Expected one ' + label)
    return items[0]


def linux_address(root):
    compatibles = (root / 'compatible').read_bytes().split(b'\0')
    rc.require({b'apple,j314s', b'apple,t6000'} <= set(compatibles), 'Wrong Linux board')
    soc = root / 'soc'
    rc.require((soc / 'ranges').read_bytes() == b'', 'Expected identity mapping')
    nvme = one(list(soc.glob('nvme@*')), 'NVMe controller')
    rc.require(b'apple,t6000-nvme-ans2' in (nvme / 'compatible').read_bytes().split(b'\0'), 'Wrong NVMe')
    reset = (nvme / 'resets').read_bytes()
    rc.require(len(reset) == 4 and int.from_bytes(reset, 'big') not in (0, 0xffffffff), 'Bad reset')
    domains = (nvme / 'power-domains').read_bytes()
    labels = (nvme / 'power-domain-names').read_bytes().rstrip(b'\0').split(b'\0')
    rc.require(len(domains) == len(labels)*4 and labels.count(b'ans') == 1, 'Bad power domains')
    i = labels.index(b'ans') * 4
    rc.require(domains[i:i+4] == reset, 'Reset and power domain differ')
    domain = one([p.parent for p in soc.glob('power-management@*/power-controller@*/phandle')
                  if p.read_bytes() == reset], 'reset provider')
    rc.require((domain / 'label').read_bytes() == b'ans2\0', 'Unexpected domain')
    base, size = struct.unpack('>QQ', (domain.parent / 'reg').read_bytes())
    offset, width = struct.unpack('>II', (domain / 'reg').read_bytes())
    rc.require(width == 4 and offset + width <= size, 'Bad reset range')
    return base + offset


def apple_address(arm):
    # Pinned Aura src/pmgr.c, packed pmgr_device and pmgr_device_get_addr.
    pmgr = rc.child(arm, 'pmgr')
    devices = rc.prop(pmgr, 'devices') or b''
    rc.require(devices and len(devices) % 48 == 0, 'Bad PMGR devices')
    dev = one([row for row, in struct.iter_unpack('48s', devices)
               if row[32:].split(b'\0')[0] == b'ANS2'], 'ANS2 device')
    rc.require(not dev[0] & 0x10, 'Virtual ANS2')
    table = rc.prop(pmgr, 'ps-regs')
    if table:
        idx, offset = dev[11], dev[10] << 3
    else:
        table = rc.prop(pmgr, 'ps-groups')
        idx, offset = dev[19], int.from_bytes(dev[16:19], 'little')
    rc.require(table and len(table) % 12 == 0 and idx < len(table)//12, 'Bad PS entry')
    bank, start, _ = struct.unpack_from('<III', table, 12*idx)
    regs = rc.registers(pmgr)
    rc.require(bank < len(regs), 'Bad PMGR bank')
    base = rc.physical(arm, regs[bank])
    rc.require(base is not None and start + offset + 4 <= regs[bank][1], 'Bad PMGR range')
    return base + start + offset


def assess(root, data):
    linux = linux_address(root)
    rc.require(linux == EXPECTED, 'Unexpected Linux ANS2 address')
    report = dict(linux=hex(linux), status='INCOMPLETE', execution_permitted=False)
    if data is not None:
        checks = rc.check_tree(data)
        report['tree'] = {r['id']: r['status'] for r in checks}
        rc.require(all(report['tree'][k] == 'MATCH' for k in ('tree.chip-id', 'tree.board-id')),
                   'Wrong firmware identity')
        arm = rc.child(rc.load_tree(data), 'arm-io')
        apple = apple_address(arm)
        report.update(apple=hex(apple), status='MATCH' if apple == linux else 'MISMATCH')
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--stdin', action='store_true', help='read packed Apple tree from stdin')
    args = parser.parse_args()
    try:
        report = assess(Path('/proc/device-tree'), sys.stdin.buffer.read(rc.TREE_MAX+1) if args.stdin else None)
    except (OSError, ValueError, struct.error, KeyError) as exc:
        # Do not print untrusted firmware data.
        print(json.dumps(dict(status='REJECTED', error=type(exc).__name__, execution_permitted=False)))
        sys.exit(1)
    print(json.dumps(report, indent=2))
    sys.exit(0 if report['status'] == 'MATCH' else 77)
