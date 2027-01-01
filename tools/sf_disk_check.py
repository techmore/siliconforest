#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Chris Kearney and the SiliconForest contributors
"""Check the ext4 filesystems inside a stopped, disposable VM disk. Read-only and offline.

  sf_disk_check.py DISK [--partition N] [--json]

DISK is a regular file: a raw GPT disk, or a qcow2 overlay whose whole backing chain is regular
files. Linux e2fsck -fn reads the partition in place. A qcow2 disk is first converted into a
private temporary raw file (--work-dir), because e2fsck cannot read qcow2.

Block devices, symlinks and disks in use are refused. Nothing is mounted, attached, replayed or
repaired, and no VM is contacted. The disk must stay stopped: a change during the check discards
the result.

Exit 0 CLEAN. 1 FAILED: e2fsck found errors. 77 UNSETTLED: the guest did not close the filesystem,
so its journal would have to be replayed first. 2: refused or not checked.
CLEAN is about filesystem metadata only. See docs/DISK_CHECK.md.
"""
from __future__ import annotations

import argparse
from contextlib import nullcontext
import fcntl
import json
import os
from pathlib import Path
import shutil
import stat
import struct
import subprocess
import sys
import tempfile
import uuid
import zlib

try:
    from .lab import ValidationError, regular_file
except ImportError:
    from lab import ValidationError, regular_file

PROC, SYS_BLOCK = Path('/proc'), Path('/sys/block')
EXIT = {'CLEAN': 0, 'FAILED': 1, 'NOT_CHECKED': 2, 'UNSETTLED': 77}
WORST = ('FAILED', 'NOT_CHECKED', 'UNSETTLED', 'CLEAN')
LINUX_TYPES = {'0fc63daf-8483-4772-8e79-3d69d8477de4',   # Linux filesystem
               'b921b045-1df0-41c3-af44-4c6f280d3fae'}   # Linux root (arm64)
MAX_CHAIN, MAX_LINES = 8, 200
QCOW2, BACKING_FORMAT = b'QFI\xfb', 0xE2792ACA
# QEMU marks what it does with an image by locking byte 100 + permission bit (block/file-posix.c):
# 101 to 103 are write, write-unchanged and resize.
QEMU_WRITE = (101, 3)


def open_regular(path: Path) -> int:
    """Open for reading. The type is checked before opening: opening a device can have effects."""
    regular_file(path)
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    except OSError as exc:
        raise ValidationError(f'Cannot open {path}: {exc}') from exc
    if not stat.S_ISREG(os.fstat(fd).st_mode):
        os.close(fd)
        raise ValidationError(f'Expected a regular file: {path}')
    return fd


def locked(fd: int, kind: int, start: int, length: int) -> bool:
    """Ask whether a lock of this kind would conflict. Takes no lock."""
    query = struct.pack('hhqqi4x', kind, os.SEEK_SET, start, length, 0)
    return struct.unpack('hhqqi4x', fcntl.fcntl(fd, fcntl.F_OFD_GETLK, query))[0] != fcntl.F_UNLCK


def refuse_in_use(path: Path, fd: int, backing: bool) -> None:
    """Refuse a disk any other process has open, and a backing file that one can write to."""
    me = os.fstat(fd)

    def same(name) -> bool:
        try:
            other = os.stat(name)
        except OSError:
            return False
        return (other.st_dev, other.st_ino) == (me.st_dev, me.st_ino)

    queries = [(fcntl.F_RDLCK, 0, 0), (fcntl.F_WRLCK, *QEMU_WRITE)] if backing else [(fcntl.F_WRLCK, 0, 0)]
    if any(locked(fd, *query) for query in queries):
        raise ValidationError(f'{path} is locked by another process (a running VM?)')
    for loop in SYS_BLOCK.glob('loop*/loop/backing_file'):
        try:
            name = loop.read_text().rstrip('\n')
        except OSError:
            continue
        if same(name):
            raise ValidationError(f'{path} is attached to {loop.parts[-3]}')
    for process in PROC.glob('[0-9]*'):
        if process.name == str(os.getpid()):
            continue
        try:
            handles = os.listdir(process / 'fd')
        except OSError:
            continue    # gone, or another user's: QEMU's locks above still show
        for handle in handles:
            if not same(process / 'fd' / handle):
                continue
            try:
                info = (process / 'fdinfo' / handle).read_text()
                writes = int(info.split('flags:')[1].split()[0], 8) & os.O_ACCMODE != os.O_RDONLY
            except (OSError, IndexError, ValueError):
                writes = True
            if writes or not backing:
                raise ValidationError(f'{path} is open in process {process.name}')


