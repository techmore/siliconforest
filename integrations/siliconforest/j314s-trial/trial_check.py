#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Offline J314s check of Aura Stage 1's one-time aura-try trial.

Reads the pinned Aura sources and the J314s policy, then models the marker and
fallback path in memory. Nothing is mounted, written to a disk, or contacted.
Exit 0 is consistent for review only. 77 is blocked. 1 is a bad input.
No result permits a boot or a storage write.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
BLOCKED = 77
AURA_PIN = '11f47bfdc777da4dbbc44524ffe83883099c4c5e'
DEFAULT_AURA = ROOT.parents[1] / 'aurora-installer/aura'
SECTOR = 4096
ARMED = b'armed\n'
SPENT = b'spent\n'
MARKER = 'aura-try'
HASHES = {
    'rust/src/trial.rs': 'b7bf36eb6a12877f86752014eba07d3b08203aae1fed72da6e2e67f03c0a0cc3',
    'rust/src/chainload.rs': '5fde9512829b44186def585f856a1b8db1a446fa2056b8885b8b26e9ec3240f3',
    'src/chainload.c': 'e43f23d4fc41ba74cdaa9d92deb101e49c669a72e5dec27245e3f22b4afbf69e',
    'src/proxy_fallback.c': '3c6ce6a25927438567116a0fdb2ef59e881138e7d32156df3b89dab24695dea6',
    'src/proxy_fallback.h': '4f8007d45b269fc7029a5912ff24b8ef55ac054bae8f87c76d6b825c246c6e4b',
    'src/wdt.c': 'a8016547d5bb41c82e794a26cc7dc5743227e9569c1050eb605207235717dc4d',
    'src/wdt.h': '562c824ee6797c6e3d3c989c8bb85da0cbbbca1da38e6b0c6f9aa3fc595c6a4e',
    'src/main.c': '91195eca9b344fd7ca0743a28f3fac84e332da315ffed6ecdd41d6b7f459c6e8',
    'src/boot_options.c': '8a7820173bb2cc33d24368ad0ba52c4f45f420628d5955c33a4531cd5cf62a45',
    'src/nvme.c': 'b7c5e036a88d8726574af88e90ab8d8eb2009959467a0fe9562289ac47ef50df',
    'src/nvme.h': '4c52fa88da70893390f304f0da524d815cbdaf60d1cd56dbfe50dae87c641896',
    'src/kboot.c': 'a6c3f6387d45a2564093cc666331a14adf55d062218a23b07400f71975255e90',
    'tools/esp-macos/arm_trial.sh': '18bc0a1a6c073b05141a572f4958f6b6c20310ce4ffc9821c4f8a902bd243747',
}
READER = ROOT / 'integrations/siliconforest/t6000-stage/adapt_reader.py'
READER_SHA = '7e208953350be31c6b2fe5e760ea417d3ed35ce7b23938fd7ea399abae8e1322'
POLICY = ROOT / 'config/j314s.json'
OPEN = {'MISMATCH', 'UNKNOWN', 'MISSING', 'REFUSES', 'WRITES', 'REBOOTS'}


class Rejected(ValueError):
    pass


def require(ok, message):
    if not ok:
        raise Rejected(message)


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def aura_root():
    path = Path(os.getenv('SF_AURA') or DEFAULT_AURA).resolve()
    require(path.is_dir(), 'Aura checkout is missing')
    return path


def read_text(path):
    require(path.is_file(), f'missing {path.name}')
    return path.read_text()


def snippet(source, text, label):
    require(text in source, f'{label} is missing {text!r}')


def define_int(source, name):
    for line in source.splitlines():
        parts = line.split()
        if len(parts) >= 3 and parts[0] == '#define' and parts[1] == name:
            return int(parts[2])
    raise Rejected(f'{name} is missing')


def valid_fat_path(path):
    if not path or any(not (0x20 <= ord(ch) < 0x7f) or ch in ';\\' for ch in path):
        return False
    return all(part and part not in ('.', '..') for part in path.split('/'))


def armed_path(contents):
    if not contents.startswith(ARMED):
        return None
    rest = contents[len(ARMED):]
    end = rest.find(b'\n')
    if end < 0:
        return None
    try:
        return rest[:end].decode('utf-8')
    except UnicodeDecodeError:
        return None


