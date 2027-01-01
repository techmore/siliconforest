"""Rotate only the outer record of two caller-verified, inactive J314s images.

Caller excludes other ESP writers and running trials. The old image is copied
durably before atomic replacement. Retry with the same inputs after interruption.
"""
import fcntl
import hashlib
import os
from pathlib import Path
import struct

if __package__:
    from . import j314s_transaction as tx
else:
    import j314s_transaction as tx

LOADER = Path(tx.LOADER).name
TRAILER = 4096 + 16


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def backup_name(old):
    return f'{LOADER}.{_sha(old)}.bak'


def rotate(esp, old, new, *, boot_digest, kernel_digest, restore=False,
           committed=None, deferred=None, apply=False):
    if type(restore) is not bool or type(apply) is not bool:
        raise ValueError('explicit boolean flags required')
    if (type(old) is not bytes or type(new) is not bytes or
            not TRAILER < len(old) == len(new) < 60 << 20 or old == new or
            old[:-TRAILER] != new[:-TRAILER] or old[-16:] != new[-16:] or
            old[-16:] != struct.pack('<Q', len(old) - TRAILER) + b'AURSIGT1'):
        raise ValueError('expected only an outer signature record change')
    previous, replacement = _sha(old), _sha(new)
    target = previous if restore else replacement
    backup = backup_name(old)
    staged = f'{LOADER}.{target}.stage'
    with tx._directory(esp) as root, tx._directory(esp / 'm1n1') as stage, tx._directory(esp / 'sf') as sf:
        fcntl.flock(root, fcntl.LOCK_EX | fcntl.LOCK_NB)

        def guard():
            for name, fd in (('m1n1', stage), ('sf', sf)):
                info = os.stat(name, dir_fd=root, follow_symlinks=False)
                if info.st_dev != os.fstat(root).st_dev or not os.path.samestat(info, os.fstat(fd)):
                    raise ValueError('changed ESP directory: ' + name)
            if tx._digest(stage, 'boot.bin', 256 << 20) != boot_digest:
                raise ValueError('configured boot changed')
            if tx._digest(sf, 'kernel.bin', 256 << 20) != kernel_digest:
                raise ValueError('installed kernel changed')
            tx._guard(root, stage, committed=committed, deferred=deferred)

        def matches(name, digest):
            try:
                found = tx._digest(stage, name, len(old), sync=apply)
            except FileNotFoundError:
                return False
            if found != digest:
                raise ValueError('unexpected rotation file: ' + name)
            return True

        guard()
        current = tx._digest(stage, LOADER, len(old))
        saved = matches(backup, previous)
        ready = matches(staged, target)
        if current not in (previous, replacement) or ((restore or current == replacement) and not saved):
            raise ValueError('unexpected loader or missing backup')
        writes = []
        if current != target:
            if not saved:
                writes.append('m1n1/' + backup)
            if not ready:
                writes.append('m1n1/' + staged)
            fs = os.fstatvfs(stage)
            if fs.f_flag & os.ST_RDONLY:
                raise ValueError('read-only destination')
            if fs.f_bavail * fs.f_frsize < len(writes) * len(old) + 4 * fs.f_frsize:
                raise ValueError('insufficient space for rotation')
            writes.append(tx.LOADER)
        plan = dict(action='restore' if restore else 'rotate', backup='m1n1/' + backup,
                    staged='m1n1/' + staged, configured_sha256=boot_digest, kernel_sha256=kernel_digest,
                    old_sha256=previous, new_sha256=replacement, current_sha256=current,
                    backup_exists=saved, staged_exists=ready, writes=writes, changed=False, armed=False)
        if not apply:
            return plan

        if not saved:
            tx._create(stage, backup, old)
        if current != target:
            if not ready:
                tx._create(stage, staged, old if restore else new)
            os.fsync(stage)
            if not (matches(backup, previous) and matches(staged, target) and matches(LOADER, current)):
                raise ValueError('rotation file disappeared')
            guard()
            os.replace(staged, LOADER, src_dir_fd=stage, dst_dir_fd=stage)
        os.fsync(stage)
        if not matches(backup, previous) or not matches(LOADER, target):
            raise ValueError('rotation readback failed')
        guard()
        return dict(plan, changed=current != target, installed_sha256=target)
