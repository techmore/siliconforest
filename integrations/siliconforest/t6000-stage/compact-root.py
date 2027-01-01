#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Offline process-1 diagnostic. Only the Mach-O closure and minimal directories.
No launch services, shell, GUI or persistent filesystem. Never mounts the image.
Usage: python3 -B compact-root.py root.ext4 compact.ext4
Needs e2fsprogs, fakeroot, llvm-objdump and gzip on PATH.
"""
import argparse
import hashlib
import os
from pathlib import Path
import re
import stat
import subprocess as sp
import tempfile


def require(ok, message):
    if not ok:
        raise ValueError(message)


def read(image, command):
    return sp.check_output(['debugfs', '-R', command, image], stderr=sp.PIPE)


def extract(image, tree):
    queue = ['/sbin/launchd', '/usr/lib/dyld', '/usr/lib/libobjc.A.dylib']
    seen = set()
    while queue:
        name = queue.pop()
        if name in seen:
            continue
        require(re.fullmatch(r'/(sbin/launchd|usr/lib/[A-Za-z0-9_./+-]+)', name)
                and '..' not in name.split('/'), 'Unsupported library path: ' + name)
        seen.add(name)
        path = tree / name[1:]
        path.parent.mkdir(parents=True, exist_ok=True)
        info = read(image, 'stat ' + name).decode()
        link = re.search(r'Fast link dest: "([A-Za-z0-9_.+-]+)"', info)
        if link:
            target = link.group(1)
            require(target not in ('.', '..'), 'Bad library symlink')
            path.symlink_to(target)
            queue.append(str(Path(name).with_name(target)))
            continue
        require('Type: regular' in info, 'Missing file ' + name)
        data = read(image, 'cat ' + name)
        require(data[:8] == bytes.fromhex('cffaedfe0c000001'), 'Expected ARM64 Mach-O ' + name)
        path.write_bytes(data)
        path.chmod(0o755)
        libs = sp.check_output(['llvm-objdump', '--macho', '--dylibs-used', path], text=True)
        queue.extend(re.findall(r'^\s+(\S+) \(compatibility version', libs, re.M))
    for name in seen:
        require((tree / name[1:]).is_file(), 'Dangling path: ' + name)
    return seen


def build(source, dest):
    require(stat.S_ISREG(source.lstat().st_mode), 'Expected a regular ext4 file')
    require(not os.path.lexists(dest), 'Output exists')
    with tempfile.TemporaryDirectory(dir=dest.parent) as td:
        tree = Path(td) / 'root'
        tree.mkdir()
        files = extract(source, tree)
        for item in ('dev', 'etc', 'var/db', 'var/log', 'var/run', 'var/root', 'private/tmp',
                     'private/var/run', 'System/Library/LaunchDaemons', 'Library/LaunchDaemons'):
            (tree / item).mkdir(parents=True, exist_ok=True)
        (tree / 'private/tmp').chmod(0o1777)
        (tree / 'var/root').chmod(0o700)
        (tree / 'tmp').symlink_to('private/tmp')
        for item in ('passwd', 'group', 'hosts', 'ttys'):
            data = read(source, 'cat /etc/' + item)
            require(data, 'Missing /etc/' + item)
            (tree / 'etc' / item).write_bytes(data)
        image = Path(td) / 'root.ext4'
        with image.open('xb') as output:
            output.truncate(80 << 20)
        sp.run(['fakeroot', 'sh', '-ec',
                'chown -hR 0:0 "$1"; mke2fs -q -t ext4 -b 4096 -I 256 -m 0 '
                '-O metadata_csum,64bit,metadata_csum_seed,^orphan_file '
                '-E root_owner=0:0 -L sf-pid1 -d "$1" "$2"', 'sh', tree, image],
               check=True, env=dict(os.environ, TMPDIR=td))
        sp.run(['e2fsck', '-fn', image], check=True)
        for name in files:
            path = tree / name[1:]
            if path.is_symlink():
                require(('Fast link dest: "' + os.readlink(path) + '"').encode()
                        in read(image, 'stat ' + name), 'Bad link ' + name)
            else:
                require(read(image, 'cat ' + name) == path.read_bytes(), 'Changed bytes ' + name)
        launchd = read(image, 'cat /sbin/launchd')
        require(launchd == read(source, 'cat /sbin/launchd'), 'Changed launchd')
        size = len(sp.check_output(['gzip', '-n', '-6', '-c', image]))
        require(size < 42 << 20, 'Compressed image exceeds diagnostic budget')
        image.chmod(0o400)
        os.link(image, dest)
        print('launchd SHA256', hashlib.sha256(launchd).hexdigest())
        print('Mach-O paths', len(files), 'gzip bytes', size, 'raw bytes', dest.stat().st_size)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    build(args.source.absolute(), args.output.absolute())