class MemoryEsp:
    """In-memory stand-in for the one ESP block that holds an aura-try marker."""

    def __init__(self, marker, lba=2):
        self.blocks = {i: bytearray(b'\x5a' * SECTOR) for i in range(4)}
        self.blocks[lba][:len(marker)] = marker
        self.lba = lba
        self.writes = []
        self.flushes = 0

    def contents(self):
        return bytes(self.blocks[self.lba]).split(b'\x5a', 1)[0]

    def spend(self, contents):
        if len(contents) > SECTOR or not contents.startswith(ARMED):
            return False
        block = self.blocks[self.lba]
        if bytes(block[:len(contents)]) != contents:
            return False
        block[:len(SPENT)] = SPENT
        self.writes.append(self.lba)
        self.flushes += 1
        return bytes(block[:len(contents)]) == SPENT + contents[len(ARMED):]


def take_trial(esp, already_trial=False):
    if already_trial:
        return None
    contents = esp.contents()
    path = armed_path(contents)
    if path is None or not valid_fat_path(path):
        return None
    if not esp.spend(contents):
        return None
    return path


def inspect_aura(aura):
    files = {}
    for rel, digest in HASHES.items():
        path = aura / rel
        require(path.is_file(), f'Aura {rel} is missing')
        got = sha256(path)
        require(got == digest, f'Aura {rel} is not the pinned source')
        files[rel] = got
    trial = read_text(aura / 'rust/src/trial.rs')
    chain_rs = read_text(aura / 'rust/src/chainload.rs')
    chain_c = read_text(aura / 'src/chainload.c')
    fallback = read_text(aura / 'src/proxy_fallback.c')
    fallback_h = read_text(aura / 'src/proxy_fallback.h')
    wdt_h = read_text(aura / 'src/wdt.h')
    wdt_c = read_text(aura / 'src/wdt.c')
    main = read_text(aura / 'src/main.c')
    nvme = read_text(aura / 'src/nvme.c')
    arm = read_text(aura / 'tools/esp-macos/arm_trial.sh')
    snippet(trial, 'rewrites the first line to `spent` on the disk', 'trial.rs')
    snippet(trial, 'This is the only write aura makes to a disk.', 'trial.rs')
    snippet(trial, 'pub(crate) const ARMED: &[u8] = b"armed\\n";', 'trial.rs')
    snippet(trial, 'pub(crate) const SPENT: &[u8] = b"spent\\n";', 'trial.rs')
    snippet(chain_rs, 'fn take_trial(', 'chainload.rs')
    snippet(chain_rs, 'if !trial::spend(&mut trial::Nvme(1), offset + block, &contents)', 'chainload.rs')
    snippet(chain_rs, 'println!("aura-try: marker is spent");', 'chainload.rs')
    snippet(chain_c, 'bool may_trial = !aura_trial_enabled();', 'chainload.c')
    snippet(chain_c, 'chainload: trial image failed, loading the configured one', 'chainload.c')
    snippet(chain_c, 'may_trial = false;', 'chainload.c')
    snippet(fallback, 'if (!aura_trial_enabled())', 'proxy_fallback.c')
    snippet(fallback, 'rebooting to the configured image', 'proxy_fallback.c')
    snippet(fallback, 'flush_and_reboot();', 'proxy_fallback.c')
    snippet(main, 'proxy_fallback("no payload could be started")', 'main.c')
    snippet(main, 'if (aura_trial_enabled()) {', 'main.c')
    snippet(wdt_c, 'int wdt_arm_trial(void)', 'wdt.c')
    snippet(nvme, 'only the aura-try marker is ever written', 'nvme.c')
    snippet(arm, 'printf \'armed\\n%s\\n\' "$STAGE2" > "$ESP/aura-try"', 'arm_trial.sh')
    window = define_int(fallback_h, 'PROXY_FALLBACK_HOST_MS')
    trial_s = define_int(wdt_h, 'WDT_TRIAL_SECONDS')
    boot_s = define_int(wdt_h, 'WDT_BOOT_SECONDS')
    require(0 < window < trial_s * 1000 // 2, 'trial host window is not shorter than half the trial watchdog')
    return {
        'pin': AURA_PIN,
        'files': files,
        'window_ms': window,
        'trial_watchdog_s': trial_s,
        'boot_watchdog_s': boot_s,
        'only_disk_write': MARKER,
    }


def inspect_reader():
    require(READER.is_file(), 'SiliconForest file reader overlay is missing')
    require(sha256(READER) == READER_SHA, 'SiliconForest file reader overlay is not the reviewed source')
    text = read_text(READER)
    snippet(text, 'sf_file_refuses_trial', 'adapt_reader.py')
    snippet(text, 'refusing unsupported trial marker', 'adapt_reader.py')
    snippet(text, 'NULL, 0', 'adapt_reader.py')
    startup = HERE.parent / 'j314s-startup'
    snippet(read_text(startup / 'dispatch.h'), '"m1n1/sf-j314s.bin"', 'dispatch.h')
    snippet(read_text(startup / 'trial.rs'), r'contents == b"spent\nm1n1/sf-j314s.bin\n"', 'trial.rs')
    snippet(read_text(startup / 'trial.py'), 'if sf_trial != sf_spent', 'trial.py')
    return {'path': str(READER.relative_to(ROOT)), 'sha256': READER_SHA,
            'base_refuses_marker': True, 'development_spent_path': 'm1n1/sf-j314s.bin'}


def inspect_policy():
    require(POLICY.is_file(), 'J314s policy is missing')
    policy = json.loads(POLICY.read_text())
    require(policy.get('schema_version') == 1, 'J314s policy schema is not 1')
    require(policy.get('execution_mode') == 'offline_only', 'J314s policy is not offline_only')
    safety = policy['safety']
    recovery = policy['attended_recovery']
    return {
        'internal_storage_writes': safety['internal_storage_writes'],
        'boot_policy_changes': safety['boot_policy_changes'],
        'automatic_reboot': safety['automatic_reboot'],
        'preserve_boot_default': recovery['preserve_boot_default'],
        'unattended_retry': recovery['unattended_retry'],
        'destinations': list(recovery['destinations']),
        'recovery_verified': policy['roles']['target']['recovery_verified'],
        'live_backend_implemented': policy['live_backend_implemented'],
    }


def simulate():
    marker = b'armed\nm1n1/sf-j314s.bin\n'
    first = MemoryEsp(marker)
    taken = take_trial(first)
    second = take_trial(first)
    spent = MemoryEsp(b'spent\nm1n1/sf-j314s.bin\n')
    spent_taken = take_trial(spent)
    later = MemoryEsp(marker)
    later_taken = take_trial(later, already_trial=True)
    bad = MemoryEsp(b'armed\n../escape\n')
    bad_taken = take_trial(bad)
    unread = MemoryEsp(marker)
    unread_block = bytes(unread.blocks[unread.lba])
    return {
        'first_path': taken,
        'first_writes': list(first.writes),
        'first_flushes': first.flushes,
        'first_spent': first.contents().startswith(SPENT),
        'second_path': second,
        'second_writes': list(first.writes),
        'spent_path': spent_taken,
        'spent_writes': list(spent.writes),
        'later_stage_path': later_taken,
        'later_stage_writes': list(later.writes),
        'invalid_path': bad_taken,
        'invalid_writes': list(bad.writes),
        'untouched_without_take': unread_block == bytes(unread.blocks[unread.lba]) and not unread.writes,
        'armed_path_cases': {
            'armed': armed_path(b'armed\nm1n1/sf-j314s.bin\n'),
            'spent': armed_path(b'spent\nm1n1/sf-j314s.bin\n'),
            'no_newline': armed_path(b'armed\nno-newline'),
            'short': armed_path(b'armed'),
        },
    }


def item(ident, status, detail):
    return {'id': ident, 'status': status, 'detail': detail}


def assess():
    aura = inspect_aura(aura_root())
    reader = inspect_reader()
    policy = inspect_policy()
    model = simulate()
    require(model['first_path'] == 'm1n1/sf-j314s.bin' and model['first_writes'] == [2] and
            model['first_spent'] and model['second_path'] is None, 'in-memory marker model diverged')
    require(model['spent_path'] is None and model['later_stage_path'] is None and
            model['invalid_path'] is None, 'spent, nested or invalid markers were taken')
    source = [
        item('source.pin', 'MATCH', AURA_PIN),
        item('source.one-time-spend', 'MATCH',
             'Stage 1 spends aura-try before reading the named image; a spent marker is ignored'),
        item('source.configured-fallback', 'MATCH',
             'a failed trial image or a host-less trial proxy stop returns to the configured image'),
        item('source.boot-default', 'MATCH',
             'the trial path writes only the aura-try marker; it does not change boot policy'),
        item('source.window', 'MATCH',
             f'{aura["window_ms"]} ms host window, {aura["trial_watchdog_s"]} s trial watchdog'),
    ]
    policy_items = [
        item('policy.arm-marker', 'WRITES',
             'arming writes aura-try on the ESP; J314s policy forbids internal storage writes'),
        item('policy.spend-marker', 'WRITES',
             'taking the trial rewrites armed to spent and flushes that ESP block'),
        item('policy.spent-remains', 'WRITES',
             'the spent marker stays on the ESP after the trial; that is a persistent change'),
        item('policy.automatic-reboot', 'REBOOTS',
             'a host-less trial fallback calls flush_and_reboot; J314s policy forbids automatic reboot'),
        item('policy.unattended-retry', 'REBOOTS',
             'the next boot retries the configured image without a person; unattended retry is off'),
        item('policy.destinations', 'UNKNOWN',
             'Aura returns to the configured Stage 2, not independently to the boot picker or macOS'),
    ]
    if policy['internal_storage_writes'] or policy['boot_policy_changes'] or policy['automatic_reboot']:
        raise Rejected('J314s safety flags were relaxed')
    if not policy['preserve_boot_default'] or policy['unattended_retry']:
        raise Rejected('J314s attended recovery flags were relaxed')
    reader_items = [
        item('reader.aura-try', 'MATCH',
             'Development reader has a dedicated spent-marker path. Base reader still refuses markers.'),
    ]
    evidence = [
        item('evidence.hardware-trial', 'MISSING',
             'no J314s aura-try boot or return to the existing loader has been observed'),
        item('evidence.recovery', 'MISSING',
             'J314s recovery is unverified; a trial watchdog reset is not a recorded return'),
    ]
    sections = {'source': source, 'policy': policy_items, 'reader': reader_items, 'evidence': evidence}
    missing = [entry['id'] for group in sections.values() for entry in group if entry['status'] in OPEN]
    return {
        'schema_version': 1,
        'target': 'j314s-t6000',
        'status': 'BLOCKED' if missing else 'CONSISTENT_FOR_REVIEW',
        'open': missing,
        'aura': {k: aura[k] for k in ('pin', 'window_ms', 'trial_watchdog_s', 'boot_watchdog_s', 'only_disk_write')},
        'j314s_policy': policy,
        'file_reader': reader,
        'model': model,
        **sections,
        'execution_permitted': False,
        'hardware_boot_observed': False,
        'persistent_changes': True,
        'limits': [
            'Sources and the in-memory marker model are not a machine capture.',
            'The configured Stage 2 is whatever the existing loader already boots.',
            'A spent marker is a persistent ESP change even when the next boot uses the old image.',
        ],
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('command', nargs='?', default='assess', choices=('assess', 'inspect', 'simulate'))
    args = parser.parse_args(argv)
    try:
        if args.command == 'inspect':
            result = {'aura': inspect_aura(aura_root()), 'reader': inspect_reader(), 'policy': inspect_policy()}
            print(json.dumps(result, indent=2))
            return 0
        if args.command == 'simulate':
            print(json.dumps(simulate(), indent=2))
            return 0
        result = assess()
    except (Rejected, OSError, ValueError, KeyError) as error:
        print(json.dumps({'status': 'REJECTED', 'error': str(error), 'execution_permitted': False}))
        return 1
    print(json.dumps(result, indent=2))
    return BLOCKED if result['status'] == 'BLOCKED' else 0


if __name__ == '__main__':
    sys.exit(main())
