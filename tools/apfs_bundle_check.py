#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Exercise Mac bundle storage on a new temporary APFS volume, without mounting it.

Example (the input is copied as bytes, never executed):
  python3 tools/apfs_bundle_check.py --writer ./apfs-tools/bin/apfsrw \
    --checker ./checker/bin/apfsck --emulator qemu-x86_64 ./sfpcmcap/usr/bin/sfpcmcap

On Linux with 16 KiB pages use the x86_64 apfsprogs build under qemu-x86_64.
For a 4 KiB host with native apfsck, omit --emulator. A pass checks file
contents and metadata, not signing, application launch or APFS root boot.
"""
import argparse
import hashlib
from pathlib import Path
import subprocess
import tempfile


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--writer', default='apfsrw')
    parser.add_argument('--checker', default='apfsck')
    parser.add_argument('--emulator')
    parser.add_argument('binary', type=Path)
    args = parser.parse_args()
    if not args.binary.is_file() or not 0 < args.binary.stat().st_size <= 16 << 20:
        parser.error('expected a regular executable fixture up to 16 MiB')
    binary = args.binary.read_bytes()
    checker = ([args.emulator] if args.emulator else []) + [args.checker]
    with tempfile.TemporaryDirectory() as tmp:
        image = Path(tmp) / 'test.apfs'

        def run(op, *params, data=b''):
            return subprocess.check_output([args.writer, op, image, *params],
                                           input=data, timeout=60)

        run('mkcontainer', '32768', 'BundleTest')
        subprocess.run([*checker, image], check=True, timeout=60)
        root = '/Applications/Probe.app/Contents'
        for directory in ['/Applications', '/Applications/Probe.app', root,
                          root + '/MacOS', root + '/Resources']:
            run('mkdir', directory)
        exe = root + '/MacOS/Probe'
        resource = root + '/Resources/data'
        link = root + '/Current'
        run('write', exe, data=binary)
        run('chmod', exe, '755')
        run('symlink', link, 'Resources')
        for index, payload in enumerate((bytes(range(256)) * 513, b'updated\x00resource')):
            if index:  # The CLI write command only creates new files.
                run('rm', resource)
            run('write', resource, data=payload)
            if run('cat', exe) != binary or run('cat', resource) != payload:
                raise RuntimeError('file content mismatch after reopen')
            entries = {row[-1]: row for row in (line.split() for line in
                       run('manifest', '/', '--hash').decode().splitlines())}
            if entries[exe][:2] != ['-', '000755'] or entries[link][0] != 'l' or entries[link][-2] != 'Resources':
                raise RuntimeError('executable mode or symlink mismatch')
            subprocess.run([*checker, image], check=True, timeout=60)
        print('APFS bundle storage passed, executable SHA-256', hashlib.sha256(binary).hexdigest())


if __name__ == '__main__':
    main()
