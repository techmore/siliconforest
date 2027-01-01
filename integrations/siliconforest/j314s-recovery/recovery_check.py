#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""What a J314s still needs before its first RAM-only diagnostic. Offline, files only.

  gates            run the existing J293 controller's checks on J314s facts
  tree FILE        check a packed Apple device tree for the nodes reset and proxy depend on
  evidence FILE    check recorded J314s reset cycles
  assess [--tree FILE] [--evidence FILE]   all of them
  prerequisite     pack Aurora J314s trees and run Aura's watchdog code on them

Exit 0: consistent, for review only. 77: blocked, something is missing or refused. 1: the input is
malformed or for another machine. No result permits a boot, and nothing is contacted or written.
"""
import argparse
import json
from pathlib import Path
import re
import struct
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path[:0] = [str(HERE), str(ROOT), str(HERE.parent / 'm1-native-boot/b1')]
import gates
from test_b1 import adt_parse
from tools import m1_recovery as recovery
from tools.lab import ValidationError, read_json, regular_file

BLOCKED = 77
TREE_MAX = 4 << 20
CHIP, BOARD = 0x6000, 8
SHA256 = re.compile(r'[0-9a-f]{64}')
PIN, J293_TAG, J293_WINDOW = gates.bootstrap.PIN, gates.bootstrap.WINDOW_TAG, gates.bootstrap.WINDOW_SHA
WINDOW_PORTS = 2        # M1_BOOT_WINDOW_PORTS; the host tools accept USB0 and USB1 only
# The J293 order: three resets from halted Linux, one from the waiting proxy, one from the exact
# RAM-loaded m1n1. Only then was a kernel entered (docs/M1_UNATTENDED_BOOT_PLAN.md).
STAGES = {'halted-linux': 3, 'window-proxy': 1, 'ram-proxy': 1}


def require(ok, message):
    if not ok:
        raise ValidationError(message)


def outside_repository(path):
    path = Path(path).resolve()
    require(not path.is_relative_to(ROOT), 'Device trees and records stay outside the repository')
    return regular_file(path)


# ---- Apple device tree ----
def child(node, name):
    found = [c for c in node.children if names(c, 'name') == [name]] if node else []
    require(len(found) < 2, f'duplicate node {name}')
    return found[0] if found else None


def prop(node, name):
    found = [p[2] for p in node.props if p[0] == name] if node else []
    require(len(found) < 2, f'duplicate property {name}')
    return found[0] if found else None


def names(node, key='compatible'):
    data = prop(node, key)
    return data.decode('ascii', 'replace').rstrip('\0').split('\0') if data else []


def word(node, key):
    data = prop(node, key)
    return struct.unpack('<I', data)[0] if data and len(data) == 4 else None


def registers(node):
    data = prop(node, 'reg') or b''
    return list(struct.iter_unpack('<QQ', data)) if len(data) % 16 == 0 else []


def physical(arm, reg):
    ranges = prop(arm, 'ranges') or b''
    require(ranges and len(ranges) % 24 == 0, '/arm-io has no usable ranges')
    hits = [parent + reg[0] - bus for bus, parent, size in struct.iter_unpack('<QQQ', ranges)
            if bus <= reg[0] and reg[0] + reg[1] <= bus + size]
    return hits[0] if len(hits) == 1 else None


def load_tree(data):
    require(0 < len(data) <= TREE_MAX, 'The Apple device tree is empty or larger than 4 MiB')
    try:
        tree, end = adt_parse(data)
    except (struct.error, UnicodeDecodeError, AttributeError, RecursionError) as error:
        raise ValidationError('Not a packed Apple device tree') from error
    require(end <= len(data) and not any(data[end:]), 'The Apple device tree is truncated or has trailing data')
    return tree


def usb_port(arm, index):
    """The nodes the pinned m1n1's usb.c and tps6598x.c open for USB<index>."""
    drd, phy = child(arm, f'usb-drd{index}'), child(arm, f'atc-phy{index}')
    mapper = child(child(arm, f'dart-usb{index}'), f'mapper-usb{index}')
    hpm = []
    for bus in arm.children:
        manager = bus.children[0] if bus.children else None
        if 'i2c,s5l8940x' in names(bus) and 'usbc,manager' in names(manager):
            hpm += [c for c in manager.children if names(c, 'name') == [f'hpm{index}'] and 'usbc,cd3217' in names(c)]
    # usb.c maps reg 0 and 3 of the controller and reg 0 of the PHY.
    spaces = [registers(drd)[i] for i in (0, 3) if len(registers(drd)) > 3] + registers(phy)[:1]
    return (len(spaces) == 3 and all(physical(arm, r) is not None for r in spaces) and
            word(mapper, 'reg') is not None and len(hpm) == 1)


