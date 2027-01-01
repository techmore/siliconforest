#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Run the audio probe instead of the desktop on a private copy of a built QEMU image."""
import argparse
from pathlib import Path
import subprocess
import sys
import tempfile

AUDIO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(AUDIO.parents[3] / 'release'))
smoke = __import__('qemu-smoke')


def prepare(image, tool, disk):
    if not image.is_file() or not tool.is_file():
        raise ValueError('Expected a regular desktop image and sfpcmcap binary')
    with disk.open('xb'):
        pass
    subprocess.run(['cp', '--reflink=auto', '--sparse=always', '--', image, disk], check=True)
    disk.chmod(0o600)
    # The release's launchd job runs this path once with stdout and stderr on the console.
    smoke.write_root(disk, {
        '/usr/bin/qemu-desktop-session': (AUDIO / 'guest/qemu-sysaudio-capture.sh', True),
        '/usr/bin/sfpcmcap': (tool, True),
    })
    offset, _ = smoke.partitions(disk)[1]
    subprocess.run(['e2fsck', '-fn', f'{disk}?offset={offset}'], check=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('image', type=Path)
    parser.add_argument('tool', type=Path)
    parser.add_argument('runner', type=Path)
    parser.add_argument('out', type=Path, help='new directory for logs and result.json')
    args = parser.parse_args()
    args.out.mkdir(mode=0o700, parents=True, exist_ok=False)
    with tempfile.TemporaryDirectory(dir=args.out) as work:
        disk = Path(work) / 'probe.img'
        prepare(args.image.resolve(), args.tool.resolve(), disk)
        result = subprocess.run([args.runner.resolve(), '--image', disk, '--out', args.out,
                                 '--begin', 'SFQC_BEGIN', '--up', 'SFQC_BEGIN',
                                 '--end', 'SFQC_END', '--passed', 'SFQC_PASS',
                                 '--shot-every', '0', '--timeout', '600'])
        (args.out / 'system-overlay.qcow2').unlink(missing_ok=True)
        return result.returncode


if __name__ == '__main__':
    sys.exit(main())
