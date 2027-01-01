"""Publish preverified J314s bytes on Linux. Caller checks eligibility and
excludes other ESP writers. The directory lock serializes cooperating callers.
"""
from contextlib import ExitStack, contextmanager
import ctypes
import fcntl
import hashlib
import json
import os
from pathlib import Path
import secrets
import stat

LOADER = 'm1n1/sf-j314s.bin'
PAYLOAD = 'sf/kernel.bin'
MARKER = b'armed\nm1n1/sf-j314s.bin\n'
SPENT = b'spent\nm1n1/sf-j314s.bin\n'
DIRECTORY = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW


@contextmanager
def _directory(path):
    # O_NOFOLLOW applies only to the last component of each open.
    fd = os.open(path.anchor or '.', DIRECTORY)
    try:
        for part in path.parts[bool(path.anchor):]:
            if part == '..':
                raise ValueError('parent traversal in ESP path')
            child = os.open(part, DIRECTORY, dir_fd=fd)
            os.close(fd)
            fd = child
        yield fd
    finally:
        os.close(fd)


ATTEMPTS = Path('/var/lib/aurora-stage2/attempts')


def _record(directory, name):
    digest = _digest(directory, name, 65536)
    fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
    with os.fdopen(fd, 'rb') as stream:
        data = stream.read(65537)
    if hashlib.sha256(data).hexdigest() != digest:
        raise ValueError('changed Aurora record')
    return digest, json.loads(data)


def _committed(stage):
    # Aurora renames the candidate to boot.bin but keeps its .next.json.
    # Require the independent successful attempt record as well as readback.
    try:
        receipt, entry = _record(stage, 'boot.bin.next.json')
        if not isinstance(entry, dict) or entry.get('path') != 'm1n1/boot.bin.next' or 'result' in entry:
            return None
        current = _digest(stage, 'boot.bin', 256 << 20)
        if entry.get('sha256') != current:
            return None
        previous = _digest(stage, 'boot.bin.prev', 256 << 20)
        with _directory(ATTEMPTS) as attempts:
            attempt, recorded = _record(attempts, current)
        if recorded != dict(entry, result='committed'):
            return None
        return dict(receipt=receipt, attempt=attempt, previous=previous)
    except (FileNotFoundError, ValueError):
        return None


def committed_update(esp):
    with _directory(esp / 'm1n1') as stage:
        return _committed(stage)


def _pending(root, stage, marker_name="aura-try"):
    try:
        marker = _digest(root, marker_name, 4096)
        if marker != hashlib.sha256(b'armed\nm1n1/boot.bin.next\n').hexdigest():
            return None
        receipt, entry = _record(stage, 'boot.bin.next.json')
        if not isinstance(entry, dict) or entry.get('path') != 'm1n1/boot.bin.next':
            return None
        image = _digest(stage, 'boot.bin.next', 256 << 20)
        if entry.get('sha256') != image:
            return None
        return {marker_name: marker, 'm1n1/boot.bin.next': image, 'm1n1/boot.bin.next.json': receipt}
    except (FileNotFoundError, ValueError):
        return None


def pending_update(esp):
    with _directory(esp) as root, _directory(esp / 'm1n1') as stage:
        return _pending(root, stage)


PREFIX = 'sf-deferred-'


def _saved_name(update, boot):
    return PREFIX + hashlib.sha256((boot + update['m1n1/boot.bin.next.json']).encode()).hexdigest()


def _deferred(root, stage):
    names = [n for n in os.listdir(root) if n.lower().startswith(PREFIX)]
    if not names:
        return None
    if len(names) != 1:
        raise ValueError('multiple saved trial markers')
    saved = _pending(root, stage, names[0])
    if not saved or names[0] != _saved_name(saved, _digest(stage, 'boot.bin', 256 << 20)):
        raise ValueError('saved Aurora trial no longer matches')
    return saved


def deferred_update(esp):
    with _directory(esp) as root, _directory(esp / 'm1n1') as stage:
        return _deferred(root, stage)


