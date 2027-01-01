#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Read-only J314s firmware eligibility for a signed stage-two trial.

Matches the live Aurora chosen ESP partition UUID to the mounted FAT
partition using local system metadata, then checks enrolled Stage 1 trial
support and the recorded boot-security policy. Unknown facts are denied.
Weaker policies are denied. Nothing is mounted, written, rebooted, or
contacted, and boot policy is not changed.

inspect_firmware(esp) returns {'eligible': bool, 'reasons': [str, ...]}
with no private identifiers.
"""
from __future__ import annotations

import json
from pathlib import Path
import re
import stat

ROOT = Path(__file__).resolve().parents[1]
POLICY = ROOT / 'config/j314s.json'
TREE = Path('/proc/device-tree')
CHOSEN = TREE / 'chosen'
MOUNTINFO = Path('/proc/self/mountinfo')
SYS_DEV_BLOCK = Path('/sys/dev/block')
SYS_CLASS_BLOCK = Path('/sys/class/block')

UUID = re.compile(
    r'^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$')
RELEASE = re.compile(
    r'(?:aura[- v]?)?v?(\d+)\.(\d+)\.(\d+)(?:b(\d+))?(?:\.(\d+))?'
    r'(?:-(?:([0-9]+)-)?(g[0-9a-f]+))?(?:-dirty)?')
TRIAL_STAGE1 = (1, 0, 0, 0, 4, 0, 0)
MIN_SECURITY_VERSION = 7
FAT_TYPES = frozenset(('vfat', 'msdos', 'fat', 'fat32'))
KNOWN_POLICIES = frozenset(('off', 'audit', 'enforce'))
KNOWN_STATES = frozenset(('verified', 'partial', 'unverified'))
KNOWN_FLAVOURS = frozenset(('dev', 'secure'))
KNOWN_VERDICTS = frozenset((
    'verified', 'test-key', 'unsigned', 'measured',
    'bad-signature', 'unknown-key', 'rollback', 'bad-format',
))
PRIVATE = re.compile(
    r'(?i)(?:[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}'
    r'|[0-9a-f]{16,}|/dev/\S+)')


def _public(reason):
    text = PRIVATE.sub('<redacted>', str(reason))
    return text


def _result(reasons):
    cleaned = []
    seen = set()
    for reason in reasons:
        item = _public(reason)
        if item and item not in seen:
            seen.add(item)
            cleaned.append(item)
    return {'eligible': not cleaned, 'reasons': cleaned}


def _read_bytes(path, maximum):
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_size > maximum:
        raise ValueError('unreadable metadata')
    with path.open('rb') as handle:
        data = handle.read(maximum + 1)
    if len(data) != info.st_size:
        raise ValueError('metadata changed during inspection')
    return data


def _dt_text(path):
    try:
        data = _read_bytes(path, 4096)
    except FileNotFoundError:
        return None
    text = data.split(b'\x00', 1)[0].decode('ascii', 'strict').strip()
    return text or None


def _dt_u32(path):
    try:
        data = _read_bytes(path, 4)
    except FileNotFoundError:
        return None
    if len(data) != 4:
        raise ValueError('invalid integer metadata')
    return int.from_bytes(data, 'big')


def _compatible():
    try:
        data = _read_bytes(TREE / 'compatible', 4096)
    except FileNotFoundError:
        return []
    return [part.decode('ascii', 'strict') for part in data.split(b'\x00') if part]


def _unescape_mount(value):
    return (value.replace('\\040', ' ').replace('\\011', '\t')
            .replace('\\012', '\n').replace('\\134', '\\'))


def _mounts():
    rows = []
    text = MOUNTINFO.read_text(encoding='utf-8', errors='strict')
    for line in text.splitlines():
        parts = line.split()
        if len(parts) < 10 or '-' not in parts:
            raise ValueError('unreadable mount metadata')
        sep = parts.index('-')
        if sep + 2 >= len(parts):
            raise ValueError('unreadable mount metadata')
        rows.append({
            'major_minor': parts[2],
            'mountpoint': Path(_unescape_mount(parts[4])),
            'fstype': parts[sep + 1],
            'source': _unescape_mount(parts[sep + 2]),
        })
    return rows


def _partuuid(major_minor, source):
    candidates = [SYS_DEV_BLOCK / major_minor / 'uevent']
    name = Path(source).name
    if name and name not in ('.', '..'):
        candidates.append(SYS_CLASS_BLOCK / name / 'uevent')
    for path in candidates:
        try:
            text = path.read_text(encoding='utf-8', errors='strict')
        except FileNotFoundError:
            continue
        found = None
        for line in text.splitlines():
            if line.startswith('PARTUUID='):
                found = line.split('=', 1)[1].strip()
        if found:
            return found
    return None


def _aura_release(version):
    match = RELEASE.fullmatch(version or '')
    if not match:
        return None
    major, minor, patch = map(int, match.group(1, 2, 3))
    beta = match[4]
    count = int(match[6]) if match[6] is not None else 0
    return (major, minor, patch, 0 if beta is not None else 1,
            int(beta or 0), int(match[5] or 0), count)


def _supports_trial(version):
    release = _aura_release(version)
    return release is not None and release >= TRIAL_STAGE1


def _inspect_policy(reasons):
    try:
        policy = json.loads(POLICY.read_text(encoding='utf-8'))
    except (OSError, json.JSONDecodeError, UnicodeError):
        reasons.append('J314s policy is unreadable')
        return
    if not isinstance(policy, dict) or policy.get('schema_version') != 1:
        reasons.append('J314s policy schema is unknown')
        return
    safety = policy.get('safety')
    if not isinstance(safety, dict):
        reasons.append('J314s safety policy is unknown')
        return
    if safety.get('boot_policy_changes') is not False:
        reasons.append('J314s policy would allow boot-policy changes')
    if policy.get('execution_mode') != 'offline_only':
        reasons.append('J314s execution mode is unknown or relaxed')
    target = (policy.get('roles') or {}).get('target') or {}
    if target.get('board_id') != 'J314sAP' or target.get('soc_id') != 'T6000':
        reasons.append('J314s target identity is unknown')


def _inspect_board(reasons):
    compatible = _compatible()
    if not compatible:
        reasons.append('live board identity is unknown')
        return
    if 'apple,j314s' not in compatible or 'apple,t6000' not in compatible:
        reasons.append('live board is not J314s/T6000')


def _inspect_esp(esp, reasons):
    try:
        info = esp.lstat()
    except FileNotFoundError:
        reasons.append('ESP path is missing')
        return None
    if stat.S_ISLNK(info.st_mode) or not stat.S_ISDIR(info.st_mode):
        reasons.append('ESP path is not a directory')
        return None
    try:
        resolved = esp.resolve(strict=True)
    except OSError:
        reasons.append('ESP path is unreadable')
        return None

    chosen = _dt_text(CHOSEN / 'aurora,efi-system-partition')
    if chosen is None:
        reasons.append('Aurora chosen ESP partition is unknown')
        return None
    if not UUID.fullmatch(chosen):
        reasons.append('Aurora chosen ESP partition is malformed')
        return None
    legacy = _dt_text(CHOSEN / 'asahi,efi-system-partition')
    if legacy is not None:
        if not UUID.fullmatch(legacy):
            reasons.append('legacy chosen ESP partition is malformed')
        elif legacy.lower() != chosen.lower():
            reasons.append('chosen ESP partition records disagree')

    try:
        matches = [row for row in _mounts() if row['mountpoint'].resolve() == resolved]
    except (OSError, ValueError, UnicodeError):
        reasons.append('mount metadata is unreadable')
        return None
    if len(matches) != 1:
        reasons.append('ESP is not a unique mounted filesystem')
        return None
    mount = matches[0]
    if mount['fstype'] not in FAT_TYPES:
        reasons.append('mounted ESP is not FAT')
        return None
    partuuid = _partuuid(mount['major_minor'], mount['source'])
    if partuuid is None:
        reasons.append('mounted FAT partition UUID is unknown')
        return None
    if not UUID.fullmatch(partuuid):
        reasons.append('mounted FAT partition UUID is malformed')
        return None
    if partuuid.lower() != chosen.lower():
        reasons.append('mounted FAT partition does not match the Aurora chosen ESP')
    return chosen


def _inspect_stage1(reasons):
    version = _dt_text(CHOSEN / 'aurora,aura-stage1-version')
    if version is None:
        reasons.append('enrolled Stage 1 version is unknown')
        return
    if _aura_release(version) is None:
        reasons.append('enrolled Stage 1 version is unknown')
        return
    if not _supports_trial(version):
        reasons.append('enrolled Stage 1 does not support a one-time trial')
    legacy = _dt_text(CHOSEN / 'asahi,m1n1-stage1-version')
    if legacy is not None and legacy != version:
        reasons.append('enrolled Stage 1 version records disagree')


def _measurements(base):
    found = []
    try:
        entries = sorted(base.iterdir(), key=lambda path: path.name)
    except OSError:
        return None
    for entry in entries:
        if not entry.name.startswith('measurement@'):
            continue
        try:
            if not stat.S_ISDIR(entry.lstat().st_mode):
                return None
        except OSError:
            return None
        found.append({
            'stage': _dt_text(entry / 'stage'),
            'policy': _dt_text(entry / 'policy'),
            'component': _dt_text(entry / 'component'),
            'verdict': _dt_text(entry / 'verdict'),
            'security_version': _dt_u32(entry / 'security-version'),
        })
    return found


def _inspect_security(reasons):
    base = CHOSEN / 'aurora,boot-security'
    try:
        info = base.lstat()
    except FileNotFoundError:
        reasons.append('boot-security record is unknown')
        return
    if not stat.S_ISDIR(info.st_mode):
        reasons.append('boot-security record is unknown')
        return
    compatible = _dt_text(base / 'compatible')
    policy = _dt_text(base / 'policy')
    state = _dt_text(base / 'state')
    flavour = _dt_text(base / 'flavour')
    stage1_flavour = _dt_text(base / 'stage1-flavour')
    if compatible != 'aurora,boot-security-v1':
        reasons.append('boot-security record format is unknown')
    if policy is None or policy not in KNOWN_POLICIES:
        reasons.append('boot-security policy is unknown')
    elif policy != 'enforce':
        reasons.append('boot-security policy is weaker than enforce')
    if state is None or state not in KNOWN_STATES:
        reasons.append('boot-security state is unknown')
    elif state != 'verified':
        reasons.append('boot-security state is weaker than verified')
    if flavour is None or flavour not in KNOWN_FLAVOURS:
        reasons.append('boot-security flavour is unknown')
    if stage1_flavour is None or stage1_flavour not in KNOWN_FLAVOURS:
        reasons.append('Stage 1 flavour is unknown')
    measurements = _measurements(base)
    if measurements is None:
        reasons.append('boot-security measurements are unknown')
        return
    next_stage = [item for item in measurements
                  if item['stage'] == 'stage1' and item['component'] == 'next-stage']
    if len(next_stage) != 1:
        reasons.append('Stage 1 next-stage measurement is unknown')
        return
    item = next_stage[0]
    if item['policy'] is None or item['policy'] not in KNOWN_POLICIES:
        reasons.append('Stage 1 measurement policy is unknown')
    elif item['policy'] != 'enforce':
        reasons.append('Stage 1 measurement policy is weaker than enforce')
    elif policy in KNOWN_POLICIES and item['policy'] != policy and policy == 'enforce':
        reasons.append('Stage 1 measurement policy does not match the recorded policy')
    verdict = item['verdict']
    if verdict is None or verdict not in KNOWN_VERDICTS:
        reasons.append('Stage 1 next-stage verdict is unknown')
    elif verdict != 'verified':
        reasons.append('Stage 1 next-stage image is not verified')
    version = item['security_version']
    if version is None:
        reasons.append('Stage 1 next-stage security version is unknown')
    elif version < MIN_SECURITY_VERSION:
        reasons.append('Stage 1 next-stage security version is below the signed floor')


def inspect_destination(esp: Path) -> dict:
    """Identify the existing mount for inactive file operations only."""
    reasons = []
    try:
        _inspect_policy(reasons)
        _inspect_board(reasons)
        _inspect_esp(Path(esp), reasons)
        _inspect_stage1(reasons)
    except (OSError, ValueError, UnicodeError):
        reasons.append('firmware metadata is unreadable or unknown')
    return _result(reasons)


def inspect_firmware(esp: Path, *, candidate_key_id=None) -> dict:
    """Return signed stage-two trial eligibility from local read-only metadata."""
    reasons = inspect_destination(esp)['reasons']
    try:
        _inspect_security(reasons)
        if candidate_key_id is not None:
            base = CHOSEN / 'aurora,boot-security'
            matches = [entry for entry in base.glob('measurement@*')
                       if _dt_text(entry / 'stage') == 'stage1'
                       and _dt_text(entry / 'component') == 'next-stage']
            if (len(matches) != 1 or len(candidate_key_id) != 8 or
                    not (matches[0] / 'key-id').is_file() or
                    _read_bytes(matches[0] / 'key-id', 8) != candidate_key_id):
                reasons.append('No matching measured signing key for this candidate')
    except (OSError, ValueError, UnicodeError, json.JSONDecodeError):
        reasons.append('firmware metadata is unreadable or unknown')
    return _result(reasons)


def main(argv=None):
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('esp', nargs='?', type=Path, default=Path('/boot/efi'))
    args = parser.parse_args(argv)
    result = inspect_firmware(args.esp)
    print(json.dumps(result, indent=2))
    return 0 if result['eligible'] else 77


if __name__ == '__main__':
    raise SystemExit(main())
