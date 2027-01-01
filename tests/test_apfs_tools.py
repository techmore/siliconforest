# SPDX-License-Identifier: MIT
# Copyright (c) 2026 SiliconForest contributors
"""Create, write and read back disposable APFS images with the apfs-tools package.

SF_APFS_TOOLS=<store path of .#apfs-tools> turns these tests on; without it none are defined, so a
run that lists no ImageTests says nothing about the tools. Every image is a regular file in a new
temporary directory. Nothing is mounted, and no existing volume or device is opened.
"""
import os
from pathlib import Path
import random
import subprocess
import tempfile
import unittest

TOOLS = os.environ.get('SF_APFS_TOOLS')
BLOCK = 4096
BLOCKS = 8192  # 32 MiB, the smallest container mkcontainer makes
SIZES = (0, 1, BLOCK - 1, BLOCK, BLOCK + 1, 3_000_017)


def payload(size):
    return random.Random(size).randbytes(size)


class ImageTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory(prefix='sf-apfs-')
        self.addCleanup(scratch.cleanup)
        self.dir = Path(scratch.name)
        self.image = self.dir / 'disposable.img'

    def run_tool(self, name, *args, data=b'', code=0):
        done = subprocess.run([Path(TOOLS, 'bin', name), *map(str, args)], input=data,
                              capture_output=True, timeout=60)
        self.assertEqual(done.returncode, code, (name, args, done.stderr))
        return done

    def rw(self, *args, **kwargs):
        return self.run_tool('apfsrw', *args, **kwargs).stdout

    def check(self, image=None):
        """apfsck is a separate implementation: 0 and no output means it found nothing wrong."""
        done = self.run_tool('apfsck', '-cuw', image or self.image)
        self.assertEqual(done.stdout + done.stderr, b'')

    def format_mkapfs(self):
        with self.image.open('xb') as f:
            f.truncate(BLOCKS * BLOCK)
        self.run_tool('mkapfs', '-L', 'SFTEST', self.image)

    def write_and_read(self):
        self.check()
        self.rw('mkdir', self.image, '/dir')
        for size in SIZES:
            self.rw('write', self.image, f'/dir/{size}', data=payload(size))
            self.check()
        self.rw('symlink', self.image, '/link', 'dir/1')
        self.check()
        for size in SIZES:
            self.assertEqual(self.rw('cat', self.image, f'/dir/{size}'), payload(size))
        names = [line.split(b'\t')[2] for line in self.rw('ls', self.image, '/dir').splitlines()]
        self.assertCountEqual(names, [str(size).encode() for size in SIZES])
        self.assertIn(b"'SFTEST'", self.rw('info', self.image))

    def test_mkcontainer_write_and_read_back(self):
        self.rw('mkcontainer', self.image, BLOCKS, 'SFTEST')
        self.assertEqual(self.image.stat().st_size, BLOCKS * BLOCK)
        self.write_and_read()

    def test_mkapfs_write_and_read_back(self):
        self.format_mkapfs()
        self.write_and_read()

    def test_remove_and_refuse_overwrite(self):
        self.rw('mkcontainer', self.image, BLOCKS, 'SFTEST')
        self.rw('write', self.image, '/keep', data=b'first')
        self.rw('write', self.image, '/keep', data=b'second', code=1)
        self.assertEqual(self.rw('cat', self.image, '/keep'), b'first')
        self.rw('write', self.image, '/gone', data=payload(BLOCK * 3))
        self.rw('rm', self.image, '/gone')
        self.rw('cat', self.image, '/gone', code=1)
        self.assertEqual(self.rw('cat', self.image, '/keep'), b'first')
        self.check()

    def test_populate_and_extract(self):
        source, out = self.dir / 'source', self.dir / 'out'
        (source / 'a/b').mkdir(parents=True)
        for size in SIZES:
            (source / 'a/b' / str(size)).write_bytes(payload(size))
        (source / 'run').write_bytes(b'#!/bin/sh\n')
        (source / 'run').chmod(0o755)
        (source / 'link').symlink_to('a/b/1')
        self.format_mkapfs()
        self.rw('populate', self.image, source)
        self.check()
        self.rw('role', self.image, 'system')
        self.check()
        self.assertIn(b'role 0x1 ', self.rw('info', self.image))
        self.rw('extract', self.image, '/', out)
        for size in SIZES:
            self.assertEqual((out / 'a/b' / str(size)).read_bytes(), payload(size))
        self.assertEqual(os.readlink(out / 'link'), 'a/b/1')
        modes = {line.split()[-1]: line.split()[1] for line in self.rw('manifest', self.image).splitlines()}
        self.assertEqual(modes[b'/run'], b'000755')

    def test_container_inside_a_larger_file(self):
        """FILE@@OFFSET, as for a partition in a disk image, leaves the rest of the file alone."""
        edge = payload(1 << 20)
        with self.image.open('xb') as f:
            f.write(edge)
            f.seek(len(edge) + BLOCKS * BLOCK)
            f.write(edge)
        part = f'{self.image}@@{len(edge)}'
        self.rw('mkcontainer', part, BLOCKS, 'SFTEST')
        self.rw('write', part, '/file', data=payload(SIZES[-1]))
        self.assertEqual(self.rw('cat', part, '/file'), payload(SIZES[-1]))
        whole = self.image.read_bytes()
        self.assertEqual(whole[:len(edge)], edge)
        self.assertEqual(whole[len(edge) + BLOCKS * BLOCK:], edge)
        alone = self.dir / 'partition.img'
        alone.write_bytes(whole[len(edge):-len(edge)])
        self.check(alone)

    def test_failures_are_reported(self):
        self.rw('mkcontainer', self.image, BLOCKS - 1, 'SFTEST', code=1)
        self.assertFalse(self.image.exists())
        self.rw('mkcontainer', self.image, BLOCKS, 'SFTEST')
        self.rw('write', self.image, '/keep', data=b'kept')
        self.rw('write', self.image, '/large', data=bytes(BLOCKS * BLOCK), code=1)
        self.assertEqual(self.rw('cat', self.image, '/keep'), b'kept')
        self.check()

    def test_checker_rejects_a_damaged_image(self):
        self.rw('mkcontainer', self.image, BLOCKS, 'SFTEST')
        self.check()
        with self.image.open('r+b') as f:
            f.seek(100)
            f.write(b'X')
        self.assertIn(b'bad checksum', self.run_tool('apfsck', '-cuw', self.image, code=1).stdout)


if not TOOLS:
    del ImageTests


if __name__ == '__main__':
    unittest.main()
