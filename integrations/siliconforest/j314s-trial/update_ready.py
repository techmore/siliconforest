#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Read-only J314s check of a queued Aurora Stage 2 update and its recovery path.

Reads an already mounted ESP, installed Aurora updater files, and this boot's
device-tree properties. Nothing is mounted, written, rebooted, or contacted.
Exit 0 is consistent for review only. 77 is blocked. 1 is a bad input.
No result permits a boot, a trial, or a storage write.
"""
import argparse
import hashlib
import json
from pathlib import Path
import re
import stat
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
POLICY = ROOT / 'config/j314s.json'
BLOCKED = 77
LIVE = 'm1n1/boot.bin'
QUEUED = 'm1n1/boot.bin.next'
MARKER = 'aura-try'
AURA_TAG = re.compile(rb'##aura_ver##([A-Za-z0-9._+-]+)\x00')
RELEASE = re.compile(
    r'(?:aura[- v]?)?v?(\d+)\.(\d+)\.(\d+)(?:b(\d+))?(?:\.(\d+))?'
    r'(?:-(?:([0-9]+)-)?(g[0-9a-f]+))?(?:-dirty)?')
TRIAL_STAGE1 = (1, 0, 0, 0, 4, 0, 0)
MAX_IMAGE = 256 << 20
MAX_TEXT = 1 << 20


class Rejected(ValueError):
    pass


def require(ok, message):
    if not ok:
        raise Rejected(message)


def regular(path, maximum):
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= maximum:
        raise ValueError('invalid file type or length')
    with path.open('rb') as handle:
        data = handle.read(maximum + 1)
    if len(data) != info.st_size:
        raise ValueError('file changed during inspection')
    return data


def optional_regular(path, maximum):
    try:
        path.lstat()
    except FileNotFoundError:
        return None
    return regular(path, maximum)


def read_installed(path, maximum):
    """Read an installed helper or unit file, following a system symlink."""
    info = path.stat()
    if not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= maximum:
        raise ValueError('invalid installed file type or length')
    with path.open('rb') as handle:
        data = handle.read(maximum + 1)
    if len(data) != info.st_size:
        raise ValueError('installed file changed during inspection')
    return data


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def dt_text(path):
    data = optional_regular(path, 4096)
    if data is None:
        return None
    return data.split(b'\x00', 1)[0].decode('ascii', 'replace').strip() or None


def aura_version(image):
    match = AURA_TAG.search(image)
    return match.group(1).decode('ascii') if match else None


def aura_release(version):
    match = RELEASE.fullmatch(version or '')
    if not match:
        return None
    major, minor, patch = map(int, match.group(1, 2, 3))
    beta = match[4]
    count = int(match[6]) if match[6] is not None else 0
    return (major, minor, patch, 0 if beta is not None else 1,
            int(beta or 0), int(match[5] or 0), count)


def supports_trial(version):
    release = aura_release(version)
    return release is not None and release >= TRIAL_STAGE1


def snapshot(paths):
    recorded = {}
    for path in paths:
        try:
            info = path.lstat()
        except FileNotFoundError:
            recorded[str(path)] = None
            continue
        if not stat.S_ISREG(info.st_mode):
            recorded[str(path)] = ('other', info.st_mode, info.st_size)
            continue
        recorded[str(path)] = (info.st_size, sha256(regular(path, max(info.st_size, 1))))
    return recorded


def measure_next_stage(chosen):
    base = chosen / 'aurora,boot-security'
    if not base.is_dir():
        return None
    found = []
    for entry in sorted(base.glob('measurement@*')):
        stage = dt_text(entry / 'stage')
        component = dt_text(entry / 'component')
        digest = optional_regular(entry / 'sha256', 64)
        if stage == 'stage1' and component == 'next-stage' and digest and len(digest) == 32:
            found.append(digest.hex())
    return found[0] if len(found) == 1 else None


def inspect_policy():
    require(POLICY.is_file(), 'J314s policy is missing')
    policy = json.loads(POLICY.read_text())
    require(policy.get('schema_version') == 1, 'J314s policy schema is not 1')
    require(policy.get('execution_mode') == 'offline_only', 'J314s policy is not offline_only')
    safety = policy['safety']
    recovery = policy['attended_recovery']
    return {
        'internal_storage_writes': safety['internal_storage_writes'],
        'automatic_reboot': safety['automatic_reboot'],
        'preserve_boot_default': recovery['preserve_boot_default'],
        'unattended_retry': recovery['unattended_retry'],
        'destinations': list(recovery['destinations']),
        'recovery_verified': policy['roles']['target']['recovery_verified'],
    }


def package_bins(text):
    found = []
    for match in re.finditer(r'/nix/store/[A-Za-z0-9+._-]+/bin', text):
        found.append(Path(match.group(0)))
    return found


def helper_candidates(tools, units):
    install = tools / 'aurora-install-stage2'
    commit = tools / 'aurora-stage2-commit'
    stage2 = tools / 'aurora-stage2'
    extras = []
    unit = units / 'aurora-stage2-commit.service'
    if unit.is_file():
        extras.extend(package_bins(read_installed(unit, MAX_TEXT).decode('utf-8', 'replace')))
        match = re.search(r'^ExecStart=(\S+)', read_installed(unit, MAX_TEXT).decode('utf-8', 'replace'), re.M)
        if match:
            extras.append(Path(match.group(1)).parent)
    if install.is_file():
        extras.extend(package_bins(read_installed(install, MAX_TEXT).decode('utf-8', 'replace')))
    return install, commit, stage2, extras


def inspect_tools(tools, units):
    install, commit, stage2, extras = helper_candidates(tools, units)
    search_bins = [tools, *extras]
    if not commit.is_file():
        for folder in extras:
            candidate = folder / 'aurora-stage2-commit'
            if candidate.is_file():
                commit = candidate
                break
    if not stage2.is_file():
        for folder in search_bins:
            candidate = folder / 'aurora-stage2'
            if candidate.is_file():
                stage2 = candidate
                break
    result = {
        'install_stage2': install.is_file(),
        'stage2_commit_helper': commit.is_file(),
        'stage2_helper': stage2.is_file(),
        'install_arms_next_trial': False,
        'commit_target': None,
        'commit_leaves_armed_marker': False,
        'guard_returns_to_configured_stage2': False,
        'bootchain_spends_via_stage1': False,
    }
    if install.is_file():
        text = read_installed(install, MAX_TEXT).decode('utf-8', 'replace')
        result['install_arms_next_trial'] = (
            'arms <name>.next as a one-shot aura-try trial' in text and
            'aurora-stage2-commit makes' in text)
    if commit.is_file():
        text = read_installed(commit, MAX_TEXT).decode('utf-8', 'replace')
        match = re.search(r'^TARGET=\$esp/(\S+)$', text, re.M)
        result['commit_target'] = match.group(1) if match else None
        extras.extend(package_bins(text))
    search = []
    if stage2.is_file():
        search.append(stage2)
        resolved = stage2.resolve()
        search.append(resolved)
        extras.append(resolved.parent)
    for folder in extras:
        search.extend([
            folder / 'aurora-stage2',
            folder.parent / 'libexec/aurora/nixos_stage2.py',
            folder.parent / 'libexec/aurora/bootchain.py',
        ])
    seen = set()
    for path in search:
        try:
            resolved = path.resolve()
        except OSError:
            continue
        if resolved in seen or not resolved.is_file():
            continue
        seen.add(resolved)
        text = read_installed(resolved, 4 << 20).decode('utf-8', 'replace')
        if "if current[0] == 'spent' and not trial:" in text:
            result['commit_leaves_armed_marker'] = True
        if 'rebooting to the configured Stage 2' in text:
            result['guard_returns_to_configured_stage2'] = True
        if 'aura-try' in text and 'TRIAL_STAGE1' in text:
            result['bootchain_spends_via_stage1'] = True
        if result['commit_target'] is None:
            match = re.search(r'^TARGET=\$esp/(\S+)$', text, re.M)
            if match:
                result['commit_target'] = match.group(1)
    return result


def inspect_units(units):
    commit = units / 'aurora-stage2-commit.service'
    guard = units / 'aurora-stage2-guard.service'
    timer = units / 'aurora-stage2-guard.timer'
    result = {
        'commit_requires_marker': False,
        'guard_requires_trial': False,
        'guard_timer_minutes': None,
        'guard_returns_to_configured_stage2': False,
    }
    if commit.is_file():
        text = read_installed(commit, MAX_TEXT).decode('utf-8', 'replace')
        result['commit_requires_marker'] = 'ConditionPathExists=/boot/efi/aura-try' in text
    if guard.is_file():
        text = read_installed(guard, MAX_TEXT).decode('utf-8', 'replace')
        result['guard_requires_trial'] = 'ConditionPathExists=/proc/device-tree/chosen/aurora,trial' in text
        result['guard_returns_to_configured_stage2'] = 'configured Stage 2' in text
    if timer.is_file():
        text = read_installed(timer, MAX_TEXT).decode('utf-8', 'replace')
        match = re.search(r'^OnBootSec=(\d+)min$', text, re.M)
        result['guard_timer_minutes'] = int(match.group(1)) if match else None
        result['guard_requires_trial'] = result['guard_requires_trial'] or (
            'ConditionPathExists=/proc/device-tree/chosen/aurora,trial' in text)
    return result


def inspect_esp(esp):
    require(stat.S_ISDIR(esp.lstat().st_mode), 'ESP root is not a directory')
    live = regular(esp / LIVE, MAX_IMAGE)
    queued = optional_regular(esp / QUEUED, MAX_IMAGE)
    receipt_bytes = optional_regular(esp / (QUEUED + '.json'), 65536)
    marker = optional_regular(esp / MARKER, 4096)
    stage1 = optional_regular(esp / 'aurora/stage1.bin', MAX_IMAGE)
    receipt = None
    if receipt_bytes is not None:
        receipt = json.loads(receipt_bytes)
        require(isinstance(receipt, dict), 'update record is not an object')
    marker_state = 'absent'
    marker_path = None
    if marker is not None:
        if marker == f'armed\n{QUEUED}\n'.encode():
            marker_state, marker_path = 'armed', QUEUED
        elif marker == f'spent\n{QUEUED}\n'.encode():
            marker_state, marker_path = 'spent', QUEUED
        else:
            marker_state = 'other'
    digest = sha256(queued) if queued is not None else None
    matches_record = bool(
        receipt and digest and receipt.get('path') == QUEUED and receipt.get('sha256') == digest)
    factory_stage1 = False
    if stage1 is not None:
        offset = stage1.find(b'AURORA-S1-CFG01')
        if offset >= 0 and offset + 260 <= len(stage1):
            block = stage1[offset:offset + 260]
            factory_stage1 = block[24:64].split(b'\x00', 1)[0] == b'' and block[64:256].split(b'\x00', 1)[0] == b''
    return {
        'live_sha256': sha256(live),
        'live_aura_version': aura_version(live),
        'queued_present': queued is not None,
        'queued_sha256': digest,
        'queued_aura_version': aura_version(queued) if queued is not None else None,
        'queued_bytes': len(queued) if queued is not None else 0,
        'record_present': receipt is not None,
        'matches_update_record': matches_record,
        'marker': marker_state,
        'marker_path': marker_path,
        'esp_stage1_factory_unconfigured': factory_stage1,
        'esp_stage1_aura_version': aura_version(stage1) if stage1 is not None else None,
    }


def inspect_attempt(attempts, digest):
    if not digest:
        return {'present': False, 'matches': False, 'result': None}
    path = attempts / digest
    data = optional_regular(path, 65536)
    if data is None:
        return {'present': False, 'matches': False, 'result': None}
    record = json.loads(data)
    matches = (isinstance(record, dict) and record.get('path') == QUEUED and
               record.get('sha256') == digest)
    return {'present': True, 'matches': matches, 'result': record.get('result') if isinstance(record, dict) else None}


def inspect_chosen(chosen):
    compatible = None
    if (chosen.parent / 'compatible').exists():
        compatible = dt_text(chosen.parent / 'compatible')
    return {
        'board': compatible,
        'stage1_version': dt_text(chosen / 'aurora,aura-stage1-version') or
                          dt_text(chosen / 'asahi,m1n1-stage1-version'),
        'stage2_version': dt_text(chosen / 'aurora,aura-stage2-version') or
                          dt_text(chosen / 'asahi,m1n1-stage2-version'),
        'trial': dt_text(chosen / 'aurora,trial'),
        'next_stage_sha256': measure_next_stage(chosen),
    }


def item(ident, status, detail):
    return {'id': ident, 'status': status, 'detail': detail}


def assess(esp, chosen, tools, units, attempts):
    watched = [
        esp / MARKER, esp / LIVE, esp / QUEUED, esp / (QUEUED + '.json'),
        esp / 'aurora/stage1.bin',
    ]
    before = snapshot(watched)
    policy = inspect_policy()
    image = inspect_esp(esp)
    boot = inspect_chosen(chosen)
    helper = inspect_tools(tools, units)
    unit = inspect_units(units)
    attempt = inspect_attempt(attempts, image['queued_sha256'])
    after = snapshot(watched)
    require(before == after, 'boot files changed during inspection')

    loaded_live = boot['next_stage_sha256'] == image['live_sha256']
    this_boot_trial = boot['trial'] == QUEUED
    consumer = None
    if image['marker'] == 'armed' and image['marker_path'] == QUEUED and supports_trial(boot['stage1_version']):
        consumer = 'enrolled-aura-stage1-aura-try'
    elif image['marker'] == 'spent' and this_boot_trial:
        consumer = 'trial-already-taken-this-boot'
    elif image['queued_present'] and image['marker'] == 'absent':
        consumer = 'none-until-marker-armed'

    findings = [
        item('queue.armed-next',
             'MATCH' if image['marker'] == 'armed' and image['marker_path'] == QUEUED else 'MISSING',
             'ESP aura-try is armed for m1n1/boot.bin.next' if image['marker'] == 'armed' else
             f'marker is {image["marker"]}'),
        item('queue.digest',
             'MATCH' if image['matches_update_record'] and attempt['matches'] else 'MISMATCH',
             'queued image matches the ESP record and the updater attempt'),
        item('consumer.stage1',
             'MATCH' if consumer == 'enrolled-aura-stage1-aura-try' else 'UNKNOWN',
             'enrolled Aura Stage 1 takes aura-try on the next boot and loads m1n1/boot.bin.next'),
        item('consumer.live-image',
             'MATCH' if loaded_live else 'UNKNOWN',
             'Current boot measurement matches m1n1/boot.bin' if loaded_live else
             'Could not confirm that this boot loaded m1n1/boot.bin'),
        item('consumer.commit',
             'MATCH' if helper['commit_target'] == LIVE and helper['commit_leaves_armed_marker'] else 'UNKNOWN',
             'aurora-stage2-commit publishes the candidate only after a spent trial boot'),
        item('recovery.configured-stage2',
             'MATCH' if helper['guard_returns_to_configured_stage2'] or unit['guard_returns_to_configured_stage2']
             else 'UNKNOWN',
             'a failed or uncommitted trial returns to the configured Stage 2, which is the live boot.bin'),
        item('recovery.picker',
             'UNKNOWN',
             'automatic trial recovery returns to the configured Stage 2, not independently to the boot picker'),
        item('recovery.verified',
             'MISSING' if not policy['recovery_verified'] else 'MATCH',
             'J314s recovery to the existing boot picker or macOS is unverified'),
        item('policy.writes',
             'WRITES',
             'taking the trial spends aura-try; a successful commit replaces boot.bin'),
        item('policy.reboot',
             'REBOOTS',
             'trial fallback and the twelve-minute guard reboot without a person'),
    ]
    if policy['internal_storage_writes'] or policy['automatic_reboot'] or policy['unattended_retry']:
        raise Rejected('J314s safety flags were relaxed')
    if not policy['preserve_boot_default']:
        raise Rejected('J314s attended recovery flags were relaxed')

    open_ids = [entry['id'] for entry in findings if entry['status'] in
                {'MISMATCH', 'UNKNOWN', 'MISSING', 'WRITES', 'REBOOTS'}]
    return {
        'schema_version': 1,
        'target': 'j314s-t6000',
        'status': 'BLOCKED' if open_ids else 'CONSISTENT_FOR_REVIEW',
        'open': open_ids,
        'execution_permitted': False,
        'hardware_boot_observed': False,
        'queued_image_consumed': False,
        'consumer': {
            'next_boot': consumer,
            'enrolled_stage1_version': boot['stage1_version'],
            'stage1_supports_trial': supports_trial(boot['stage1_version']),
            'configured_path': LIVE,
            'queued_path': QUEUED,
            'linux_commit': 'aurora-stage2-commit',
            'this_boot_is_trial': this_boot_trial,
            'this_boot_loaded_live_image': loaded_live,
        },
        'recovery': {
            'trial_fail_returns_to': 'configured-stage2',
            'guard_returns_to': 'configured-stage2',
            'automatic_picker_return': False,
            'usable_picker_return': False,
            'attended_destinations': policy['destinations'],
            'recovery_verified': policy['recovery_verified'],
        },
        'esp': image,
        'attempt': attempt,
        'tools': helper,
        'units': unit,
        'findings': findings,
        'limits': [
            'File hashes, installed helpers and this boot\'s measurements are not a trial boot.',
            'ESP copies of Stage 1 can be factory images; the enrolled loader is the consumer.',
            'A matching digest does not establish trust, bootability, or a picker return.',
        ],
    }


def default_tools():
    path = Path('/run/current-system/sw/bin')
    return path if path.is_dir() else Path('/usr/bin')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('command', nargs='?', default='check', choices=('check',))
    parser.add_argument('--esp', type=Path, default=Path('/boot/efi'))
    parser.add_argument('--chosen', type=Path, default=Path('/proc/device-tree/chosen'))
    parser.add_argument('--tools', type=Path, default=None)
    parser.add_argument('--units', type=Path, default=Path('/etc/systemd/system'))
    parser.add_argument('--attempts', type=Path, default=Path('/var/lib/aurora-stage2/attempts'))
    args = parser.parse_args(argv)
    try:
        result = assess(args.esp, args.chosen, args.tools or default_tools(), args.units, args.attempts)
    except (Rejected, OSError, ValueError, KeyError, json.JSONDecodeError) as error:
        print(json.dumps({'status': 'UNREADABLE', 'error': str(error), 'execution_permitted': False}))
        return 1
    print(json.dumps(result, indent=2))
    return BLOCKED if result['status'] == 'BLOCKED' else 0


if __name__ == '__main__':
    sys.exit(main())
