"""J314s trial deployment. Never modify the configured stage, boot policy or partition layout."""
from contextlib import contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path
import stat
import tempfile

if __package__:
    from . import j314s_rotation as rotation, j314s_transaction as transaction, m1_host_inventory as inventory
else:
    import j314s_rotation as rotation, j314s_transaction as transaction, m1_host_inventory as inventory

ESP = Path('/boot/efi')
LOCK_OWNER = 0
LOCK = Path('/run/lock/aurora-stage2.lock')
BOOT = 'm1n1/boot.bin'
LOADER = 'm1n1/sf-j314s.bin'
PAYLOAD = 'sf/kernel.bin'
MARKER = 'aura-try'
TRIAL = b'armed\nm1n1/sf-j314s.bin\n'
CONFLICTS = (MARKER, 'aura-proxy', 'm1n1/boot.bin.next', 'm1n1/boot.bin.next.json')


def digest(data):
    return hashlib.sha256(data).hexdigest()


def contents(path):
    if not stat.S_ISREG(path.lstat().st_mode) or not 0 < path.stat().st_size <= 256 << 20:
        raise ValueError('unexpected boot file type or length')
    return path.read_bytes()


def layout(esp, files, action):
    """Inspect without writing. Arming requires an already complete matching installation."""
    if set(files) != {LOADER, PAYLOAD} or action not in ('install', 'arm', 'retire', 'defer', 'restore'):
        raise ValueError('unknown deployment')
    for directory in (esp, esp / 'm1n1', esp / 'sf'):
        if os.path.lexists(directory) and not stat.S_ISDIR(directory.lstat().st_mode):
            raise ValueError('unexpected directory type')
    boot = digest(contents(esp / BOOT))
    conflicts = [name for name in CONFLICTS if os.path.lexists(esp / name)]
    pending = transaction.pending_update(esp) if action in ("install", "defer") else None
    if pending:
        conflicts = [name for name in conflicts if name not in pending]
    deferred = transaction.deferred_update(esp)
    if deferred:
        conflicts = [name for name in conflicts if name not in deferred]
    committed = None
    if 'm1n1/boot.bin.next.json' in conflicts and 'm1n1/boot.bin.next' not in conflicts:
        committed = transaction.committed_update(esp)
        if committed:
            conflicts.remove('m1n1/boot.bin.next.json')
    reasons = ['Occupied: ' + name for name in conflicts]
    if action == 'defer' and (not pending or deferred):
        reasons.append('No eligible pending Aurora update')
    if action == 'restore' and not deferred:
        reasons.append('No verified deferred Aurora update')
    if action == 'retire':
        if MARKER in conflicts and contents(esp / MARKER) == transaction.SPENT:
            reasons.remove('Occupied: ' + MARKER)
        else:
            reasons.append('No spent SiliconForest marker')
    missing = []
    for name, data in files.items():
        path = esp / name
        if not os.path.lexists(path):
            missing.append(name)
        elif contents(path) != data:
            reasons.append('Existing file differs: ' + name)
    if action in ('arm', 'retire', 'defer') and missing:
        reasons.append('Both matching installed files are required')
    fs = os.statvfs(esp)
    if fs.f_flag & os.ST_RDONLY:
        reasons.append('Read-only destination')
    if action != 'retire' and fs.f_bavail * fs.f_frsize < sum(len(files[k]) for k in missing) + 4 * fs.f_frsize:
        reasons.append('Insufficient free space')
    writes = sorted(missing) if action == 'install' else [MARKER]
    if action in ('defer', 'restore') and (pending or deferred):
        writes.append(transaction._saved_name(pending or deferred, boot))
    return dict(action=action, configured_sha256=boot, files={k: digest(v) for k,v in files.items()},
                missing=sorted(missing), writes=writes, deferred_update=deferred,
                preserved_update=pending, committed_update=committed, reasons=reasons)


def inspect_firmware(esp, action, loader):
    from importlib import import_module
    firmware = import_module('.j314s_firmware', __package__) if __package__ else import_module('j314s_firmware')
    if action != 'arm':
        return firmware.inspect_destination(esp)
    # Aura's verified FORM_IMAGE record precedes its 16-byte trailer.
    key_id = loader[-4112:][44:52]
    return firmware.inspect_firmware(esp, candidate_key_id=key_id)


