# SPDX-License-Identifier: MIT
"""Offline J314s recovery prerequisite: Aura watchdog bring-up on Aurora trees.

Public restore trees keep the watchdog registers and blank wdt-version. Aura's
wdt_arm refuses a version it does not know, and wdt_disable leaves the secondary
watchdog alone unless the version is 2 or 3. This command packs those trees, runs
the existing recovery tree checks, and executes Aura's own wdt.c against the
packed bytes. It contacts no device and permits no boot.
"""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path[:0] = [str(HERE), str(ROOT), str(HERE.parent / 'm1-native-boot/b1'),
                str(HERE.parent / 'j314s-adt-transfer'), str(HERE.parent / 'j314s-aic'),
                str(HERE.parent / 't6000-stage')]
import aurora
import gates
import recovery_check as check
from test_aurora_adt import HASHES
from test_b1 import adt_build, adt_parse

RESTORE = ('13.5', '26.6.2', '27.2', '27.3')
AURA_PIN = '11f47bfdc777da4dbbc44524ffe83883099c4c5e'
WDT_SHA = 'a8016547d5bb41c82e794a26cc7dc5743227e9569c1050eb605207235717dc4d'
WDT_PHYS, SECONDARY_PHYS = 0x2922B0000, 0x2922B802C
OTHER = ('t6000-j316s', 't6001-j314c', 't8103-j293', 't8103-j313', 't6020-j414s')


def require(ok, message):
    if not ok:
        raise check.ValidationError(message)


def collection():
    path = os.getenv('SF_ADT_COLLECTION')
    require(path, 'set SF_ADT_COLLECTION to the Aurora checkout')
    return Path(path).resolve()


def aura_src():
    path = os.getenv('SF_AURA')
    require(path, 'set SF_AURA to the Aura checkout')
    return Path(path).resolve()


def packed(collection_dir, version, name):
    data = (collection_dir / 'extracted' / version / f'{name}.txt').read_bytes()
    if name == 't6000-j314s':
        require(hashlib.sha256(data).hexdigest() == HASHES[version], f'unknown tree: {version}/{name}')
    return adt_build(aurora.parse(data.decode()))


def statuses(items):
    return {item['id']: item['status'] for item in items}


def compile_wdt(aura):
    source = aura / 'src/wdt.c'
    require(source.is_file(), 'Aura wdt.c is missing')
    require(hashlib.sha256(source.read_bytes()).hexdigest() == WDT_SHA, 'Aura wdt.c is not the reviewed source')
    compiler = os.getenv('CC') or shutil.which('cc') or shutil.which('clang')
    require(compiler, 'no C compiler')
    tmp = tempfile.TemporaryDirectory()
    binary = Path(tmp.name) / 'wdt_host'
    subprocess.run([compiler, '-O2', '-Wall', '-Werror', '-I', str(aura / 'src'),
                    str(HERE / 'wdt_host.c'), '-o', str(binary)], check=True)
    return tmp, binary


def run_wdt(binary, blob):
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / 'tree.adt'
        path.write_bytes(blob)
        out = subprocess.check_output([str(binary), str(path)], text=True, timeout=10)
    got = dict(line.split() for line in out.splitlines())
    return {
        'version': int(got['version']),
        'primary': int(got['primary'], 16),
        'secondary': int(got['secondary'], 16),
        'disable_ctl': int(got['disable_ctl'], 16),
        'disable_secondary': int(got['disable_secondary'], 16),
        'arm': int(got['arm']),
        'arm_ctl': int(got['arm_ctl'], 16),
        'arm_alarm': int(got['arm_alarm']),
    }


def with_version(blob, version):
    tree, end = adt_parse(blob)
    require(end <= len(blob) and not any(blob[end:]), 'packed tree is truncated')
    wdt = tree.find('/arm-io/wdt')
    require(wdt is not None, 'packed tree has no watchdog')
    wdt.set('wdt-version', int(version).to_bytes(4, 'little'))
    return adt_build(tree)


