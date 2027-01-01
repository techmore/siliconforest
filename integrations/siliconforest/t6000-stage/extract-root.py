#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Copy a SiliconForest virt-minimal Darwin ext4 partition for offline md0 tests.

Requires Python 3.11+, util-linux sfdisk and e2fsprogs. No mounts, loop
devices or root privileges. Existing outputs are never replaced.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import struct
import subprocess
import tempfile


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def verify(image):
    subprocess.run(['e2fsck', '-fn', image], check=True, stdout=subprocess.DEVNULL)
    data = subprocess.check_output(['debugfs', '-R', 'cat /sbin/launchd', image])
    require(len(data) >= 32 and struct.unpack_from('<II4xI', data) == (0xfeedfacf, 0x100000c, 2),
            'Expected an ARM64 Mach-O executable at /sbin/launchd')
    return hashlib.sha256(data).hexdigest()


def extract(image, output):
    require(image.is_file(), 'Expected a regular disk image file')
    require(not os.path.lexists(output), 'Output already exists')
    table = json.loads(subprocess.check_output(['sfdisk', '--json', image]))['partitiontable']
    require(table['label'] == 'gpt' and table['unit'] == 'sectors', 'Expected a GPT disk')
    roots = [p for p in table['partitions'] if p.get('name') == 'Darwin ext4 Root' and
             p['type'].upper() == '0FC63DAF-8483-4772-8E79-3D69D8477DE4']
    require(len(roots) == 1, 'Expected one Darwin ext4 Root partition')
    start = roots[0]['start'] * table['sectorsize']
    size = roots[0]['size'] * table['sectorsize']
    require(size == 512 << 20 and start > 0 and start + size <= image.stat().st_size,
            'Expected the 512 MiB virt-minimal root within the disk image')
    with tempfile.TemporaryDirectory(dir=output.parent) as temp:
        copy = Path(temp) / 'root.ext4'
        with image.open('rb') as src, copy.open('xb') as dst:
            src.seek(start)
            for _ in range(size >> 20):
                chunk = src.read(1 << 20)
                require(len(chunk) == 1 << 20, 'Short partition read')
                dst.write(chunk)
        launchd = verify(copy)
        subprocess.run(['resize2fs', copy, '368M'], check=True, stdout=subprocess.DEVNULL)
        require(copy.stat().st_size == 368 << 20, 'Unexpected resized length')
        require(launchd == verify(copy), 'launchd changed during resize')
        with copy.open('rb') as disk:
            digest = hashlib.file_digest(disk, 'sha256').hexdigest()
        copy.chmod(0o400)
        os.link(copy, output)
    return dict(path=str(output), partition_offset=start, bytes=output.stat().st_size,
                sha256=digest, launchd_arm64_sha256=launchd, hardware_boot_observed=False)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('image', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    try:
        print(json.dumps(extract(args.image.resolve(), args.output.absolute()), indent=2))
    except (ValueError, OSError, KeyError, subprocess.SubprocessError) as error:
        parser.exit(1, f'Extraction failed: {error}\n')