def check_tree(data):
    """Raise for another machine. Otherwise list each fact as MATCH, MISMATCH or UNKNOWN."""
    tree = load_tree(data)
    arm = child(tree, 'arm-io')
    require(names(tree, 'target-type') == ['J314s'], 'The tree is not a J314s')
    require(names(arm) == ['arm-io,t6000'], 'The tree is not a T6000')
    model = names(tree, 'model')
    require(model in ([], ['MacBookPro18,3']), 'The model is not MacBookPro18,3')
    results = []

    def fact(ident, value, good, unknown='not in this tree'):
        status = 'UNKNOWN' if value is None else 'MATCH' if good(value) else 'MISMATCH'
        results.append({'id': ident, 'status': status, 'detail': unknown if value is None else ''})

    fact('tree.model', model or None, lambda v: True)
    chosen = child(tree, 'chosen')
    fact('tree.chip-id', word(chosen, 'chip-id') or None, lambda v: v == CHIP)
    fact('tree.board-id', word(chosen, 'board-id') or None, lambda v: v == BOARD)
    states = [names(c, 'state') for c in (child(tree, 'cpus') or tree).children]
    fact('tree.one-running-cpu', states if any(s and s[0] for s in states) else None,
         lambda v: v.count(['running']) == 1)
    uart = registers(child(arm, 'uart0'))[:1]
    fact('tree.uart0', uart or None, lambda v: physical(arm, v[0]) == gates.UART and v[0][1] >= 0x1000)
    wdt = child(arm, 'wdt')
    regs = registers(wdt)
    fact('tree.watchdog', regs or None, lambda v: len(v) > 2 and physical(arm, v[0]) == 0x2922b0000 and
         v[0][1] >= 0x20 and v[2][1] == 4)
    # m1n1 disables the second watchdog for versions 2 and 3 only. Left running, it could restart
    # the machine and look like the controller's reset. Aurora's public trees blank the version.
    fact('tree.watchdog-version', word(wdt, 'wdt-version') or None, lambda v: v in (2, 3))
    for index in range(WINDOW_PORTS):
        fact(f'tree.usb{index}', usb_port(arm, index), bool)
    third = child(arm, f'usb-drd{WINDOW_PORTS}')
    if third:
        results.append({'id': 'tree.usb2', 'status': 'NOT_POLLED',
                        'detail': 'The window and the host tools ignore this port; use USB0 or USB1'})
    return results


# ---- Recorded reset cycles ----
def fields(value, keys, label):
    require(isinstance(value, dict) and set(value) == set(keys), f'{label} must have exactly: {", ".join(sorted(keys))}')
    return value


def digest(value, label):
    require(isinstance(value, str) and SHA256.fullmatch(value) and len(set(value)) > 1, f'{label} is not a SHA-256')
    return value


def seconds(value, label):
    require(type(value) in (int, float) and 0 <= value < 86400, f'{label} is not a duration')
    return value


def linux_state(text, linux, label):
    """One output of m1_recovery.remote_observe(), held to the J314s instead of the J293."""
    require(isinstance(text, str) and len(text) <= 16384, f'{label} is not an observation')
    board = [n for n in recovery.compat_names(text) if re.fullmatch(r'apple,(j\d+\w*|t[0-9a-f]{4})', n)]
    require(sorted(board) == ['apple,j314s', 'apple,t6000'], f'{label} is not a J314s')
    got = recovery.parse_block(text)
    require(got.get('KERNEL') == linux['kernel'] and got.get('LOADER') == linux['loader_sha256'],
            f'{label} has another kernel or loader')
    require('rw' in got.get('ROOTOPT', '').split(','), f'{label} has no writable root')
    try:
        watchdogs = tuple(recovery.usec(got[k]) for k in ('RuntimeWatchdogUSec', 'RebootWatchdogUSec'))
        held = int(got['WD_FD'])
    except (KeyError, ValueError) as error:
        raise ValidationError(f'{label} has no watchdog state') from error
    return {'boot': digest(got.get('BOOTID'), f'{label} boot id'), 'watchdogs': watchdogs, 'held': held}