def qcow2_backing(path: Path, fd: int) -> tuple[Path, str] | None:
    """The backing file and its format, from the header alone."""
    head = os.pread(fd, 65536, 0)
    try:
        version, offset, size = struct.unpack_from('>IQI', head, 4)
        if version not in (2, 3):
            raise ValidationError(f'{path}: unsupported qcow2 version {version}')
        if struct.unpack_from('>I', head, 32)[0]:
            raise ValidationError(f'{path}: encrypted qcow2')
        features = struct.unpack_from('>Q', head, 72)[0] if version == 3 else 0
        if features & 2:
            raise ValidationError(f'{path}: qcow2 is marked corrupt')
        if features & 4:
            raise ValidationError(f'{path}: qcow2 with an external data file')
        if not offset:
            return None
        if not 0 < size <= 1023 or offset + size > len(head):
            raise ValidationError(f'{path}: bad qcow2 backing file name')
        name = os.fsdecode(head[offset:offset + size])
        at, kind = struct.unpack_from('>I', head, 100)[0] if version == 3 else 72, None
        while True:
            extension, length = struct.unpack_from('>II', head, at)
            if not extension:
                break
            if extension == BACKING_FORMAT:
                kind = head[at + 8:at + 8 + length].decode('ascii', 'replace')
            at += 8 + (length + 7 & ~7)
    except struct.error as exc:
        raise ValidationError(f'{path}: truncated qcow2 header') from exc
    if kind not in ('raw', 'qcow2'):
        raise ValidationError(f'{path}: backing format is {kind}, expected raw or qcow2')
    if ':' in name.split('/')[0] or '\0' in name:
        raise ValidationError(f'{path}: the backing file is not a plain path')
    return path.parent / name, kind


def open_chain(path: Path, chain: list) -> None:
    """Append (path, fd, format, stat) for the disk and each backing file; the caller closes them."""
    kind = None
    while True:
        if len(chain) == MAX_CHAIN:
            raise ValidationError('The backing chain is too long')
        fd = open_regular(path)
        chain.append([path, fd, kind, os.fstat(fd)])
        refuse_in_use(path, fd, backing=len(chain) > 1)
        magic = os.pread(fd, 4, 0) == QCOW2
        if kind is None:
            kind = 'qcow2' if magic else 'raw'
        elif kind == 'qcow2' and not magic:
            raise ValidationError(f'{path} is not qcow2')
        chain[-1][2] = kind
        following = qcow2_backing(path, fd) if kind == 'qcow2' else None
        if following is None:
            return
        path, kind = following


def verify_unchanged(chain: list) -> None:
    def key(info):
        return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns
    for index, (path, fd, _, before) in enumerate(chain):
        try:
            now = path.lstat()
        except OSError as exc:
            raise ValidationError(f'{path} went away during the check: {exc}') from exc
        if not key(before) == key(os.fstat(fd)) == key(now):
            raise ValidationError(f'{path} changed during the check; the result is discarded')
        refuse_in_use(path, fd, backing=index > 0)


def tool(name: str) -> str:
    found = shutil.which(name, path=os.environ.get('PATH', '') + ':/usr/sbin:/sbin')
    if not found:
        raise ValidationError(f'{name} is not installed')
    return found


def run(args: list[str], fds: list[int], timeout: int) -> tuple[int, list[str], int]:
    """Exit status, the first lines of output, and the number of lines."""
    # No e2fsck.conf and no blkid cache: the host's settings must not change the result.
    env = {'PATH': os.environ.get('PATH', ''), 'LC_ALL': 'C', 'E2FSCK_CONFIG': '/dev/null', 'BLKID_FILE': '/dev/null'}
    with tempfile.TemporaryFile() as out:
        try:
            code = subprocess.run(args, stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT,
                                  pass_fds=fds, env=env, timeout=timeout, check=False).returncode
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise ValidationError(f'{Path(args[0]).name} did not finish: {exc}') from exc
        out.seek(0)
        lines, count = [], 0
        for line in out:
            count += 1
            if count <= MAX_LINES:
                lines.append(line.decode('utf-8', 'replace').rstrip()[:500])
    return code, lines, count


