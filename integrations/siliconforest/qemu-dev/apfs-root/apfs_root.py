#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 SiliconForest contributors
"""Prepare a separate QEMU disk image whose root is APFS, from an existing ext4 one.

Opt-in and offline. Nothing is mounted, booted or run as root, and the base image is only
read. The result is a new regular file with the base's own EFI partition (loader, kernel
collection, boot arguments) and an APFS container made the way the pinned image.nix makes it:
mkapfs, `apfsrw populate`, `apfsrw role ... system`.

  apfs_root.py check-base BASE.img
  apfs_root.py prepare --base BASE.img --output NEW.img
  apfs_root.py check NEW.img

Exit status: 0 the checks passed, 2 refused (the reason is on stderr). A pass says that the
image has what the pinned loader and kernel look for. It is not a boot result.
"""
import argparse
import contextlib
import filecmp
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import struct
import subprocess
import sys
import tempfile
import uuid
import zlib

SECTOR = 512
MIB = 1 << 20
BLOCK = 4096
ESP_TYPE = 'C12A7328-F81F-11D2-BA4B-00A0C93EC93B'
LINUX_TYPE = '0FC63DAF-8483-4772-8E79-3D69D8477DE4'
APFS_TYPE = '7C3457EF-0000-11AA-AA11-00306543ECAC'
VOLUME_HINT = '41504653-0000-11AA-AA11-00306543ECAC'    # what AppleFileSystemDriver matches
VOLUME_NAME = 'SFROOT'
ROLE_SYSTEM = 1

LOADER = 'EFI/BOOT/BOOTAA64.EFI'
KERNEL = 'EFI/BOOT/kernel'
BOOT_ARGS = 'EFI/BOOT/boot-args.txt'
# Any of these takes the root away from the loader's own scan for an APFS container.
ROOT_ARGS = ('rd', 'rootdev', 'boot-uuid', 'root-uuid', 'ext4-uuid', 'apfs-container-uuid')
MEMBERS = (
    'com.apple.kernel',
    'com.apple.iokit.IOStorageFamily',              # GPT partitions
    'org.siliconforest.driver.IOVirtIOBlock',       # QEMU's disk
    'com.apple.filesystems.apfs',                   # mounts the root
    'com.ravynos.driver.ApfsFileSystemDriver',      # container and volume media
    'com.apple.AppleFileSystemDriver',              # boot-uuid -> System volume
)
# IOKitInitializeTime with both 30 s waits in place, RELEASE and DEBUG code shapes: the
# signatures qd_image.py's patch_time_waits() looks for, and which are gone once it has run.
FULL_WAITS = (bytes.fromhex('d3038052' 'f30700f9'), bytes.fromhex('c8038052' 'a8831fb8' 'bfc31fb8'))

HOST_TOOLS = ('debugfs', 'e2fsck', 'sfdisk', 'mcopy', 'mdir')
APFS_TOOLS = ('apfsrw', 'mkapfs', 'apfsck')


class Refused(Exception):
    """The input or the result is not something the pinned boot chain is known to accept."""


def require(condition, message):
    if not condition:
        raise Refused(message)


def run(*argv, cwd, stdin=None):
    """Output of a tool as (stdout, stderr); any nonzero status refuses."""
    env = {k: v for k, v in os.environ.items() if not k.startswith(('APFSRW_', 'MTOOLS'))}
    env.update(LC_ALL='C', MTOOLSRC='/dev/null', MTOOLS_SKIP_CHECK='1')
    r = subprocess.run([str(a) for a in argv], cwd=cwd, env=env, capture_output=True,
                       stdin=subprocess.DEVNULL if stdin is None else None, input=stdin)
    try:
        out, err = r.stdout.decode(), r.stderr.decode()
    except UnicodeDecodeError:
        raise Refused('%s: output is not UTF-8 (a file name?)' % argv[0]) from None
    require(r.returncode == 0, '%s failed (%d): %s' % (argv[0], r.returncode, (err or out).strip()[-600:]))
    return out, err


def need_tools(names):
    missing = [n for n in names if not shutil.which(n)]
    require(not missing, 'missing tools: %s (APFS tools: --apfs-tools DIR)' % ', '.join(missing))