def check_cycle(stage, cycle, linux, window, seen, label):
    halted = stage == 'halted-linux'
    fields(cycle, ('before', 'after', 'held_seconds', 'return_seconds', 'native_calls', 'unassisted',
                   'disarmed' if halted else 'proxy'), label)
    before = linux_state(cycle['before'], linux, label + ' before')
    after = linux_state(cycle['after'], linux, label + ' after')
    require(after['boot'] not in seen | {before['boot']}, f'{label} did not return in a new boot')
    require(before['watchdogs'] == after['watchdogs'], f'{label} did not restore the watchdogs')
    require(type(cycle['native_calls']) is int and cycle['native_calls'] == 1, f'{label} needs exactly one reset')
    require(cycle['unassisted'] is True, f'{label} had other recovery steps or physical help')
    require(seconds(cycle['return_seconds'], label) <= recovery.AWAIT, f'{label} returned too late')
    held = seconds(cycle['held_seconds'], label)
    if halted:
        # Otherwise the SoC watchdog, not the controller, may have restarted the machine.
        state = linux_state(cycle['disarmed'], linux, label + ' disarmed')
        require(state == {'boot': before['boot'], 'watchdogs': (0, 0), 'held': 0},
                f'{label} did not disarm the watchdogs in the same boot')
        require(held >= recovery.HOLD, f'{label} was not down for {recovery.HOLD} s before the reset')
    else:
        proxy = fields(cycle['proxy'], ('build_tag', 'image_sha256', 'chip_id', 'target_type', 'iodev'), label + ' proxy')
        require(type(proxy['chip_id']) is int and proxy['chip_id'] == CHIP and proxy['target_type'] == 'J314s',
                f'{label} proxy is not a J314s')
        require(proxy['iodev'] in ('USB0', 'USB1'), f'{label} proxy is not on USB0 or USB1')
        wanted = (window if stage == 'window-proxy' else
                  {'build_tag': PIN, 'image_sha256': gates.bootstrap.TARGET_SHA})
        require({k: proxy[k] for k in wanted} == wanted, f'{label} ran another image')
    seen |= {before['boot'], after['boot']}


def check_evidence(record):
    """Raise for a bad record. Otherwise list each requirement as RECORDED or MISSING."""
    if isinstance(record, dict) and record.get('mode') == 'attended':
        fields(record, ('schema_version', 'target', 'mode', 'destination', 'return_seconds',
                        'boot_default_unchanged', 'capture_sha256'), 'attended record')
        policy = read_json(ROOT / 'config/j314s.json')['attended_recovery']
        require(type(record['schema_version']) is int and record['schema_version'] == 1 and
                record['target'] == 'j314s-t6000', 'Not a version 1 J314s record')
        require(record['destination'] in policy['destinations'], 'Unexpected recovery destination')
        require(record['boot_default_unchanged'] is True, 'Boot default preservation unconfirmed')
        require(seconds(record['return_seconds'], 'return_seconds') > 0, 'Missing return time')
        digest(record['capture_sha256'], 'capture_sha256')
        return [{'id': 'evidence.attended-return', 'status': 'RECORDED', 'detail': record['destination']},
                {'id': 'evidence.capture-review', 'status': 'MISSING',
                 'detail': 'Review reset and destination in the local capture. No unattended retry.'}]
    fields(record, ('schema_version', 'target', 'linux', 'controller', 'loader_backup', 'window', 'stages'), 'record')
    require(type(record['schema_version']) is int and record['schema_version'] == 1 and
            record['target'] == 'j314s-t6000', 'Not a version 1 J314s record')
    results = []

    def item(ident, present, detail=''):
        results.append({'id': ident, 'status': 'RECORDED' if present else 'MISSING', 'detail': '' if present else detail})

    linux = fields(record['linux'], ('kernel', 'loader_path', 'loader_sha256'), 'linux')
    require(isinstance(linux['kernel'], str) and 0 < len(linux['kernel']) <= 128, 'linux.kernel is missing')
    require(isinstance(linux['loader_path'], str) and linux['loader_path'].startswith('/'), 'linux.loader_path is not absolute')
    digest(linux['loader_sha256'], 'linux.loader_sha256')

    controller = record['controller']
    if controller is not None:
        fields(controller, ('system', 'machine', 'tool_sha256', 'arguments', 'usb_location'), 'controller')
        require((controller['system'], controller['machine']) == ('Darwin', 'arm64'), 'The controller is not an Apple Silicon Mac with macOS')
        recovery.guard_native(0, controller['arguments'] if isinstance(controller['arguments'], list) else ())
        digest(controller['tool_sha256'], 'controller.tool_sha256')
        require(type(controller['usb_location']) is int and 0 < controller['usb_location'] < 1 << 32, 'controller.usb_location is missing')
    item('evidence.controller', controller is not None, 'a second machine with a pinned reset tool and USB port')

    backup = record['loader_backup']
    if backup is not None:
        fields(backup, ('sha256', 'on_target', 'on_controller', 'restore_rehearsed'), 'loader_backup')
        require(backup['sha256'] == linux['loader_sha256'], 'The backup is not the installed loader')
        require(all(type(backup[k]) is bool for k in ('on_target', 'on_controller', 'restore_rehearsed')), 'loader_backup flags must be booleans')
    item('evidence.loader-backup', bool(backup and all(backup[k] for k in ('on_target', 'on_controller', 'restore_rehearsed'))),
         'a verified copy on both machines and a rehearsed restore')

    window = record['window']
    if window is not None:
        fields(window, ('build_tag', 'image_sha256'), 'window')
        digest(window['image_sha256'], 'window.image_sha256')
        require(isinstance(window['build_tag'], str) and window['build_tag'].startswith(PIN + '-') and
                window['build_tag'] != J293_TAG and window['image_sha256'] != J293_WINDOW, 'The window is not a J314s build of the pinned m1n1')
    item('evidence.window', window is not None, 'a J314s build of the proxy window; none exists')

    stages, seen = record['stages'], set()
    require(isinstance(stages, dict) and set(stages) <= set(STAGES), 'Unknown stage')
    previous = True
    for stage, count in STAGES.items():
        cycles = stages.get(stage, [])
        require(isinstance(cycles, list) and len(cycles) <= 32, f'{stage} is not a list of cycles')
        require(not cycles or controller is not None, f'{stage} has cycles but no controller')
        require(not cycles or previous, f'{stage} was run before the previous stage was complete')
        require(not cycles or stage == 'halted-linux' or window is not None, f'{stage} has cycles but no window')
        for number, cycle in enumerate(cycles, 1):
            check_cycle(stage, cycle, linux, window, seen, f'{stage} cycle {number}')
        previous = len(cycles) >= count
        item('evidence.' + stage, previous, f'{len(cycles)} of {count} reset cycles')
    return results