def convert(chain: list, target: Path, timeout: int) -> int:
    """A private raw copy of a qcow2 disk. Returns its descriptor, open for reading."""
    needed = sum(entry[3].st_blocks * 512 for entry in chain)
    free = shutil.disk_usage(target.parent).free
    if free < needed:
        raise ValidationError(f'{target.parent} has {free} bytes free, the copy may need {needed}: use --work-dir')
    # Every file is named here by our open descriptor, so qemu-img follows no name from a header.
    node: dict | None = None
    for _, fd, kind, _ in reversed(chain):
        layer = {'driver': kind, 'file': {'driver': 'file', 'filename': f'/proc/self/fd/{fd}'}}
        if kind == 'qcow2':
            layer['backing'] = node
        node = layer
    code, lines, _ = run([tool('qemu-img'), 'convert', '-O', 'raw', 'json:' + json.dumps(node), str(target)],
                         [entry[1] for entry in chain], timeout)
    if code:
        raise ValidationError(f'qemu-img convert failed ({code}): ' + ' '.join(lines[-3:]))
    return open_regular(target)


def partitions(fd: int) -> list[dict]:
    """The partitions of the primary GPT, for 512-byte or 4096-byte sectors."""
    size = os.fstat(fd).st_size
    for sector in (512, 4096):
        header = os.pread(fd, 92, sector)
        if len(header) == 92 and header[:8] == b'EFI PART':
            break
    else:
        raise ValidationError('No GPT: expected a whole raw or qcow2 disk')
    length, crc = struct.unpack_from('<II', header, 12)
    my_lba, _, first_usable, last_usable = struct.unpack_from('<QQQQ', header, 24)
    table_lba, count, entry_size, table_crc = struct.unpack_from('<QIII', header, 72)
    if length != 92 or my_lba != 1 or zlib.crc32(header[:16] + bytes(4) + header[20:]) != crc:
        raise ValidationError('The primary GPT header is damaged')
    if not 0 < count <= 1024 or entry_size not in (128, 256, 512) or table_lba * sector >= size:
        raise ValidationError('The primary GPT has an unexpected layout')
    table = os.pread(fd, count * entry_size, table_lba * sector)
    if len(table) != count * entry_size or zlib.crc32(table) != table_crc:
        raise ValidationError('The primary GPT table is damaged')
    found = []
    for index in range(count):
        entry = table[index * entry_size:][:128]
        if entry[:16] == bytes(16):
            continue
        first, last = struct.unpack_from('<QQ', entry, 32)
        if not first_usable <= first <= last <= last_usable or (last + 1) * sector > size:
            raise ValidationError(f'GPT partition {index + 1} lies outside the disk')
        found.append({'number': index + 1, 'type': str(uuid.UUID(bytes_le=entry[:16])),
                      'start': first * sector, 'bytes': (last - first + 1) * sector})
    ordered = sorted(found, key=lambda part: part['start'])
    if any(a['start'] + a['bytes'] > b['start'] for a, b in zip(ordered, ordered[1:])):
        raise ValidationError('GPT partitions overlap')
    return found


def superblock(fd: int, part: dict) -> dict | None:
    raw = os.pread(fd, 1024, part['start'] + 1024)
    if part['bytes'] < 2048 or len(raw) < 1024 or raw[56:58] != b'\x53\xef':
        return None
    (low, shift), state = struct.unpack_from('<I16xI', raw, 4), struct.unpack_from('<H', raw, 58)[0]
    incompat = struct.unpack_from('<I', raw, 96)[0]
    high = struct.unpack_from('<I', raw, 336)[0] if incompat & 0x80 else 0
    if shift > 6:
        raise ValidationError(f'Partition {part["number"]}: the ext4 superblock is damaged')
    return {'bytes': (low | high << 32) * (1024 << shift), 'closed': bool(state & 1), 'errors': bool(state & 2),
            'needs_recovery': bool(incompat & 4), 'orphans': struct.unpack_from('<I', raw, 232)[0] != 0}