def public_tree(binary, collection_dir, version):
    blob = packed(collection_dir, version, 't6000-j314s')
    facts = statuses(check.check_tree(blob))
    require(facts['tree.watchdog'] == 'MATCH' and facts['tree.usb0'] == 'MATCH' and
            facts['tree.usb1'] == 'MATCH' and facts['tree.uart0'] == 'MATCH',
            f'{version} is missing a recovery node')
    require(facts['tree.watchdog-version'] == 'UNKNOWN', f'{version} no longer blanks wdt-version')
    ran = run_wdt(binary, blob)
    require(ran['primary'] == WDT_PHYS and ran['secondary'] == SECONDARY_PHYS,
            f'{version} translated the watchdog away from the J314s addresses')
    require(ran['version'] == 0, f'{version} public wdt-version is not the blanked zero')
    require(ran['disable_ctl'] == 0, f'{version} did not disable the primary watchdog')
    require(ran['disable_secondary'] == 0xffffffff, f'{version} cleared the secondary watchdog without a version')
    require(ran['arm'] == -1 and ran['arm_ctl'] == 0, f'{version} armed a watchdog Aura does not know')
    return {'id': f'prerequisite.tree-{version}', 'status': 'MATCH',
            'detail': 'registers match; wdt-version is blank; Aura refuses to arm',
            'watchdog': ran, 'tree': facts}


def synthetic(binary, blob, version, arm, secondary_cleared):
    ran = run_wdt(binary, with_version(blob, version))
    require(ran['version'] == version, 'synthetic version was not written')
    require(ran['disable_ctl'] == 0, 'primary watchdog stayed enabled')
    if secondary_cleared:
        require(ran['disable_secondary'] == 0, f'version {version} left the secondary watchdog running')
    else:
        require(ran['disable_secondary'] == 0xffffffff, f'version {version} cleared the secondary watchdog')
    if arm:
        require(ran['arm'] == 0 and ran['arm_ctl'] == 4 and ran['arm_alarm'] == 60,
                f'version {version} did not arm the 60 s primary watchdog')
    else:
        require(ran['arm'] == -1, f'version {version} armed the watchdog')
    return ran


def run():
    trees = collection()
    aura = aura_src()
    tmp, binary = compile_wdt(aura)
    try:
        public = [public_tree(binary, trees, version) for version in RESTORE]
        sample = packed(trees, '13.5', 't6000-j314s')
        controls = {
            'version-2': synthetic(binary, sample, 2, True, True),
            'version-3': synthetic(binary, sample, 3, False, True),
            'version-1': synthetic(binary, sample, 1, False, False),
        }
        rejected = []
        for name in OTHER:
            try:
                check.check_tree(packed(trees, '13.5', name))
            except check.ValidationError as error:
                rejected.append({'id': f'prerequisite.reject-{name}', 'status': 'REJECTED', 'detail': str(error)})
            else:
                raise check.ValidationError(f'{name} was accepted as a J314s tree')
    finally:
        tmp.cleanup()
    sections = {
        'prerequisite': public + rejected + [
            {'id': 'prerequisite.watchdog-version', 'status': 'UNKNOWN',
             'detail': 'Aurora public trees blank wdt-version; Aura cannot arm or clear the secondary watchdog'},
            {'id': 'prerequisite.synthetic-version-2', 'status': 'NOTE',
             'detail': 'A packed copy with version 2 arms; that value is not in the public trees'},
        ],
        'gates': gates.run(),
        'tree': check.absent('tree', 'the packed Apple tree of this machine'),
        'evidence': check.absent('evidence', 'recorded reset cycles of this machine'),
    }
    result = check.report(sections)
    result['aura'] = AURA_PIN
    result['wdt_c'] = WDT_SHA
    result['controls'] = {name: {k: v for k, v in ran.items()} for name, ran in controls.items()}
    result['limits'] = result['limits'] + [
        'Public Aurora trees are not a capture of this machine.',
        'A refused Aura arm is a recovery prerequisite, not a hardware watchdog observation.',
        'Synthetic version writes are host-only controls and are not restore-tree facts.',
    ]
    return result


def main(argv=None):
    try:
        result = run()
    except (check.ValidationError, gates.ControlFailed, OSError, ValueError, subprocess.CalledProcessError) as error:
        print(json.dumps({'status': 'REJECTED', 'error': str(error), 'execution_permitted': False}))
        return 1
    print(json.dumps(result, indent=2))
    return check.BLOCKED if result['status'] == 'BLOCKED' else 0


if __name__ == '__main__':
    sys.exit(main())