# ---- Report ----
OPEN = {'MISMATCH', 'UNKNOWN', 'MISSING', 'REFUSES_J314S', 'FIXED_FOR_J293'}


def report(sections):
    missing = [item['id'] for items in sections.values() for item in items if item['status'] in OPEN]
    return {'schema_version': 1, 'target': 'j314s-t6000',
            'status': 'BLOCKED' if missing else 'CONSISTENT_FOR_REVIEW', 'open': missing, **sections,
            'execution_permitted': False, 'hardware_boot_observed': False,
            'limits': ['Trees and records are claims from files; no device was contacted.',
                       'A recorded reset covers the state it was made from, not a hung kernel.']}


def absent(name, what):
    return [{'id': name, 'status': 'MISSING', 'detail': what}]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest='command', required=True)
    commands.add_parser('gates')
    commands.add_parser('prerequisite')
    for name in ('tree', 'evidence'):
        commands.add_parser(name).add_argument('file', type=Path)
    every = commands.add_parser('assess')
    every.add_argument('--tree', type=Path)
    every.add_argument('--evidence', type=Path)
    args = parser.parse_args(argv)
    if args.command == 'prerequisite':
        import prerequisite
        return prerequisite.main()
    tree = args.file if args.command == 'tree' else getattr(args, 'tree', None)
    evidence = args.file if args.command == 'evidence' else getattr(args, 'evidence', None)
    sections = {}
    try:
        if args.command in ('tree', 'assess'):
            sections['tree'] = absent('tree', 'the packed Apple tree of this machine')
            if tree:
                with outside_repository(tree).open('rb') as stream:
                    sections['tree'] = check_tree(stream.read(TREE_MAX + 1))
        if args.command in ('evidence', 'assess'):
            sections['evidence'] = absent('evidence', 'recorded reset cycles of this machine')
            if evidence:
                sections['evidence'] = check_evidence(read_json(outside_repository(evidence)))
        if args.command in ('gates', 'assess'):
            sections['gates'] = gates.run()
    except (ValidationError, gates.ControlFailed, OSError, ValueError) as error:
        print(json.dumps({'status': 'REJECTED', 'error': str(error), 'execution_permitted': False}))
        return 1
    result = report(sections)
    print(json.dumps(result, indent=2))
    return BLOCKED if result['status'] == 'BLOCKED' else 0


if __name__ == '__main__':
    sys.exit(main())
