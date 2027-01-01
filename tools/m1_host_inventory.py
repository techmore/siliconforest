#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Chris Kearney and the SiliconForest contributors
"""Inventory an Apple host's Linux device tree and compare it with this tree's assumptions.

Read-only and offline. SOURCE is an unpacked device tree directory (default: this
machine's /proc/device-tree) or a JSON fixture from fixtures/apple-platform. Only an
allowlist of properties is opened; serial numbers, /chosen and calibration data are not.

  inventory [SOURCE]   print the normalized facts
  identify [SOURCE]    identify a board without assuming an M1-shaped device tree
  check [SOURCE]       compare them with the T8103 assumptions the code makes today
  compare A B          print the facts that differ

`check` exits 0 if every assumption it can test matches, 77 (BLOCKED) if not, 1 if the
source cannot be read. Exit 0 is not clearance to boot and adds no supported machine: the
existing hardware gates (tools/m1_proxy_preflight.py and the launchers) are separate, are
not consulted or changed, and still accept only the J293. See docs/M1_PRO_COMPATIBILITY.md.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import stat
import sys

try:
    from .lab import ValidationError, read_json
except ImportError:
    from lab import ValidationError, read_json

LIVE_TREE = Path('/proc/device-tree')
LIVE_CPUS = Path('/sys/devices/system/cpu')
MAX_PROPERTY = 64 * 1024
MAX_CHILDREN = 1024
GIB = 1 << 30
BLOCKED = 77
NODE = re.compile(r'[A-Za-z0-9,._+-]+(?:@[0-9a-f,]+)?')
# Everything this tool may open. Anything else is a programming error, not a read.
PROPERTIES = frozenset((
    'compatible', 'reg', 'interrupts', 'device_type',
    '#address-cells', '#size-cells', '#interrupt-cells',
))
# Linux generic compatible -> the name used in the inventory (roadmap SF-A, issue #24).
SERVICES = {
    'apple,pmgr': 'pmgr', 'apple,smc': 'smc', 'apple,pinctrl': 'gpio',
    'apple,i2c': 'i2c', 'apple,pcie': 'pcie', 'apple,wdt': 'watchdog',
    'apple,s5l-uart': 'uart',
}
AIC_VERSIONS = {'apple,aic': 1, 'apple,aic2': 2, 'apple,aic3': 3}
LIMITS = (
    'Linux device tree facts only; the Apple device tree (ADT) the kernel boots from was not read.',
    'No MMIO, AIC, DART or PMGR register was read, and nothing was written.',
    'A matching check is not hardware support, a boot result or permission to boot.',
)
# True for any machine other than the one the code was brought up on.
NOT_OBSERVABLE = (
    'ADT facts: aic version string and reg list, /arm-io ranges, cpu-impl-reg, dram-base, MCC layout',
    'iBoot/OS firmware profile and the GPU, SMC and DCP firmware ABI that goes with it',
    'A tested external reset and recovery path for this machine',
    'An XNU kernel, platform expert and collection built for this SoC',
)


class DirectoryTree:
    """A device tree as Linux exposes it. Opens regular files read-only, never links."""

    def __init__(self, root: Path):
        self.root = root
        if not root.is_dir():
            raise ValidationError(f'No device tree directory at {root}')

    def children(self, path: str) -> list[str]:
        names = []
        with os.scandir(self.root / path) as entries:
            for entry in entries:
                if entry.is_dir(follow_symlinks=False) and NODE.fullmatch(entry.name):
                    names.append(entry.name)
        if len(names) > MAX_CHILDREN:
            raise ValidationError(f'Too many nodes under /{path}')
        return sorted(names)

    def read(self, path: str, name: str) -> bytes | None:
        try:
            fd = os.open(self.root / path / name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
        except FileNotFoundError:
            return None
        with os.fdopen(fd, 'rb') as stream:
            if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
                raise ValidationError(f'/{path}/{name} is not a regular property')
            data = stream.read(MAX_PROPERTY + 1)
        if len(data) > MAX_PROPERTY:
            raise ValidationError(f'/{path}/{name} is too large')
        return data


class FixtureTree:
    """The same interface over {"nodes": {path: {property: [strings] or [cells]}}}."""

    def __init__(self, nodes):
        if not isinstance(nodes, dict) or '' not in nodes:
            raise ValidationError('Fixture has no root node')
        self.nodes = {}
        for path, properties in nodes.items():
            if not isinstance(properties, dict) or (path and not all(map(NODE.fullmatch, path.split('/')))):
                raise ValidationError(f'Invalid fixture node: {path}')
            self.nodes[path] = {name: self.encode(path, name, value) for name, value in properties.items()}

    @staticmethod
    def encode(path: str, name: str, value) -> bytes:
        if name not in PROPERTIES or not isinstance(value, list) or not value:
            raise ValidationError(f'Invalid fixture property: /{path}/{name}')
        if all(isinstance(item, str) for item in value):
            return b''.join(item.encode('ascii') + b'\0' for item in value)
        out = b''
        for item in value:
            if type(item) is not int or not 0 <= item < 1 << 32:
                raise ValidationError(f'Invalid fixture cell in /{path}/{name}')
            out += item.to_bytes(4, 'big')
        return out

    def children(self, path: str) -> list[str]:
        prefix = path + '/' if path else ''
        return sorted(p[len(prefix):] for p in self.nodes
                      if p and p.startswith(prefix) and '/' not in p[len(prefix):])

    def read(self, path: str, name: str) -> bytes | None:
        return self.nodes.get(path, {}).get(name)


def prop(tree, path: str, name: str) -> bytes | None:
    if name not in PROPERTIES:
        raise ValidationError(f'Property {name} is outside the allowlist')
    return tree.read(path, name)


def strings(tree, path: str, name: str) -> list[str]:
    raw = prop(tree, path, name)
    if raw is None:
        return []
    if not raw.endswith(b'\0') or any(c and not 0x20 <= c < 0x7f for c in raw):
        raise ValidationError(f'/{path}/{name} is not a string list')
    return raw[:-1].decode('ascii').split('\0')


def cells(tree, path: str, name: str) -> list[int]:
    raw = prop(tree, path, name)
    if raw is None:
        return []
    if len(raw) % 4:
        raise ValidationError(f'/{path}/{name} is not a cell list')
    return [int.from_bytes(raw[i:i + 4], 'big') for i in range(0, len(raw), 4)]


def number(tree, path: str, name: str) -> int:
    value = cells(tree, path, name)
    if len(value) != 1:
        raise ValidationError(f'/{path}/{name} is missing or not one cell')
    return value[0]


def registers(tree, parent: str, path: str) -> list[tuple[int, int]]:
    """Address/size pairs; only the two-cell addressing Apple trees use is accepted."""
    if number(tree, parent, '#address-cells') != 2 or number(tree, parent, '#size-cells') != 2:
        raise ValidationError(f'/{parent} does not use two address and two size cells')
    value = cells(tree, path, 'reg')
    if not value or len(value) % 4:
        raise ValidationError(f'/{path}/reg is missing or truncated')
    pairs = [(a << 32 | b, c << 32 | d) for a, b, c, d in zip(*[iter(value)] * 4)]
    if any(base + size > 1 << 64 for base, size in pairs):
        raise ValidationError(f'/{path}/reg wraps')
    return pairs


def hex_(value: int) -> str:
    return f'0x{value:x}'


def inventory_memory(tree) -> dict:
    spans = []
    for name in tree.children(''):
        if strings(tree, name, 'device_type') == ['memory']:
            spans += [(base, base + size) for base, size in registers(tree, '', name) if size]
    if not spans:
        raise ValidationError('The device tree describes no memory')
    # Rounded outwards to 1 GiB: enough for every check, and it leaves out this boot's
    # firmware layout. Linux sees memory above the carveouts, so the exact base is not DRAM's.
    low = min(s[0] for s in spans) // GIB * GIB
    high = -(-max(s[1] for s in spans) // GIB) * GIB
    return {'base_1gib': hex_(low), 'end_1gib': hex_(high)}


def inventory_cpus(tree, midr_parts) -> dict:
    if number(tree, 'cpus', '#address-cells') != 2 or number(tree, 'cpus', '#size-cells') != 0:
        raise ValidationError('/cpus does not use two address cells')
    clusters, seen = {}, set()
    for name in tree.children('cpus'):
        if strings(tree, 'cpus/' + name, 'device_type') != ['cpu']:
            continue
        reg = cells(tree, 'cpus/' + name, 'reg')
        kinds = strings(tree, 'cpus/' + name, 'compatible')
        if len(reg) != 2 or not kinds:
            raise ValidationError(f'/cpus/{name} has no usable reg and compatible')
        mpidr = reg[0] << 32 | reg[1]
        if mpidr in seen:
            raise ValidationError(f'/cpus/{name} repeats a CPU')
        seen.add(mpidr)
        cluster = clusters.setdefault(mpidr >> 8, {'mpidr': hex_(mpidr >> 8 << 8), 'kind': kinds[0], 'cpus': 0})
        if cluster['kind'] != kinds[0]:
            raise ValidationError(f'/cpus/{name} mixes core types in one cluster')
        cluster['cpus'] += 1
    if not seen:
        raise ValidationError('The device tree describes no CPU')
    return {'count': len(seen), 'clusters': [clusters[key] for key in sorted(clusters)],
            'midr_parts': midr_parts}


# Exact Apple hardware pairs from the Aurora installer inventory. Recognition
# is independent of both the release catalog and the hardware write gates.
MODELS = {
    ('apple,j293', 'apple,t8103'): ('MacBook Pro 13-inch M1', 'J293'),
    ('apple,j313', 'apple,t8103'): ('MacBook Air M1', 'J313'),
    ('apple,j314s', 'apple,t6000'): ('MacBook Pro 14-inch M1 Pro', 'J314s'),
    ('apple,j773g', 'apple,t8132'): ('Mac mini M4', 'J773g'),
    ('apple,j773s', 'apple,t6040'): ('Mac mini M4 Pro', 'J773s'),
}


def board_pair(tree):
    root = strings(tree, '', 'compatible')
    socs = [c for c in root if re.fullmatch(r'apple,t[0-9a-f]{4}', c)]
    boards = [c for c in root if re.fullmatch(r'apple,j[0-9]{3}[a-z]*', c)]
    if len(socs) != 1 or len(boards) != 1:
        raise ValidationError('Not a device tree of one known Apple board and SoC')
    return boards[0], socs[0]


def identify(tree):
    board, soc = board_pair(tree)
    model, target = MODELS.get((board, soc), (None, None))
    return dict(board=board, soc=soc, model=model, target=target,
                status='RECOGNIZED' if model else 'BLOCKED',
                support_enabled=False, install_eligible=False)


def inventory(tree, midr_parts: list[str] | None = None) -> dict:
    board, soc = board_pair(tree)
    controllers, services, darts = [], {}, set()
    for name in tree.children('soc'):
        path = 'soc/' + name
        kinds = strings(tree, path, 'compatible')
        version = next((AIC_VERSIONS[k] for k in kinds if k in AIC_VERSIONS), None)
        if version:
            controllers.append({
                'version': version, 'interrupt_cells': number(tree, path, '#interrupt-cells'),
                'reg': [[hex_(base), hex_(size)] for base, size in registers(tree, 'soc', path)]})
        # The specific name comes first; t6000-dart nodes may list a later type after it.
        if kinds and re.fullmatch(r'apple,t[0-9a-f]{4}(?:-[a-z0-9]+)?-dart', kinds[0]):
            darts.add(kinds[0])
        for kind in kinds:
            if kind in SERVICES:
                services.setdefault(SERVICES[kind], []).append((registers(tree, 'soc', path)[0][0], path, kinds[0]))
    if len(controllers) != 1:
        raise ValidationError(f'Expected one AIC, found {len(controllers)}')
    aic = controllers[0]
    found = {}
    for service, nodes in sorted(services.items()):
        found[service] = []
        for base, path, kind in sorted(nodes):
            item = {'compatible': kind, 'base': hex_(base)}
            specifier = cells(tree, path, 'interrupts')
            width = aic['interrupt_cells']
            if specifier and service in ('uart', 'watchdog'):
                # AICv1: type, number, flags. AICv2 and later: type, die, number, flags.
                if width not in (3, 4) or len(specifier) % width or specifier[0] != 0:
                    raise ValidationError(f'/{path}/interrupts is not an AIC IRQ specifier')
                item['irq'] = specifier[width - 2]
            found[service].append(item)
    return {'schema_version': 1, 'board': board, 'soc': soc,
            'memory': inventory_memory(tree), 'aic': aic,
            'cpus': inventory_cpus(tree, midr_parts),
            'dart_types': sorted(darts), 'services': found}


PREFLIGHT = 'tools/m1_proxy_preflight.py'
SF = 'integrations/siliconforest/'
# Original upstream paths and hashes are documented in docs/M1_PRO_COMPATIBILITY.md.
AIC_DRIVER = ('SFAppleAIC.cpp, sources.lock upstream-base c713d8fb, patched locally '
              'with the original register map')
BOARD_CONFIG = ('sources.lock upstream-base c713d8fb '
                'src/Kernel/xnu/pexpert/pexpert/arm64/board_config.h')


class Check:
    """One assumption: what the code expects, where it says so, and how to observe it.

    `sources` are (file in this repository, exact text in it); tests/test_m1_host_inventory.py
    fails when the text is gone, so the table cannot outlive the code it describes.
    `external` names a pinned source outside this repository. A failed check is BLOCKED where
    the code is wrong for the machine, UNPROVEN where it has a value nobody has run, and
    UNKNOWN where the fact was not observed. None of the three passes.
    """

    def __init__(self, ident, expected, sources, observe, ok, consequence, external=None,
                 mismatch='BLOCKED'):
        self.ident, self.expected, self.sources = ident, expected, sources
        self.observe, self.ok, self.consequence, self.external = observe, ok, consequence, external
        self.mismatch = mismatch

    def run(self, facts: dict) -> dict:
        observed = self.observe(facts)
        missing = observed is None or observed == []
        result = {'id': self.ident, 'status': 'UNKNOWN' if missing else 'MATCH' if self.ok(observed) else self.mismatch,
                  'expected': self.expected, 'observed': observed,
                  'sources': [f'{path}: {text}' for path, text in self.sources]}
        if self.external:
            result['external_source'] = self.external
        if result['status'] != 'MATCH':
            result['consequence'] = self.consequence
        return result


def bases(service):
    return lambda facts: [item['base'] for item in facts['services'].get(service, [])]


def irqs(facts):
    return sorted({item['irq'] for items in facts['services'].values() for item in items if 'irq' in item})


CHECKS = (
    # Device tree
    Check('device-tree.board', 'apple,j293',
          [(PREFLIGHT, "'apple,j293', 'apple,t8103'"), (SF + 'm1-dart-survey/board.c', '"target-type","J293"')],
          lambda f: f['board'], lambda v: v == 'apple,j293',
          'The launchers and the kext board checks refuse the machine. They must keep doing so.'),
    Check('device-tree.uart0', 'uart at 0x235200000',
          [(PREFLIGHT, 'UART_ADDR = 0x235200000')],
          bases('uart'), lambda v: '0x235200000' in v,
          'No early console: the preflight and bootstrap compare uart0 with this address.'),
    Check('device-tree.pmgr', 'pmgr at 0x23b700000',
          [(SF + 'm1-dart-survey/board.c', 'UINT64_C(0x23b700000)'), (SF + 'm1-dart-survey/board.c', '"pmgr1,t8103"')],
          bases('pmgr'), lambda v: '0x23b700000' in v,
          'The fixed power-domain table (ids, parents, addresses) is the T8103 one.'),
    Check('device-tree.dart', 'apple,t8103-dart (the ADT calls it dart,t8020)',
          [(SF + 'm1-dart-survey/board.c', '"dart,t8020"'),
           (SF + 'm1-apcie-host/dart/sf_dart_map.cpp', 'apple_dart_t8020_hw_stream_command')],
          lambda f: f['dart_types'], lambda v: 'apple,t8103-dart' in v,
          'The shared DART work (SF-A A5) has only the T8020 registers and page-table format.'),
    # Memory
    Check('memory.dram-base', 'DRAM starts at 0x800000000',
          [(SF + 'm1-apcie-bridge/mcc_snapshot/mcc_snapshot.h', '#define MCP_DRAM_BASE UINT64_C(0x800000000)'),
           (SF + 'm1-apcie-bridge/native_policy_snapshot/facts_wire.py', 'DRAM_BASE = 0x800000000')],
          lambda f: f['memory']['base_1gib'], lambda v: v == '0x800000000',
          'The MCC carveout decoder combines register fields with this base.'),
    Check('memory.physical-limit', 'all memory below 2^36',
          [(SF + 'm1-apcie-bridge/mcc_snapshot/mcc_snapshot.h', '#define MCP_PA_LIMIT UINT64_C(0x1000000000)')],
          lambda f: f['memory']['end_1gib'], lambda v: int(v, 16) <= 1 << 36,
          'Needs a 42-bit physical address kernel and wider range checks; do not just raise the limit.',
          BOARD_CONFIG + ': __ARM_42BIT_PA_SPACE__ for T6000, not for T8103'),
    Check('memory.proxy-window', 'memory inside [0x800000000, 0x1800000000)',
          [(SF + 'm1-bringup/bootstrap_progress.py', 'require(0x800000000 <= base < 0x1800000000 - len(window)')],
          lambda f: [f['memory']['base_1gib'], f['memory']['end_1gib']],
          lambda v: 0x800000000 <= int(v[0], 16) and int(v[1], 16) <= 0x1800000000,
          'The launcher rejects the live m1n1 base before it reads the boot arguments.'),
    # AIC
    Check('aic.version', 1,
          [(SF + 'm1-keyboard/m1kbd_board.c', '"/arm-io/aic","compatible","aic,1"'),
           (SF + 'm1-dart-survey/board.c', '"/arm-io/aic","compatible","aic,1"')],
          lambda f: f['aic']['version'], lambda v: v == 1,
          'The driver uses AICv1 target (0x3000) and mask (0x4100, 0x4180) offsets. AICv2 has its '
          'per-IRQ configuration array from 0x2000 and places its masks after it, by IRQ capacity.',
          AIC_DRIVER),
    Check('aic.event-register', 'one register range, event at offset 0x2004 in it',
          [(SF + 'm1-bringup-platform/platform.patch', '*outSize = (IOByteCount)r[1];')],
          lambda f: f['aic']['reg'], lambda v: len(v) == 1 and int(v[0][1], 16) > 0x2004,
          'The event register is in its own range, which the driver neither maps nor reads.', AIC_DRIVER),
    Check('aic.irq-number', 'interrupt numbers of at most 1023 (10-bit mask)', [],
          irqs, lambda v: max(v) <= 0x3ff,
          'Numbers are cut to 10 bits, so an interrupt would reach another device\'s handler.', AIC_DRIVER),
    # CPU and boot
    Check('boot.soc-kernel', 'apple,t8103',
          [(SF + 'm1-bringup/normal_image.py', "b'DEBUG_ARM64_T8103' in data"),
           (SF + 'm1-bringup/candidate.patch', '-DARM64_BOARD_CONFIG_T8103')],
          lambda f: f['soc'], lambda v: v == 'apple,t8103',
          'Only a T8103 kernel is built, and the image check accepts no other.'),
    Check('boot.cpu-count', 'at most 8',
          [(SF + 'm1-native-boot/native_boot.py', 'require(0 < cpu < 8,'),
           (SF + 'm1-smp/launcher/host_progress-smp.patch', "r'cpus=[1-8]'")],
          lambda f: f['cpus']['count'], lambda v: v <= 8,
          'The launcher cannot hold or start the additional cores.', BOARD_CONFIG + ': MAX_CPUS 8'),
    Check('boot.cpu-clusters', 'at most 2', [],
          lambda f: len(f['cpus']['clusters']), lambda v: v <= 2,
          'XNU\'s per-cluster arrays and limits for T8103 end at two.', BOARD_CONFIG + ': MAX_CPU_CLUSTERS 2'),
    Check('boot.midr-parts', ['0x22', '0x23'],
          [(PREFLIGHT, "MIDR_PARTS = {0x22: 'T8103 Icestorm', 0x23: 'T8103 Firestorm'}")],
          lambda f: f['cpus']['midr_parts'], lambda v: set(v) <= {'0x22', '0x23'},
          'The preflight rejects the boot CPU; per-core errata settings are also chosen by part.'),
    Check('boot.cpu-start', 'apple,t8103, the only SoC this has run on',
          [(SF + 'm1-smp/platform-patches/0001-SFAppleBootCPUPMGR-start-secondary-cores.patch',
            'CPU_START_OFF_T8103; the only one that has been run')],
          lambda f: f['soc'], lambda v: v == 'apple,t8103',
          'The table has an offset for 0x6000 (from m1n1), never exercised here.', mismatch='UNPROVEN'),
    Check('boot.watchdog', 'watchdog at 0x23d2b0000',
          [(SF + 'm1-native-boot/native_boot.py', 'T8103_WDT = 0x23d2b0000')],
          bases('watchdog'), lambda v: v == ['0x23d2b0000'],
          'A native boot could not arm the reset that ends it, which is its recovery path.'),
)


def check(facts: dict) -> dict:
    results = [item.run(facts) for item in CHECKS]
    open_ = [item['id'] for item in results if item['status'] != 'MATCH']
    return {'schema_version': 1, 'status': 'BLOCKED' if open_ else 'T8103_ASSUMPTIONS_MATCH',
            'board': facts['board'], 'soc': facts['soc'], 'open': open_, 'checks': results,
            'not_observable_here': list(NOT_OBSERVABLE), 'limits': list(LIMITS),
            'support_enabled': False, 'hardware_boot_observed': False}


def flatten(value, path: str = '') -> dict:
    if isinstance(value, dict):
        return {k: v for key in value for k, v in flatten(value[key], f'{path}.{key}' if path else key).items()}
    return {path: value}


def compare(left: dict, right: dict) -> dict:
    a, b = flatten(left), flatten(right)
    keys = sorted(a.keys() | b.keys())
    return {'left': left['board'], 'right': right['board'],
            'same': [k for k in keys if k in a and k in b and a[k] == b[k]],
            'different': {k: [a.get(k), b.get(k)] for k in keys if k not in a or k not in b or a[k] != b[k]}}


def live_midr_parts(root: Path = LIVE_CPUS) -> list[str] | None:
    parts = set()
    for path in root.glob('cpu[0-9]*/regs/identification/midr_el1'):
        parts.add(int(path.read_text(encoding='ascii'), 16) >> 4 & 0xfff)
    return [hex_(part) for part in sorted(parts)] or None


def load(source: Path, *, identity_only=False) -> dict:
    """Facts of a device tree directory, or of a JSON fixture."""
    if source.is_dir():
        # Core identification comes from sysfs, so only this machine's own tree can have it.
        if identity_only:
            return identify(DirectoryTree(source))
        return inventory(DirectoryTree(source), live_midr_parts() if source == LIVE_TREE else None)
    document = read_json(source)
    if document.get('schema_version') != 1 or set(document) != {'schema_version', 'provenance', 'midr_parts', 'nodes'}:
        raise ValidationError(f'{source} is not an apple-platform fixture')
    parts = document['midr_parts']
    if not isinstance(parts, list) or not all(isinstance(p, str) and re.fullmatch('0x[0-9a-f]{2,3}', p) for p in parts):
        raise ValidationError(f'{source} has invalid midr_parts')
    tree = FixtureTree(document['nodes'])
    return identify(tree) if identity_only else inventory(tree, parts)


def target_check(facts: dict) -> dict:
    """Compare structural facts only. Matching never authorizes an installation."""
    profile = read_json(Path(__file__).resolve().parents[1] / 'config/j314s.json')
    expected = flatten(profile['inventory'])
    observed = flatten(facts)
    mismatch = {k: {'expected': v, 'observed': observed.get(k)}
                for k, v in expected.items() if observed.get(k) != v}
    return {'target': profile['roles']['target'], 'status': 'BLOCKED' if mismatch else 'MATCH',
            'different': mismatch, 'execution_permitted': False}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest='command', required=True)
    for name in ('inventory', 'check', 'identify', 'target'):
        commands.add_parser(name).add_argument('source', nargs='?', type=Path, default=LIVE_TREE)
    both = commands.add_parser('compare')
    both.add_argument('left', type=Path)
    both.add_argument('right', type=Path)
    args = parser.parse_args(argv)
    try:
        if args.command == 'compare':
            result = compare(load(args.left), load(args.right))
        else:
            result = load(args.source, identity_only=args.command == "identify")
            if args.command == 'target':
                result = target_check(result)
            elif args.command == 'check':
                result = check(result)
    except (ValidationError, OSError, ValueError) as exc:
        print(json.dumps({'status': 'REJECTED', 'error': str(exc)}))
        return 1
    print(json.dumps(result, indent=2))
    return BLOCKED if result.get('status') == 'BLOCKED' else 0


if __name__ == '__main__':
    sys.exit(main())
