#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Chris Kearney and the SiliconForest contributors
"""Compare an XNU machine configuration with the facts of an Apple SoC. Host-only, opt-in.

  check --xnu DIR [--config T6000] [--diagnostic] [--facts fixtures/apple-platform/t6000-j314s.json]

DIR is src/Kernel/xnu of an existing local copy of the base tree pinned in sources.lock;
nothing is downloaded and DIR is not written. The lab patches of rebase/kernel.nix that touch
the inspected files are applied to a temporary copy. GNU make then evaluates the real
MakeInc.def.in, and clang preprocesses the real headers and assembly. Nothing is compiled,
linked, built or booted, and only JSON fixtures are read, never /proc/device-tree.

If the tree has no compiler flags for the configuration, T8103's are borrowed with the board
macro replaced. That shows what the headers say; it does not make the configuration selectable.

--diagnostic also applies DIAGNOSTIC_PATCH to the temporary copy. It makes T6000 selectable, so the
check uses T6000's own flags. XNU's doconf then reads the MASTER files, cmake runs the kernel
configuration guards of CMakeLists.txt, and both are compared with T8103 as the control. This needs
tcsh, unifdef and cmake. No kernel recipe applies that patch.

Exit 0: every check matches. 77: BLOCKED. 1: wrong source, missing tool or unreadable input.
Exit 0 would not be a build or clearance to boot: no hardware gate reads this result.
See docs/T6000_KERNEL_CONFIG.md.
"""
from __future__ import annotations

import argparse
import ast
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

try:
    from . import m1_host_inventory as inventory
    from .lab import ValidationError, regular_file
except ImportError:
    import m1_host_inventory as inventory
    from lab import ValidationError, regular_file

ROOT = Path(__file__).resolve().parents[1]
FACTS = ROOT / 'fixtures/apple-platform/t6000-j314s.json'
PREFIX = 'src/Kernel/xnu/'
BOARD = 'pexpert/pexpert/arm64/board_config.h'
MAKEFILE = 'cmake/MakeInc.def.in'
START, CACHES, INTEGRITY = 'osfmk/arm64/start.s', 'osfmk/arm64/caches_asm.s', 'osfmk/arm64/amcc_rorgn.c'
# The inspected files, at the baseRename tree of sources.lock.
PINS = {
    'CMakeLists.txt':
        'fa7a23da07b1474c7be32cb498af6584b928f6b16bb7065bf3dd6cb870c3455e',
    'cmake/MakeInc.def.in':
        'd9b5eb2fae2a26026f782fd3eccc62be2e1c099ff6b2a08647cfb45e68f807c0',
    'SETUP/config/doconf':
        'e56adddb1011213afd1328a782a5df517f1a42a2e9bc8aadd8ffa7220b3550e6',
    'config/MASTER':
        '9767dc4e435b254eb4632f47ba83b9aeb14f216b6db1636b0e8fcae7c8b7f337',
    'config/MASTER.arm64.t8103':
        '0c9a8b9e36167b93d768d1f96ca41c1dbe1ccdae1a26c8616c2c5f2a2f5c4ec0',
    'pexpert/pexpert/arm64/board_config.h':
        'b5fc0ce5c52b77bd875acf94ae40b588511a3557bd03d4d4ea813e8e9a39b25a',
    'pexpert/pexpert/arm64/H13.h':
        'ef9f9f76a94596de56d84b6cc0602608063bf6cf0de741538bae8326f593f614',
    'pexpert/pexpert/arm64/apple_arm64_common.h':
        '955db10b393023ca2f7603200febaf9a141bf1bf1a2fd2cc4c2c31ae9a53d765',
    'osfmk/arm64/proc_reg.h':
        '3114014b2bbf1518d08886226eec92ea492a1f6c35448a19164bb11430da5f37',
    'osfmk/arm64/machine_routines.c':
        '13f24b2385ce3dc5063a2ab654404f12d9947898a6c86cb0e9b67375ba06649d',
    'osfmk/arm64/start.s':
        '849d9326d4620aa0f162db0aa2f4992723be9717ce00e432630c4b4b212b5be9',
    'osfmk/arm64/caches_asm.s':
        '662891f98aed3a4e89bf2db9d120e82e25efdba17dc5c29e770f50eb3ac72225',
    'osfmk/arm64/amcc_rorgn.c':
        '7c347897b13570d4193980bffabdfc1d2eda5ba43a846b60dbbaf8916957eb47',
}
# New files of the lab patches that the inspected files include.
ADDED = ('osfmk/arm64/m1_cache_helpers.inc', 'osfmk/arm64/m1_progress_entry.inc')
# The patches of integrations/siliconforest/rebase/kernel.nix that touch the files above, in its
# order. A test compares this with the recipe.
LAB_PATCHES = tuple('integrations/siliconforest/' + name for name in (
    'm1-bringup/kernel-patches-tip/0001-xnu-m1-bringup-on-upstream-t8103.patch',
    'm1-dcp/kernel-patches/0004-xnu-t8103-may-be-built-as-development.patch',
    'm1-smp/kernel-patches-tip/0003-xnu-park-offline-cores-idle-accounting-deep-idle.patch',
))
# Opt-in: applied only for --diagnostic, after LAB_PATCHES. A test keeps it out of every recipe.
DIAGNOSTIC_PATCH = ('integrations/siliconforest/t6000-config/kernel-patches/'
                    '0001-xnu-t6000-diagnostic-configuration.patch')