def check_filesystem(fd: int, part: dict, timeout: int) -> dict:
    fs = superblock(fd, part)
    if fs is None:
        return {'partition': part['number'], 'verdict': 'NOT_CHECKED', 'reasons': ['no ext4 superblock'], 'notes': []}
    code, lines, count = run([tool('e2fsck'), '-fn', f'/proc/self/fd/{fd}?offset={part["start"]}'], [fd], timeout)
    failed, notes = [], []
    if code & 4:
        failed.append(f'e2fsck found errors (rc {code})')
    if fs['bytes'] > part['bytes']:
        failed.append('the filesystem is larger than its partition')
    if fs['errors']:
        failed.append('the superblock records errors')
    unsettled = []
    if fs['needs_recovery']:
        unsettled.append('the journal needs recovery: the guest did not close this filesystem')
    elif not fs['closed']:
        unsettled.append('not marked clean: the guest did not close this filesystem')
    if code & ~4 and not code & 4:
        verdict, reasons = 'NOT_CHECKED', [f'e2fsck could not check it (rc {code})']
    elif unsettled:     # errors seen without the journal may be gone after its replay
        verdict, reasons = 'UNSETTLED', unsettled + failed
    else:
        verdict, reasons = ('FAILED', failed) if failed else ('CLEAN', [])
    if any('invalid unused inodes count' in line for line in lines):
        notes.append('issue #61: e2fsck -n skips the inode tables of the groups named "invalid unused '
                     'inodes count", so its later messages can be consequences of that count')
    if fs['orphans']:
        notes.append('deleted files were still open when the filesystem was closed (orphan list): '
                     'e2fsck -n reports such a valid list as errors too')
    return {'partition': part['number'], 'verdict': verdict, 'reasons': reasons, 'notes': notes,
            'e2fsck_rc': code, 'e2fsck_lines': count, 'e2fsck_output': lines}


def check(disk: Path, partition: int | None = None, work_dir: Path = Path('/var/tmp'), timeout: int = 1800) -> dict:
    if not sys.platform.startswith('linux'):
        raise ValidationError('The checks for a disk in use need Linux')
    chain: list = []
    copy = None
    try:
        open_chain(disk.absolute(), chain)
        is_raw = chain[0][2] == 'raw'
        with nullcontext() if is_raw else tempfile.TemporaryDirectory(prefix='sf-disk-check-', dir=work_dir) as work:
            fd = chain[0][1]
            if not is_raw:
                fd = copy = convert(chain, Path(work) / 'disk.raw', timeout)
            found = partitions(fd)
            if partition is not None:
                chosen = [part for part in found if part['number'] == partition]
            else:
                chosen = [part for part in found if part['type'] in LINUX_TYPES or superblock(fd, part)]
            if not chosen:
                raise ValidationError('No such partition' if partition is not None else 'No ext4 partition')
            results = [check_filesystem(fd, part, timeout) for part in chosen]
        verify_unchanged(chain)
    except OSError as exc:
        raise ValidationError(f'Cannot check {disk}: {exc}') from exc
    finally:
        for fd in [entry[1] for entry in chain] + ([copy] if copy is not None else []):
            os.close(fd)
    checked = [part['number'] for part in chosen]
    return {'disk': str(disk), 'format': chain[0][2],
            'verdict': next(v for v in WORST if any(r['verdict'] == v for r in results)),
            'filesystems': results, 'partitions_not_checked': [p['number'] for p in found if p['number'] not in checked]}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('disk', type=Path)
    parser.add_argument('--partition', type=int, help='check only this GPT partition')
    parser.add_argument('--work-dir', type=Path, default=Path('/var/tmp'),
                        help='where the temporary raw copy of a qcow2 disk goes (default: /var/tmp)')
    parser.add_argument('--timeout', type=int, default=1800, help='seconds for each external command')
    parser.add_argument('--json', action='store_true')
    args = parser.parse_args(argv)
    try:
        report = check(args.disk, args.partition, args.work_dir, args.timeout)
    except ValidationError as exc:
        print(f'sf_disk_check: {exc}', file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        for result in report['filesystems']:
            for line in result.get('e2fsck_output', []) if result['verdict'] != 'CLEAN' else []:
                print('  | ' + line)
            if result.get('e2fsck_lines', 0) > MAX_LINES and result['verdict'] != 'CLEAN':
                print(f'  | ... {result["e2fsck_lines"]} lines in all')
            print(f'partition {result["partition"]}: {result["verdict"]}' + ''.join(f'; {r}' for r in result['reasons']))
            for note in result['notes']:
                print(f'  note: {note}')
        if report['partitions_not_checked']:
            print('not checked (not ext4 or not selected): partition', *report['partitions_not_checked'])
        print(report['verdict'])
    return EXIT[report['verdict']]


if __name__ == '__main__':
    sys.exit(main())