def regular_file(path):
    path = Path(path).resolve()
    require(path.is_file() and stat.S_ISREG(path.stat().st_mode), '%s is not a regular file' % path)
    return path


def digest(path):
    with open(path, 'rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def copy_range(src, src_off, dst, dst_off, size):
    """Copy bytes between files, leaving all-zero chunks of a fresh destination as holes."""
    with open(src, 'rb') as a, open(dst, 'r+b') as b:
        a.seek(src_off)
        done = 0
        while done < size:
            chunk = a.read(min(MIB, size - done))
            require(chunk, '%s ends early' % src)
            if chunk.count(0) != len(chunk):
                b.seek(dst_off + done)
                b.write(chunk)
            done += len(chunk)


# GPT

def partitions(image):
    """The GPT's partitions in table order. Both copies must be intact and agree."""
    size = os.stat(image).st_size
    with open(image, 'rb') as f:
        def copy(lba):
            f.seek(lba * SECTOR)
            head = f.read(SECTOR)
            require(len(head) == SECTOR and head[:8] == b'EFI PART', 'no GPT header at sector %d' % lba)
            length, crc = struct.unpack_from('<II', head, 12)
            require(92 <= length <= SECTOR, 'bad GPT header length')
            require(zlib.crc32(head[:16] + bytes(4) + head[20:length]) == crc, 'GPT header checksum mismatch')
            mine, other = struct.unpack_from('<QQ', head, 24)
            require(mine == lba, 'GPT header names another sector')
            table, count, entry, table_crc = struct.unpack_from('<QIII', head, 72)
            require(entry == 128 and 0 < count <= 128, 'unsupported GPT entry layout')
            f.seek(table * SECTOR)
            raw = f.read(count * entry)
            require(len(raw) == count * entry and zlib.crc32(raw) == table_crc, 'GPT table checksum mismatch')
            return raw, other
        raw, backup = copy(1)
        require((backup + 1) * SECTOR <= size, 'the GPT backup lies outside the image')
        require(copy(backup)[0] == raw, 'the two GPT copies differ')
    out = []
    for at in range(0, len(raw), 128):
        entry = raw[at:at + 128]
        if entry[:16] == bytes(16):
            continue
        first, last = struct.unpack_from('<QQ', entry, 32)
        require(34 <= first <= last < backup, 'a partition lies outside the image')
        out.append({'type': str(uuid.UUID(bytes_le=entry[:16])).upper(),
                    'offset': first * SECTOR, 'size': (last - first + 1) * SECTOR})
    spans = sorted((p['offset'], p['offset'] + p['size']) for p in out)
    require(all(a[1] <= b[0] for a, b in zip(spans, spans[1:])), 'partitions overlap')
    return out


def two_partitions(image, root_type, what):
    """ESP and root. Anything else on the disk could be what the loader roots from instead."""
    parts = partitions(image)
    require([p['type'] for p in parts] == [ESP_TYPE, root_type],
            'expected exactly an EFI system partition and %s, found %s' % (what, [p['type'] for p in parts]))
    return parts


# EFI partition: loader, kernel collection, boot arguments

def check_loader(data):
    """The loader must be an arm64 EFI program that scans the disk for an APFS container."""
    require(data[:2] == b'MZ' and len(data) > 0x40, 'the loader is not an EFI program')
    pe = struct.unpack_from('<I', data, 0x3c)[0]
    require(data[pe:pe + 6] == b'PE\0\0' + struct.pack('<H', 0xaa64), 'the loader is not an arm64 EFI program')
    require('found APFS container UUID'.encode('utf-16-le') in data,
            'the loader has no APFS root scan: it would hand the kernel some other boot-uuid')


def check_kernel(data):
    """The kernel must be a fileset that holds the whole path from virtio disk to APFS root."""
    try:
        magic, cpu, _, kind, count, size = struct.unpack_from('<6I', data)
        require((magic, cpu, kind) == (0xfeedfacf, 0x0100000c, 12), 'the kernel is not an arm64 kernel collection')
        members, info, at = set(), b'', 32
        for _ in range(count):
            command, length = struct.unpack_from('<II', data, at)
            require(length >= 8 and at + length <= 32 + size, 'bad load command in the kernel collection')
            if command == 0x80000035:       # LC_FILESET_ENTRY
                name = struct.unpack_from('<I', data, at + 24)[0]
                members.add(data[at + name:at + length].split(b'\0')[0].decode())
            elif command == 0x19 and data[at + 8:at + 24].rstrip(b'\0') == b'__PRELINK_INFO':
                offset, filesize = struct.unpack_from('<QQ', data, at + 40)
                info = data[offset:offset + filesize]
            at += length
    except (struct.error, UnicodeDecodeError):
        raise Refused('the kernel collection is truncated or malformed') from None
    missing = [m for m in MEMBERS if m not in members]
    require(not missing, 'the kernel collection lacks %s' % ', '.join(missing))
    for hint, who in ((APFS_TYPE, 'attaches to APFS partitions'), (VOLUME_HINT, 'takes an APFS volume as root')):
        require(hint.encode() in info, 'no driver in the kernel collection %s' % who)
    require(sum(data.count(w) for w in FULL_WAITS) == 1,
            'the kernel\'s IOKitInitializeTime waits are shortened (qd_image.py --time-waits) or not '
            'recognised; an APFS root relies on them, so start from an image with the unpatched kernel')
    return sorted(members)


def check_boot_args(text):
    words = text.split()
    chosen = [w for w in words if w.split('=', 1)[0] in ROOT_ARGS]
    require(not chosen, 'boot arguments choose a root themselves: %s' % ' '.join(chosen))
    return ' '.join(words)


def check_esp(image, offset, work):
    """Inspect the EFI partition at offset of image (a name in work)."""
    esp = '%s@@%d' % (image, offset)
    listing = run('mdir', '-/', '-b', '-i', esp, '::/', cwd=work)[0].splitlines()
    names = {line[3:].strip('/').lower() for line in listing if line.startswith('::/')}
    for name in (LOADER, KERNEL, BOOT_ARGS):
        require(name.lower() in names, 'the EFI partition has no %s' % name)
    ramdisks = sorted(names & {'ramdisk.img', 'ramdisk.img.gz'})
    require(not ramdisks, 'the EFI partition carries %s; only disk roots are supported' % ', '.join(ramdisks))
    data = {}
    with tempfile.TemporaryDirectory(dir=work) as d:
        for name in (LOADER, KERNEL, BOOT_ARGS):
            run('mcopy', '-n', '-i', esp, '::/' + name, Path(d, 'file'), cwd=work)
            data[name] = Path(d, 'file').read_bytes()
            Path(d, 'file').unlink()
    check_loader(data[LOADER])
    check_kernel(data[KERNEL])
    try:
        args = check_boot_args(data[BOOT_ARGS].decode('ascii'))
    except UnicodeDecodeError:
        raise Refused('boot-args.txt is not ASCII') from None
    return {'boot_args': args, 'sha256': {n: hashlib.sha256(d).hexdigest() for n, d in data.items()}}


# ext4 root of the base

def debugfs(image, offset, commands, work):
    """{command: output lines} of read-only debugfs commands."""
    out, err = run('debugfs', '-f', '-', '%s?offset=%d' % (image, offset), cwd=work,
                   stdin=('\n'.join(commands) + '\n').encode())
    errors = [l for l in err.splitlines() if l.strip() and not re.match(r'debugfs \d', l)]
    require(not errors, 'debugfs: ' + '; '.join(errors[:5]))
    result, current = {}, None
    for line in out.splitlines():
        if line.startswith('debugfs: '):
            current = result.setdefault(line[9:], [])
        elif line.strip():
            require(current is not None, 'debugfs: unexpected output: ' + line)
            current.append(line)
    require(set(commands) == set(result), 'debugfs did not answer every command')
    return result


def read_ext4(image, offset, work):
    """{path: entry} of the ext4 root; refuses what `apfsrw populate` would drop silently."""
    stats = debugfs(image, offset, ['stats -h'], work)['stats -h']
    features = ' '.join(l.split(':', 1)[1] for l in stats if l.startswith('Filesystem features:')).split()
    require(features, 'no ext4 filesystem in the root partition')
    require('needs_recovery' not in features, 'the ext4 root was not unmounted cleanly; repair a copy of it first')
    for name in ('casefold', 'encrypt', 'verity'):
        require(name not in features, 'ext4 feature %s is not supported' % name)
    run('e2fsck', '-fn', '%s?offset=%d' % (image, offset), cwd=work)
    entries, level = {}, [('', 2)]
    pattern = re.compile(r'/(\d+)/([0-7]{6})/(\d+)/(\d+)/([^/]+)/(\d*)/')
    while level:
        answers = debugfs(image, offset, ['ls -p <%d>' % inode for _, inode in level], work)
        below = []
        for parent, inode in level:
            for line in answers['ls -p <%d>' % inode]:
                if line.startswith('/0/'):      # an unused directory slot
                    continue
                m = pattern.fullmatch(line)
                require(m, 'unreadable entry in %s: %r' % (parent or '/', line))
                number, mode, uid, gid = int(m[1]), int(m[2], 8), int(m[3]), int(m[4])
                if m[5] == '..':
                    continue
                name = m[5]
                path = '/' if name == '.' and not parent else parent + '/' + name
                if name == '.' and parent:
                    continue
                require(name.isprintable(), 'unsupported character in the name %r' % path)
                kind = {stat.S_IFREG: 'file', stat.S_IFDIR: 'dir', stat.S_IFLNK: 'link'}.get(stat.S_IFMT(mode))
                require(kind, '%s is a device, socket or fifo; apfsrw populate leaves those out' % path)
                entries[path] = {'inode': number, 'kind': kind, 'mode': stat.S_IMODE(mode), 'uid': uid, 'gid': gid,
                                 'size': int(m[6]) if kind != 'dir' else 0}
                if kind == 'dir' and path != '/':
                    below.append((path, number))
        level = below
    attributes = debugfs(image, offset, ['ea_list <%d>' % i for i in sorted({e['inode'] for e in entries.values()})], work)
    marked = {c[9:-1] for c, lines in attributes.items() if lines}
    tagged = [p for p, e in entries.items() if str(e['inode']) in marked]
    require(not tagged, 'extended attributes would be lost: %s' % ', '.join(sorted(tagged)[:5]))
    lost = [p for p in entries if p.startswith('/lost+found/')]
    require(not lost, '/lost+found is not empty')
    entries.pop('/lost+found', None)
    return entries


def resolve(entries, path, links):
    """Where path leads inside the image, following links that `links` maps to their targets."""
    for _ in range(40):
        parts, here = path.split('/')[1:], ''
        for i, part in enumerate(parts):
            here += '/' + part
            if entries.get(here, {}).get('kind') == 'link':
                target = links(here)
                joined = os.path.join('/', here.rpartition('/')[0], target, *parts[i + 1:])
                path = '/' + os.path.normpath(joined).lstrip('/')
                break
        else:
            return path
    raise Refused('too many symbolic links at ' + path)


def check_root(entries, read):
    """What the kernel and launchd need before anything else can report a problem."""
    links = lambda p: read(p).decode()
    for path, kind in (('/sbin/launchd', 'file'), ('/usr/lib/dyld', 'file'),
                       ('/usr/lib/libSystem.B.dylib', 'file'), ('/dev', 'dir')):
        found = entries.get(resolve(entries, path, links), {})
        require(found.get('kind') == kind, 'the root has no %s' % path)
    require(any(e['mode'] & 0o111 for p, e in entries.items() if p == resolve(entries, '/sbin/launchd', links)),
            '/sbin/launchd is not executable')
    fstab = resolve(entries, '/etc/fstab', links)
    if fstab in entries:
        active = [l for l in read(fstab).decode(errors='replace').splitlines() if l.strip() and not l.lstrip().startswith('#')]
        require(not active, '/etc/fstab has entries; they were written for the ext4 disk: %s' % active[:3])
    folded = {}
    for path in entries:
        other = folded.setdefault(path.casefold(), path)
        require(other == path, '%s and %s differ only in case; the volume is case-insensitive' % (other, path))


def staged_reader(tree):
    def read(path):
        p = tree + path
        return os.fsencode(os.readlink(p)) if os.path.islink(p) else Path(p).read_bytes()
    return read


def make_accessible(directory):
    """Owner access to a whole staged tree, so that it can be read, compared and deleted."""
    os.chmod(directory, 0o700)
    with os.scandir(directory) as it:
        for entry in list(it):
            if entry.is_dir(follow_symlinks=False):
                make_accessible(entry.path)
            elif not entry.is_symlink():
                os.chmod(entry.path, 0o600)


def stage(image, offset, entries, work):
    """Dump the ext4 root into work/tree and compare the result with the listing."""
    tree = os.path.join(work, 'tree')
    os.mkdir(tree)
    _, err = run('debugfs', '-R', 'rdump / tree', '%s?offset=%d' % (image, offset), cwd=work)
    # without root every chown fails; owners are written from the listing instead
    bad = [l for l in err.splitlines() if l.strip() and not re.match(r'debugfs \d', l)
           and 'while changing ownership of' not in l]
    require(not bad, 'debugfs rdump: ' + '; '.join(bad[:5]))
    make_accessible(tree)
    if os.path.isdir(tree + '/lost+found'):
        os.rmdir(tree + '/lost+found')
    compare_tree(tree, entries)
    return tree


def scan(tree):
    found = {'/': ('dir', 0)}
    for where, dirs, files in os.walk(tree):
        for name in dirs + files:
            p = os.path.join(where, name)
            s = os.lstat(p)
            kind = 'link' if stat.S_ISLNK(s.st_mode) else 'dir' if stat.S_ISDIR(s.st_mode) else 'file'
            found[p[len(tree):]] = (kind, 0 if kind == 'dir' else s.st_size)
    return found


def compare_tree(tree, entries):
    expected = {p: (e['kind'], e['size']) for p, e in entries.items()}
    found = scan(tree)
    wrong = sorted(p for p in expected.keys() | found.keys() if expected.get(p) != found.get(p))
    require(not wrong, '%d entries are missing, extra or of another size: %s' % (len(wrong), ', '.join(wrong[:5])))


# APFS

def container(image, offset, size):
    """Container superblock in block zero, as the loader and AppleAPFSContainerScheme read it."""
    with open(image, 'rb') as f:
        f.seek(offset)
        nx = f.read(BLOCK)
    require(nx[32:36] == b'NXSB', 'no APFS container at the start of the root partition')
    block, blocks = struct.unpack_from('<IQ', nx, 36)
    require(block == BLOCK, 'the container has %d-byte blocks' % block)
    require(blocks * BLOCK <= size, 'the container is larger than its partition')
    return {'uuid': str(uuid.UUID(bytes=nx[72:88])).upper(), 'blocks': blocks}


def system_volume(root, work):
    """The container's only volume: slot 0, System role. The kernel driver roots from that one."""
    lines = [l for l in run('apfsrw', 'info', root, cwd=work)[0].splitlines() if l.startswith('volume slot ')]
    require(len(lines) == 1, 'expected one APFS volume, found %d' % len(lines))
    m = re.match(r"volume slot (\d+).*?: '(.*)' role 0x([0-9a-f]+) .* uuid ([0-9A-F-]{36})$", lines[0])
    require(m, 'unreadable volume line: ' + lines[0])
    require(int(m[1]) == 0, 'the volume is in slot %s, not 0' % m[1])
    require(int(m[3], 16) == ROLE_SYSTEM, 'the volume has role 0x%s, not System; the kernel would wait for a root for ever' % m[3])
    return {'name': m[2], 'uuid': m[4], 'role': 'System'}


def read_apfs(root, work):
    """{path: entry} from apfsrw's manifest. `/` itself is not in it."""
    unquote = lambda s: s.replace('%20', ' ').replace('%25', '%')
    entries = {'/': {'kind': 'dir', 'size': 0}}
    for line in run('apfsrw', 'manifest', root, cwd=work)[0].splitlines():
        kind, mode, uid, gid, _, size, flags, xattrs, target, path = line.split(' ', 9)
        kind = {'-': 'file', 'd': 'dir', 'l': 'link'}.get(kind)
        require(kind, 'unexpected entry in the APFS volume: ' + line)
        require(flags == '0' and xattrs == ('com.apple.fs.symlink' if kind == 'link' else '-'),
                'unexpected flags or attributes on ' + path)
        target = unquote(target) if kind == 'link' else ''
        entries[path] = {'kind': kind, 'mode': int(mode, 8), 'uid': int(uid), 'gid': int(gid), 'target': target,
                         'size': int(size) if kind == 'file' else len(target.encode())}
    return entries


def make_apfs(root, size, entries, tree, work):
    """The pinned image.nix's recipe, with owners and modes from the ext4 root."""
    with open(os.path.join(work, root), 'xb') as f:
        f.truncate(size)
    run('mkapfs', '-L', VOLUME_NAME, root, cwd=work)
    _, err = run('apfsrw', 'populate', root, tree, cwd=work)
    require('skipping' not in err, 'apfsrw populate left entries out: ' + err.strip()[:300])
    run('apfsrw', 'role', root, 'system', cwd=work)
    with open(os.path.join(work, 'attributes'), 'w') as f:
        for path, e in sorted(entries.items()):
            mode = '-' if e['kind'] == 'link' else '%04o' % e['mode']
            f.write('%s %d %d - %s\n' % (mode, e['uid'], e['gid'], path))
    _, err = run('apfsrw', 'setattrs', root, 'attributes', cwd=work)
    require('%d of %d applied' % (len(entries), len(entries)) in err, 'apfsrw setattrs: ' + err.strip()[:300])


def verify_apfs(root, entries, tree, work):
    """Read the volume back: every entry, attribute and byte against the staged ext4 root."""
    run('apfsck', root, cwd=work)
    found = read_apfs(root, work)
    wrong = []
    for path in sorted(entries.keys() | found.keys()):
        a, b = entries.get(path), found.get(path)
        keys = ('kind', 'size') if path == '/' else ('kind', 'size', 'uid', 'gid')
        same = a and b and all(a[k] == b[k] for k in keys)
        if same and path != '/' and a['kind'] != 'link':
            same = a['mode'] == b['mode']
        if same and a['kind'] == 'link':
            same = b['target'] == os.readlink(tree + path)
        if not same:
            wrong.append(path)
    require(not wrong, '%d entries differ on the APFS volume: %s' % (len(wrong), ', '.join(wrong[:5])))
    back = os.path.join(work, 'back')
    _, err = run('apfsrw', 'extract', root, '/', back, cwd=work)
    require(' 0 skipped, 0 failed' in err, 'apfsrw extract: ' + err.strip()[:300])
    make_accessible(back)
    compare_tree(back, entries)
    wrong = [p for p, e in entries.items() if e['kind'] == 'file' and not filecmp.cmp(tree + p, back + p, shallow=False)]
    require(not wrong, 'contents differ on the APFS volume: %s' % ', '.join(sorted(wrong)[:5]))


# Commands

@contextlib.contextmanager
def workspace(parent, base):
    """A private directory with the image linked as `image`: no tool sees a path it could parse."""
    work = tempfile.mkdtemp(prefix='.apfs-root-', dir=parent)
    try:
        os.symlink(base, os.path.join(work, 'image'))
        yield work
    finally:
        make_accessible(work)
        shutil.rmtree(work)


def inspect_base(work):
    esp, root = two_partitions(os.path.join(work, 'image'), LINUX_TYPE, 'an ext4 root')
    boot = check_esp('image', esp['offset'], work)
    return esp, root, boot, read_ext4('image', root['offset'], work)


def summary(entries):
    count = lambda kind: sum(e['kind'] == kind for e in entries.values())
    return {'files': count('file'), 'directories': count('dir'), 'symlinks': count('link'),
            'bytes': sum(e['size'] for e in entries.values() if e['kind'] == 'file')}


SCOPE = {'booted': False, 'scope': 'Offline structure check. No guest has booted this image.'}


def check_base(path):
    need_tools(HOST_TOOLS)
    base = regular_file(path)
    with workspace(None, base) as work:
        _, root, boot, entries = inspect_base(work)
        tree = stage('image', root['offset'], entries, work)
        check_root(entries, staged_reader(tree))
    return {'image': str(base), 'kind': 'ext4 base', 'boot': boot, 'root': summary(entries), **SCOPE}


def check_image(path):
    need_tools(HOST_TOOLS + APFS_TOOLS)
    image = regular_file(path)
    with workspace(None, image) as work:
        esp, root = two_partitions(os.path.join(work, 'image'), APFS_TYPE, 'an APFS root')
        boot = check_esp('image', esp['offset'], work)
        nx = container(image, root['offset'], root['size'])
        with open(os.path.join(work, 'root.apfs'), 'xb') as f:
            f.truncate(root['size'])
        copy_range(image, root['offset'], f.name, 0, root['size'])
        run('apfsck', 'root.apfs', cwd=work)
        volume = system_volume('root.apfs', work)
        entries = read_apfs('root.apfs', work)

        def read(path):
            if entries[path]['kind'] == 'link':
                return entries[path]['target'].encode()
            return run('apfsrw', 'cat', 'root.apfs', path, cwd=work)[0].encode()
        check_root(entries, read)
    return {'image': str(image), 'kind': 'APFS root', 'boot': boot, 'container': nx, 'volume': volume,
            'root': summary(entries), **SCOPE}


def prepare(base, output, root_mib=None):
    need_tools(HOST_TOOLS + APFS_TOOLS)
    base = regular_file(base)
    output = Path(output).absolute()
    require(output.parent.is_dir(), '%s is not a directory' % output.parent)
    require(not os.path.lexists(output), '%s exists; only a new file is written' % output)
    before = digest(base)
    with workspace(output.parent, base) as work:
        esp, root, boot, entries = inspect_base(work)
        tree = stage('image', root['offset'], entries, work)
        check_root(entries, staged_reader(tree))
        size = root_mib * MIB if root_mib else root['size'] // MIB * MIB
        make_apfs('root.apfs', size, entries, tree, work)
        verify_apfs('root.apfs', entries, tree, work)
        # the same layout as the pinned image.nix: ESP at 1 MiB, root behind it
        disk = os.path.join(work, 'disk')
        start = -(-(MIB + esp['size']) // MIB) * MIB
        with open(disk, 'xb') as f:
            f.truncate(start + size + MIB)
        script = 'label: gpt\nunit: sectors\nstart=%d, size=%d, type=%s, name="EFI System Partition"\n' \
                 'start=%d, size=%d, type=%s, name="Darwin APFS Root"\n' % (
                     MIB // SECTOR, esp['size'] // SECTOR, ESP_TYPE, start // SECTOR, size // SECTOR, APFS_TYPE)
        run('sfdisk', '-q', '--no-reread', '--no-tell-kernel', 'disk', cwd=work, stdin=script.encode())
        copy_range(base, esp['offset'], disk, MIB, esp['size'])
        copy_range(os.path.join(work, 'root.apfs'), 0, disk, start, size)
        result = check_image(disk)
        require(result['boot'] == boot, 'the EFI partition changed on the way')
        require(digest(base) == before, 'the base image changed while it was read')
        inodes = [e['inode'] for e in entries.values()]
        result.update(image=str(output), sha256=digest(disk), base={'image': str(base), 'sha256': before},
                      hard_links_split=len(inodes) - len(set(inodes)))
        try:
            os.link(disk, output)       # never replaces a file that appeared meanwhile
        except FileExistsError:
            raise Refused('%s appeared meanwhile; left alone' % output) from None
    return result


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--apfs-tools', type=Path, metavar='DIR', help='directory with apfsrw, mkapfs and apfsck (default: PATH)')
    sub = p.add_subparsers(dest='command', required=True)
    for name, text in (('check-base', 'can this ext4 image be converted?'), ('check', 'inspect a prepared APFS image')):
        sub.add_parser(name, help=text).add_argument('image', type=Path)
    s = sub.add_parser('prepare', help='write a new image with an APFS root')
    s.add_argument('--base', type=Path, required=True, help='ext4 QEMU image; only read')
    s.add_argument('--output', type=Path, required=True, help='image to create; must not exist')
    s.add_argument('--root-mib', type=int, help='size of the APFS partition (default: that of the ext4 one)')
    args = p.parse_args(argv)
    if args.apfs_tools:
        os.environ['PATH'] = '%s%s%s' % (args.apfs_tools.resolve(), os.pathsep, os.environ.get('PATH', ''))
    if args.command == 'prepare' and args.root_mib is not None and args.root_mib < 1:
        p.error('--root-mib must be positive')
    try:
        if args.command == 'prepare':
            result = prepare(args.base, args.output, args.root_mib)
        else:
            result = (check_base if args.command == 'check-base' else check_image)(args.image)
    except (Refused, OSError, struct.error, ValueError) as e:
        print('apfs_root: refused: %s' % e, file=sys.stderr)
        return 2
    print(json.dumps(result, indent=1))
    return 0


if __name__ == '__main__':
    sys.exit(main())