DIAGNOSTIC_TOOLS = ('tcsh', 'unifdef', 'cmake', 'awk', 'sed')
CONFIGS = ('T6000', 'T8103')
CONTROL = 'T8103'
LAYOUT = ('ARM64_LINK_ADDR', 'ARM64_KC_BASE', 'ARM64_PLKSEG_ADDR')
VARIABLES = ('SUPPORTED_ARM64_MACHINE_CONFIGS', 'MACHINE_FLAGS', 'LARGE_MEMORY_DEFINE', 'CFLAGS_ARM64', *LAYOUT)
KERNEL_CONFIGS = ('RELEASE', 'DEVELOPMENT', 'DEBUG', 'KASAN')
# The kernel configurations the lab builds, and so the ones T6000 may have.
LAB_KERNELS = ('DEVELOPMENT', 'DEBUG')
CMAKE_GUARD = re.compile(r'^if\(SILICONFOREST_ARM64_MACHINE_CONFIG STREQUAL .*?^endif\(\)$', re.M | re.S)
NUMBERS = ('MAX_CPUS', 'MAX_CPU_CLUSTERS', 'MAX_CPU_CLUSTER_PHY_ID')
# TCR_ELx.IPS encodings (Arm ARM). proc_reg.h's TCR_IPS_VALUE puts one at TCR_IPS_SHIFT.
IPS_BITS = {0: 32, 1: 36, 2: 40, 3: 42, 4: 44, 5: 48}
# Selectors of the CTRR and PPL code that the lab's T8103 kernel leaves out.
PRIVATE = ('KERNEL_INTEGRITY_CTRR', 'PMAP_CS', 'PMAP_CS_ENABLE', 'XNU_MONITOR')
PRIVATE_HEADER = 'memmap_types.h'
BOARD_MACRO = re.compile(r'ARM64_BOARD_CONFIG_\w+')