@contextmanager
def aurora_lock():
    # Use the same lock as Aurora's installer, commit service and guard.
    with os.fdopen(os.open(LOCK, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), 'rb') as lock:
        info = os.fstat(lock.fileno())
        if info.st_uid != LOCK_OWNER or not stat.S_ISREG(info.st_mode):
            raise ValueError('unexpected Aurora lock')
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def rotate_live(old, new, approval=None, *, restore=False):
    """Both packages must already be verified against their signing keys."""
    if old[PAYLOAD] != new[PAYLOAD]:
        raise ValueError('kernel payload differs')
    with aurora_lock():
        checks = inspect_firmware(ESP, 'install', new[LOADER])
        machine = inventory.target_check(inventory.load(inventory.LIVE_TREE))
        if (not os.path.ismount(ESP) or checks['eligible'] is not True or machine['status'] != 'MATCH'
                or os.path.lexists('/proc/device-tree/chosen/aurora,trial')):
            raise ValueError('inactive mounted J314s destination required')
        state = layout(ESP, {LOADER: contents(ESP / LOADER), PAYLOAD: old[PAYLOAD]}, 'install')
        if state['reasons'] or state['missing'] or state['preserved_update']:
            raise ValueError('occupied or inconsistent destination')
        options = dict(boot_digest=state['configured_sha256'], kernel_digest=digest(old[PAYLOAD]),
                       committed=state['committed_update'], deferred=state['deferred_update'], restore=restore)
        plan = rotation.rotate(ESP, old[LOADER], new[LOADER], **options)
        plan.update(committed=options['committed'], deferred=options['deferred'])
        token = digest(json.dumps(plan, sort_keys=True).encode())
        if approval is None:
            return dict(plan, status='PLAN', plan_sha256=token)
        if token != approval:
            raise ValueError('rotation approval mismatch')
        receipt = rotation.rotate(ESP, old[LOADER], new[LOADER], apply=True, **options)
        return dict(receipt, status='RESTORED' if restore else 'ROTATED', plan_sha256=token)


def live(files, action, approval):
    with aurora_lock():
        checks = inspect_firmware(ESP, action, files[LOADER])
        machine = inventory.target_check(inventory.load(inventory.LIVE_TREE))
        plan = layout(ESP, files, action)
        reasons = plan['reasons']
        if not os.path.ismount(ESP):
            reasons.append('ESP is not mounted')
        if checks['eligible'] is not True:
            reasons.extend(checks['reasons'] or ['Firmware eligibility unknown'])
        if machine['status'] != 'MATCH':
            reasons.append('Host inventory mismatch')
        if action == 'arm' and machine['target']['recovery_verified'] is not True:
            reasons.append('Attended recovery remains unverified')
        if action in ('defer', 'restore') and os.path.lexists('/proc/device-tree/chosen/aurora,trial'):
            reasons.append('A trial is running')
        token = digest(json.dumps(plan, sort_keys=True).encode())
        result = dict(plan, status='BLOCKED' if reasons else 'PLAN', plan_sha256=token,
                      changed=False, reboot_requested=False)
        if reasons or approval is None:
            return result
        if token != approval:
            raise ValueError('deployment plan changed or approval does not match')
        deferred = plan['deferred_update']
        if action in ('defer', 'restore'):
            receipt = transaction.move_trial(ESP, plan['configured_sha256'],
                                             deferred or plan['preserved_update'], restore=action == 'restore')
            return dict(result, status='DEFERRED' if action == 'defer' else 'RESTORED',
                        changed=True, receipt=receipt)
        committed = plan['committed_update']
        if action == 'retire':
            receipt = transaction.retire(ESP, files, plan['configured_sha256'], committed=committed, deferred=deferred)
            return dict(result, status='RETIRED', changed=True, receipt=receipt)
        receipt = transaction.publish(ESP, files, arm=action == 'arm',
                                      pending=plan['preserved_update'], committed=committed, deferred=deferred)
        return dict(result, status='ARMED' if action == 'arm' else 'INSTALLED',
                    changed=bool(receipt['created']), receipt=receipt)


def rehearse(files):
    """Create a disposable directory. Never copy or spend the real update marker."""
    with tempfile.TemporaryDirectory(prefix='sf-rehearsal-', dir='/tmp') as directory:
        esp = Path(directory)
        (esp / 'm1n1').mkdir()
        fallback = contents(ESP / BOOT)
        (esp / BOOT).write_bytes(fallback)
        marker = esp / MARKER
        marker.write_bytes(b'armed\nm1n1/boot.bin.next\n')
        if not layout(esp, files, 'install')['reasons']:
            raise ValueError('occupied slot was accepted')
        marker.unlink()
        for action in ('install', 'install', 'arm'):
            plan = layout(esp, files, action)
            if plan['reasons']:
                raise ValueError(plan['reasons'])
            receipt = transaction.publish(esp, files, arm=action == 'arm')
            if contents(esp / BOOT) != fallback or any(contents(esp / n) != b for n,b in files.items()):
                raise ValueError('deployment readback differed')
            if action == 'install' and marker.exists():
                raise ValueError('premature activation')
        if contents(marker) != TRIAL:
            raise ValueError('incorrect trial target')
        marker.write_bytes(transaction.SPENT)
        transaction.retire(esp, files, digest(fallback))
        if marker.exists() or contents(esp / BOOT) != fallback:
            raise ValueError('cleanup failed')
        return dict(status='REHEARSAL_PASSED', spent_marker_retired=True, live_esp_changed=False,
                    configured_image_preserved=True, fixture_receipt=receipt)