def move_trial(esp, boot, update, *, restore):
    """Move only a verified Aurora marker. Keep its image and receipt in place."""
    with _directory(esp) as root, _directory(esp / 'm1n1') as stage:
        fcntl.flock(root, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if not update or _digest(stage, 'boot.bin', 256 << 20) != boot:
            raise ValueError('changed Aurora boot or missing update')
        saved = _saved_name(update, boot)
        source, dest = (saved, 'aura-try') if restore else ('aura-try', saved)
        if restore:
            _guard(root, stage, deferred=update)
        else:
            _guard(root, stage, pending=update)
        _rename_new(root, source, dest)
        os.fsync(root)
        expected = dict(update)
        expected[dest] = expected.pop(source)
        if _pending(root, stage, dest) != expected:
            raise ValueError('marker moved but readback failed')
        return dict(source=source, destination=dest)


def _guard(root, stage, *, spent=False, pending=None, committed=None, deferred=None):
    if _deferred(root, stage) != deferred:
        raise ValueError('deferred update changed')
    if committed is not None and _committed(stage) != committed:
        raise ValueError("Aurora commit evidence changed")
    if pending is not None and _pending(root, stage) != pending:
        raise ValueError('Aurora update changed')
    for directory, names in ((root, ('aura-try', 'aura-proxy')),
                             (stage, ('boot.bin.next', 'boot.bin.next.json'))):
        for name in names:
            if pending is not None and name in ("aura-try", "boot.bin.next", "boot.bin.next.json"):
                continue
            if deferred and directory == stage and 'm1n1/' + name in deferred:
                continue
            if committed is not None and name == "boot.bin.next.json":
                continue
            if spent and name == "aura-try":
                continue
            try:
                os.stat(name, dir_fd=directory, follow_symlinks=False)
            except FileNotFoundError:
                continue
            raise ValueError('occupied ESP: ' + name)


def _digest(directory, name, maximum, *, sync=False):
    info = os.stat(name, dir_fd=directory, follow_symlinks=False)
    if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or
            not 0 < info.st_size <= maximum or info.st_dev != os.fstat(directory).st_dev):
        raise ValueError('unsafe ESP file: ' + name)
    fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
    with os.fdopen(fd, 'rb') as stream:
        if not os.path.samestat(info, os.fstat(fd)):
            raise ValueError('changed ESP file: ' + name)
        if sync:
            os.fsync(fd)
        digest = hashlib.sha256()
        left = info.st_size
        while left:
            chunk = stream.read(min(left, 1 << 20))
            if not chunk:
                raise ValueError('short ESP read: ' + name)
            digest.update(chunk)
            left -= len(chunk)
        if stream.read(1):
            raise ValueError('grew during ESP read: ' + name)
        return digest.hexdigest()


def _rename_new(directory, source, name):
    # FAT lacks hard links. Plain rename would overwrite a racing destination.
    rename = getattr(ctypes.CDLL(None, use_errno=True), 'renameat2', None)
    if rename is None:
        raise ValueError('renameat2 required')
    if rename(directory, source.encode(), directory, name.encode(), 1):  # RENAME_NOREPLACE
        err = ctypes.get_errno()
        raise OSError(err, os.strerror(err), name)


def _create(directory, name, data, before_publish=None):
    temp = '.sf-' + secrets.token_hex(12)
    fd = os.open(temp, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW,
                 0o600, dir_fd=directory)
    try:
        with os.fdopen(fd, 'wb') as stream:
            stream.write(data)
            stream.flush()
            os.fsync(fd)
        if _digest(directory, temp, len(data)) != hashlib.sha256(data).hexdigest():
            raise ValueError('staged readback mismatch: ' + name)
        if before_publish:
            before_publish()
        _rename_new(directory, temp, name)
    except BaseException:
        os.unlink(temp, dir_fd=directory)
        raise
    os.fsync(directory)