def run(args: list[str], cwd: Path, env: dict[str, str]) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(args, cwd=cwd, env=env, capture_output=True, text=True, timeout=60, check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ValidationError(f'Cannot run {args[0]}: {exc}') from exc


def checked(args: list[str], cwd: Path, env: dict[str, str]) -> str:
    result = run(args, cwd, env)
    if result.returncode:
        raise ValidationError(f'{Path(args[0]).name} failed: {result.stderr.strip()[-2000:]}')
    return result.stdout


def number(text: str) -> int:
    """Value of an expanded integer constant expression."""
    def value(node) -> int:
        if isinstance(node, ast.Constant) and type(node.value) is int:
            return node.value
        if isinstance(node, ast.BinOp):
            left, right = value(node.left), value(node.right)
            if isinstance(node.op, ast.Add):
                return left + right
            if isinstance(node.op, ast.Sub):
                return left - right
            if isinstance(node.op, ast.LShift) and 0 <= right < 64:
                return left << right
        raise ValueError
    try:
        return value(ast.parse(re.sub(r'(?<=[0-9a-fA-F])[uUlL]+\b', '', text.strip()), mode='eval').body)
    except (SyntaxError, ValueError) as exc:
        raise ValidationError(f'Not an integer constant: {text.strip()[:200]!r}') from exc


def board_macros(flags: list[str]) -> list[str]:
    return [m.group() for flag in flags if flag.startswith('-D') and (m := BOARD_MACRO.match(flag[2:]))]


def borrowed(flags: list[str], donor: str, config: str) -> list[str]:
    """The donor's flags, with the two places that name the machine changed."""
    names = {f'-DARM64_BOARD_CONFIG_{donor}': f'-DARM64_BOARD_CONFIG_{config}',
             f'-DCURRENT_MACHINE_CONFIG_LC={donor.lower()}': f'-DCURRENT_MACHINE_CONFIG_LC={config.lower()}'}
    if sum(flag in names for flag in flags) != 2:
        raise ValidationError(f'{donor} flags do not name their machine as expected')
    return [names.get(flag, flag) for flag in flags]


def apply(patch: str, work: Path, env: dict[str, str], *options: str) -> None:
    # git apply skips every path without an error inside a repository's subdirectory.
    checked(['git', 'apply', *options, str(ROOT / patch)], work,
            {**env, 'GIT_CEILING_DIRECTORIES': str(work.parent)})


def prepare(xnu: Path, work: Path, env: dict[str, str]) -> Path:
    """Copy the pinned files and apply the lab patches to the copy."""
    for name, digest in PINS.items():
        data = regular_file(xnu / name).read_bytes()
        if hashlib.sha256(data).hexdigest() != digest:
            raise ValidationError(f'{xnu / name} is not the pinned source')
        target = work / PREFIX / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    for patch in LAB_PATCHES:
        apply(patch, work, env, *(f'--include={PREFIX}{name}' for name in (*PINS, *ADDED)))
    tree = work / PREFIX
    if 'DARWIN_LAB_M1_BRINGUP' not in (tree / BOARD).read_text() or not all((tree / n).is_file() for n in ADDED):
        raise ValidationError('The lab patches were not applied')
    return tree


def make_variables(make: str, tree: Path, config: str, work: Path, env: dict[str, str]) -> dict[str, list[str]]:
    query = work / 'query.mk'
    query.write_text(f'include {tree / MAKEFILE}\n'
                     f'MACHINE_FLAGS = $(MACHINE_FLAGS_ARM64_{config})\n'
                     + ''.join(f'$(info @{name}=$({name}))\n' for name in VARIABLES) + 'all:;@:\n')
    # TR and CC come from another makefile of the build; no compiler is needed here.
    output = checked([make, '-rs', '-f', str(query), 'all', 'TR=tr', 'CC=false', 'PLATFORM=MacOSX',
                      'CURRENT_ARCH_CONFIG=ARM64', 'CURRENT_KERNEL_CONFIG=DEVELOPMENT',
                      f'CURRENT_MACHINE_CONFIG={config}'], work, env)
    found = dict(re.findall(r'^@(\w+)=(.*)$', output, re.M))
    if set(found) != set(VARIABLES):
        raise ValidationError('MakeInc.def.in did not evaluate')
    return {name: value.split() for name, value in found.items()}


def master_options(tree: Path, config: str, kernel: str, work: Path, env: dict[str, str]) -> list[str]:
    """The option lines XNU's own doconf selects from MASTER and the machine's MASTER file."""
    master = tree / f'config/MASTER.arm64.{config.lower()}'
    with tempfile.TemporaryDirectory(dir=work) as out:
        # As osfmk/conf/Makefile runs it, without -c: that would run the config program.
        result = run(['tcsh', '-f', str(tree / 'SETUP/config/doconf'), '-verbose', '-cpu', 'arm64',
                      '-soc', config.lower(), '-platform', 'MacOSX', '-d', out, '-m', str(master.parent), kernel],
                     work, {**env, 'OBJROOT': out, 'SRCROOT': str(tree), 'SOURCE': str(tree / 'osfmk/conf')})
        # doconf falls back to another MASTER file, and hides a failed pipeline from its exit code.
        if result.returncode or result.stderr or f'MASTER_CPU={master}' not in result.stdout.splitlines():
            raise ValidationError(f'doconf did not use {master.name}: {(result.stderr or result.stdout)[-500:]}')
        lines = (Path(out) / f'config.{kernel}_ARM64').read_text().splitlines()
    paths = ('builddir', 'objectdir', 'sourcedir')
    options = sorted(' '.join(line.split()) for line in lines if line.strip() and line.split()[0] not in paths)
    if 'machine "arm64"' not in options:
        raise ValidationError(f'doconf selected no configuration from {master.name}')
    return options


def refused_kernels(tree: Path, config: str, work: Path, env: dict[str, str]) -> list[str]:
    """The kernel configurations that the machine guards of CMakeLists.txt refuse."""
    guards = CMAKE_GUARD.findall((tree / 'CMakeLists.txt').read_text())
    if not guards:
        raise ValidationError('CMakeLists.txt has no machine guards')
    script = work / 'guards.cmake'
    script.write_text('\n'.join(guards) + '\nmessage(STATUS "accepted")\n')
    refused = []
    for kernel in KERNEL_CONFIGS:
        result = run(['cmake', f'-DSILICONFOREST_ARM64_MACHINE_CONFIG={config}',
                      f'-DSILICONFOREST_XNU_KERNEL_CONFIG={kernel}', '-P', str(script)], work, env)
        if result.returncode and f'{config} ' in result.stderr:
            refused.append(kernel)
        elif result.returncode or 'accepted' not in result.stdout:
            raise ValidationError(f'cmake failed on the machine guards: {result.stderr[-500:]}')
    return refused


def settings(make: str, tree: Path, config: str, work: Path, env: dict[str, str]) -> dict:
    """Everything the diagnostic patch may change for one machine."""
    variables = make_variables(make, tree, config, work, env)
    return {**{name: variables[name] for name in VARIABLES if name != 'SUPPORTED_ARM64_MACHINE_CONFIGS'},
            'refused': refused_kernels(tree, config, work, env),
            'options': {kernel: master_options(tree, config, kernel, work, env) for kernel in LAB_KERNELS}}


def compare(own: dict, control: dict, before: dict, config: str) -> dict:
    """The selected machine against the control, and the control against itself without the patch."""
    return {
        'layout': {name: own[name] for name in LAYOUT},
        'control_layout': {name: control[name] for name in LAYOUT},
        'flags_differ': sorted(set(own['MACHINE_FLAGS'] + own['CFLAGS_ARM64'])
                               ^ set(borrowed(control['MACHINE_FLAGS'], CONTROL, config) + control['CFLAGS_ARM64'])),
        'options': {kernel: len(own['options'][kernel]) for kernel in LAB_KERNELS},
        'options_differ': {kernel: sorted(set(own['options'][kernel]) ^ set(control['options'][kernel]))
                           for kernel in LAB_KERNELS},
        'refused': own['refused'],
        'control_changed': sorted(name for name in control if control[name] != before[name]),
    }


def collect(xnu: Path, config: str, clang: str, make: str, diagnostic: bool = False) -> dict:
    """What the real makefile and preprocessor say about one machine configuration."""
    env = {'PATH': os.environ.get('PATH', ''), 'LC_ALL': 'C'}
    with tempfile.TemporaryDirectory(prefix='t6000-config-') as name:
        work = Path(name).resolve()
        tree = prepare(xnu, work, env)
        selection = None
        if diagnostic:
            before = settings(make, tree, CONTROL, work, env)
            # No --include: the patch may touch only files that are inspected here.
            apply(DIAGNOSTIC_PATCH, work, env)
            control = settings(make, tree, CONTROL, work, env)
            selection = compare(settings(make, tree, config, work, env), control, before, config)
        own = make_variables(make, tree, config, work, env)
        donor = make_variables(make, tree, CONTROL, work, env)
        source = own if own['MACHINE_FLAGS'] else donor
        machine = own['MACHINE_FLAGS'] or borrowed(donor['MACHINE_FLAGS'], CONTROL, config)
        flags = [f for f in source['CFLAGS_ARM64'] + machine if f.startswith(('-D', '-U', '-mcpu='))]
        (work / 'assym.s').touch()  # generated structure offsets; no condition depends on them
        builtin = checked([clang, '-print-resource-dir'], work, env).strip() + '/include'
        base = [clang, '--target=arm64-apple-macos', '-E', '-nostdinc', '-DKERNEL', '-DKERNEL_PRIVATE',
                '-DXNU_KERNEL_PRIVATE', '-DMACH_KERNEL_PRIVATE', '-DDEVELOPMENT=1', *flags, f'-I{work}',
                *(f'-I{top / sub}' for sub in ('osfmk', 'pexpert', 'bsd', 'libkern', 'iokit', 'EXTERNAL_HEADERS')
                  for top in (tree, xnu)), '-isystem', builtin]
        probe = work / 'probe.c'
        probe.write_text('#include <pexpert/arm64/board_config.h>\n#include <arm64/proc_reg.h>\n'
                         + ''.join(f'probe_{n}={n}\n' for n in ('TCR_IPS_VALUE', 'TCR_IPS_SHIFT', *NUMBERS)))
        defined = set(re.findall(r'^#define (\w+)', checked([*base, '-dM', str(probe)], work, env), re.M))
        values = {k: number(v) for k, v in
                  re.findall(r'^probe_(\w+)=(.+)$', checked([*base, '-P', str(probe)], work, env), re.M)}
        errors = {}
        entry = ''
        for path in (START, CACHES):
            result = run([*base, '-P', '-x', 'assembler-with-cpp', '-DASSEMBLER', str(tree / path)], work, env)
            errors[path] = [line.replace(str(tree) + '/', '') for line in result.stderr.splitlines()
                            if 'error:' in line]
            if result.returncode and not errors[path]:
                raise ValidationError(f'clang failed on {path}: {result.stderr[-500:]}')
            if path == START:
                entry = result.stdout
        # -MG also lists active includes that were not found. Most of those are generated by the
        # build; PRIVATE_HEADER is in neither the tree nor its build.
        depends = run([*base, '-M', '-MG', str(tree / INTEGRITY)], work, env).stdout.split()
        if depends[:1] != ['amcc_rorgn.o:']:
            raise ValidationError(f'clang listed no includes of {INTEGRITY}')
        master = any((top / f'config/MASTER.arm64.{config.lower()}').is_file() for top in (tree, xnu))
    return {
        'supported': config in own['SUPPORTED_ARM64_MACHINE_CONFIGS'],
        'own_boards': board_macros(own['MACHINE_FLAGS']),
        'large_memory': '-DARM_LARGE_MEMORY=1' in own['LARGE_MEMORY_DEFINE'],
        'master': master,
        'flags_from': config if own['MACHINE_FLAGS'] else f'{CONTROL}, board macro replaced',
        'flags': machine,
        'boards': sorted(m for m in defined if BOARD_MACRO.fullmatch(m)),
        'ips': values['TCR_IPS_VALUE'] >> values['TCR_IPS_SHIFT'],
        **{name.lower(): values[name] for name in NUMBERS},
        'private_selectors': [m for m in PRIVATE if m in defined],
        'errors': errors,
        'private_header': PRIVATE_HEADER in depends,
        'el2_entry': bool(re.search(r'\bmsr\s+HCR_EL2\b', entry)),
        **({'selection': selection} if selection else {}),
    }


def evaluate(evidence: dict, facts: dict, config: str) -> dict:
    """Judge the evidence. No I/O, so tests can change any single fact."""
    checks = []

    def add(ident: str, ok: bool, found, needed: str, bad: str = 'BLOCKED') -> None:
        checks.append({'id': ident, 'status': 'MATCH' if ok else bad, 'found': found, 'needed': needed})

    macro = f'ARM64_BOARD_CONFIG_{config}'
    bits = IPS_BITS.get(evidence['ips'])
    end = int(facts['memory']['end_1gib'], 16)
    clusters = facts['cpus']['clusters']
    # machine_routines.c identifies a cluster by MPIDR Aff1 alone.
    affinity = [int(c['mpidr'], 16) >> 8 & 0xff for c in clusters]
    add('target.soc', facts['soc'] == 'apple,' + config.lower(), f"{config} for {facts['soc']}",
        'The configuration of this SoC')
    add('target.supported', evidence['supported'], evidence['supported'],
        f'{config} in SUPPORTED_ARM64_MACHINE_CONFIGS')
    add('target.flags', evidence['own_boards'] == [macro], evidence['own_boards'],
        f'MACHINE_FLAGS_ARM64_{config} that selects {macro} and no other board')
    add('target.geometry', evidence['large_memory'], evidence['large_memory'],
        f'{config} in the ARM_LARGE_MEMORY list, which also sets the link and collection addresses')
    add('target.master', evidence['master'], evidence['master'], f'config/MASTER.arm64.{config.lower()}')
    if selection := evidence.get('selection'):
        add('selection.layout', selection['layout'] == selection['control_layout'], selection['layout'],
            f'The link, collection and prelink addresses of {CONTROL}')
        add('selection.flags', not selection['flags_differ'], selection['flags_differ'],
            f'No compiler flag unlike {CONTROL} except the two that name the machine')
        add('selection.master-options', not any(selection['options_differ'].values()),
            {'count': selection['options'], 'differ': selection['options_differ']},
            f'The options doconf selects for {CONTROL}')
        add('selection.kernel-configs', not set(KERNEL_CONFIGS) - set(LAB_KERNELS) - set(selection['refused']),
            selection['refused'], 'CMakeLists.txt to refuse RELEASE and KASAN')
        add('selection.control', not selection['control_changed'], selection['control_changed'],
            f'{CONTROL} to be the same with and without the patch')
    add('board.section', evidence['boards'] == [macro], evidence['boards'], f'Only {macro}')
    add('board.physical-address', bits is not None and end <= 1 << bits, bits,
        f'TCR_IPS_VALUE wide enough for memory up to {end:#x}')
    add('board.cpu-count', facts['cpus']['count'] <= evidence['max_cpus'], evidence['max_cpus'],
        f"MAX_CPUS of at least {facts['cpus']['count']}")
    add('board.cpu-clusters', len(clusters) <= evidence['max_cpu_clusters'], evidence['max_cpu_clusters'],
        f'MAX_CPU_CLUSTERS of at least {len(clusters)}')
    add('board.cluster-ids', max(affinity) <= evidence['max_cpu_cluster_phy_id'] and len(set(affinity)) == len(affinity),
        evidence['max_cpu_cluster_phy_id'], f'MAX_CPU_CLUSTER_PHY_ID for distinct Aff1 values {sorted(affinity)}')
    add('board.private-selectors', not evidence['private_selectors'], evidence['private_selectors'],
        'None, as in the T8103 kernel: they select CTRR and PPL code the lab leaves out')
    add('source.private-header', not evidence['private_header'], evidence['private_header'],
        f'{INTEGRITY} not to include {PRIVATE_HEADER}, which the public source lacks')
    for ident, path in (('source.start', START), ('source.caches', CACHES)):
        add(ident, not evidence['errors'][path], evidence['errors'][path], f'{path} preprocesses without an error')
    add('source.el2-entry', evidence['el2_entry'], evidence['el2_entry'],
        'The EL2 entry code of start.s, if the loader enters there', bad='UNPROVEN')
    open_ = [c['id'] for c in checks if c['status'] != 'MATCH']
    return {'schema_version': 1, 'status': 'BLOCKED' if open_ else 'CONFIGURATION_MATCHES',
            'scope': 'Configuration files and preprocessing only; no kernel was built or booted',
            'config': config, 'board': facts['board'], 'flags': evidence['flags'],
            'flags_from': evidence['flags_from'],
            'diagnostic_patch': DIAGNOSTIC_PATCH if 'selection' in evidence else None,
            'open': open_, 'checks': checks}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    command = parser.add_subparsers(dest='command', required=True).add_parser('check')
    command.add_argument('--xnu', type=Path, required=True)
    command.add_argument('--config', choices=CONFIGS, default='T6000')
    command.add_argument('--diagnostic', action='store_true',
                         help='apply the opt-in T6000 selection patch to the temporary copy')
    command.add_argument('--facts', type=Path, default=FACTS)
    command.add_argument('--clang', default='clang')
    command.add_argument('--make', default='make')
    args = parser.parse_args(argv)
    try:
        facts = inventory.load(regular_file(args.facts))
        for tool in (args.clang, args.make, 'git', *(DIAGNOSTIC_TOOLS if args.diagnostic else ())):
            if not shutil.which(tool):
                raise ValidationError(f'{tool} not found')
        result = evaluate(collect(args.xnu.resolve(), args.config, args.clang, args.make, args.diagnostic),
                          facts, args.config)
    except (ValidationError, OSError, ValueError) as exc:
        print(json.dumps({'status': 'REJECTED', 'error': str(exc)}))
        return 1
    print(json.dumps(result, indent=2))
    return inventory.BLOCKED if result['status'] == 'BLOCKED' else 0


if __name__ == '__main__':
    sys.exit(main())