def publish(esp: Path, files: dict[str, bytes], *, arm: bool, pending=None, committed=None, deferred=None) -> dict:
    """Never replace a file. After any error inspect the ESP before retrying,
    especially if the final marker rename succeeded but its fsync failed.
    """
    if arm and pending is not None:
        raise ValueError('Aurora owns the trial slot')
    files = dict(files)
    if (type(arm) is not bool or set(files) != {LOADER, PAYLOAD} or
            any(type(data) is not bytes or not data for data in files.values())):
        raise ValueError('expected both J314s files and explicit boolean arm')
    expected = {path: hashlib.sha256(data).hexdigest() for path, data in files.items()}
    created, reused = [], []
    with _directory(esp) as root, ExitStack() as stack:
        fcntl.flock(root, fcntl.LOCK_EX | fcntl.LOCK_NB)

        def child(name):
            fd = os.open(name, DIRECTORY, dir_fd=root)
            stack.callback(os.close, fd)
            if os.fstat(fd).st_dev != os.fstat(root).st_dev:
                raise ValueError('different filesystem: ' + name)
            return fd

        stage = child('m1n1')
        _guard(root, stage, pending=pending, committed=committed, deferred=deferred)
        boot = _digest(stage, 'boot.bin', 256 << 20)
        try:
            sf = child('sf')
        except FileNotFoundError:
            sf = None
        destinations = {LOADER: (stage, 'sf-j314s.bin'), PAYLOAD: (sf, 'kernel.bin')}

        def check(path, *, sync=False):
            directory, name = destinations[path]
            if _digest(directory, name, len(files[path]), sync=sync) != expected[path]:
                raise ValueError('ESP content mismatch: ' + path)

        # Check all conflicts before creating even the payload directory.
        for path, (directory, _) in destinations.items():
            if directory is not None:
                try:
                    check(path, sync=True)
                except FileNotFoundError:
                    continue
                reused.append(path)
        if sf is None:
            os.mkdir('sf', mode=0o700, dir_fd=root)
            sf = child('sf')
            destinations[PAYLOAD] = (sf, 'kernel.bin')
        for path, (directory, name) in destinations.items():
            if path not in reused:
                _create(directory, name, files[path])
                created.append(path)
            os.fsync(directory)
        os.fsync(root)

        def ready():
            for name, fd in (('sf', sf), ('m1n1', stage)):
                if not os.path.samestat(os.fstat(fd), os.stat(name, dir_fd=root, follow_symlinks=False)):
                    raise ValueError('changed ESP directory: ' + name)
            for path in destinations:
                check(path)
            if _digest(stage, 'boot.bin', 256 << 20) != boot:
                raise ValueError('configured boot changed')
            _guard(root, stage, pending=pending, committed=committed, deferred=deferred)

        if arm:
            _create(root, 'aura-try', MARKER, ready)
            created.append('aura-try')
            if _digest(root, 'aura-try', len(MARKER)) != hashlib.sha256(MARKER).hexdigest():
                raise ValueError('trial marker readback failed')
        else:
            ready()
    return {'armed': arm, 'created': created, 'reused': reused, 'boot_sha256': boot,
            'files': expected}


def retire(esp, files, boot_digest, *, committed=None, deferred=None):
    """Release a spent SF slot after an attended return. Keep both images."""
    if set(files) != {LOADER, PAYLOAD}:
        raise ValueError('incomplete trial')
    with _directory(esp) as root, _directory(esp / 'm1n1') as stage, _directory(esp / 'sf') as sf:
        fcntl.flock(root, fcntl.LOCK_EX | fcntl.LOCK_NB)
        _guard(root, stage, spent=True, committed=committed, deferred=deferred)
        for directory, path in ((stage, LOADER), (sf, PAYLOAD)):
            if _digest(directory, Path(path).name, len(files[path])) != hashlib.sha256(files[path]).hexdigest():
                raise ValueError('trial files changed')
        if _digest(stage, 'boot.bin', 256 << 20) != boot_digest:
            raise ValueError('configured boot changed')
        if _digest(root, 'aura-try', len(SPENT)) != hashlib.sha256(SPENT).hexdigest():
            raise ValueError('not the spent SiliconForest trial')
        os.unlink('aura-try', dir_fd=root)
        os.fsync(root)
    return {'removed': ['aura-try'], 'boot_sha256': boot_digest}
