# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Chris Kearney and the SiliconForest contributors
"""Offline VM disk check, on small temporary GPT/ext4 files made here.

FilesystemTests need e2fsprogs (mke2fs, debugfs, e2fsck); Qcow2Tests need qemu-img too. Without
those programs the classes are not defined, so a run that does not list them did not test that.
"""
import contextlib
import fcntl
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import stat
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
import uuid
import zlib

from tools import sf_disk_check as check
from tools.lab import ValidationError

MIB = 1 << 20
ESP = 'c12a7328-f81f-11d2-ba4b-00a0c93ec93b'
LINUX = '0fc63daf-8483-4772-8e79-3d69d8477de4'
SEARCH = os.environ.get('PATH', '') + ':/usr/sbin:/sbin'
E2FS = {name: shutil.which(name, path=SEARCH) for name in ('mke2fs', 'debugfs', 'e2fsck')}
QEMU_IMG = shutil.which('qemu-img', path=SEARCH)
# What release/image.nix gives the root, apart from size and identity.
RELEASE = ['-t', 'ext4', '-b', '4096', '-I', '256', '-O', '^orphan_file,metadata_csum,64bit,metadata_csum_seed']


def gpt_disk(path, parts, sector=512):
    """A disk file with a primary GPT; parts are (type, start MiB, MiB, contents or None)."""
    table = bytearray(128 * 128)
    total = max(start + size for _, start, size, _ in parts) + 1
    for index, (kind, start, size, _) in enumerate(parts):
        first = start * MIB // sector
        struct.pack_into('<16s16sQQ', table, index * 128, uuid.UUID(kind).bytes_le, uuid.uuid4().bytes_le,
                         first, first + size * MIB // sector - 1)
    last = total * MIB // sector
    fields = [b'EFI PART', 0x10000, 92, 0, 0, 1, last - 1, 2 + len(table) // sector, last - 34,
              uuid.uuid4().bytes_le, 2, 128, 128, zlib.crc32(table)]
    layout = '<8sIIIIQQQQ16sQIII'
    fields[3] = zlib.crc32(struct.pack(layout, *fields))
    with open(path, 'wb') as out:
        out.truncate(total * MIB)
        out.seek(sector)
        out.write(struct.pack(layout, *fields))
        out.seek(2 * sector)
        out.write(table)
        for _, start, _, contents in parts:
            if contents:
                out.seek(start * MIB)
                out.write(contents)
    return path


def qcow2_header(backing=b'', kind=b'raw', incompatible=0, crypt=0):
    """A version 3 header, enough for the chain checks that come before any conversion."""
    name = 512 if backing else 0
    head = struct.pack('>4sIQIIQIIQQIIQQQQII', b'QFI\xfb', 3, name, len(backing), 16, MIB, crypt, 1,
                       65536, 131072, 1, 0, 0, incompatible, 0, 0, 4, 104)
    if kind:
        head += struct.pack('>II', 0xE2792ACA, len(kind)) + kind.ljust((len(kind) + 7) // 8 * 8, b'\0')
    return (head + bytes(8)).ljust(512, b'\0') + backing.ljust(65536 - 512, b'\0')


def state(path):
    info = path.stat()
    return hashlib.sha256(path.read_bytes()).hexdigest(), info.st_size, info.st_mtime_ns, info.st_ctime_ns, info.st_mode


class Case(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory(prefix='sf-disk-check-test-')
        self.addCleanup(work.cleanup)
        self.work = Path(work.name).resolve()

    def refused(self, path, message, **options):
        before = state(path) if path.is_file() and not path.is_symlink() else None
        with self.assertRaisesRegex(ValidationError, message):
            check.check(path, work_dir=self.work, **options)
        if before:
            self.assertEqual(state(path), before)

    def file(self, name, data):
        path = self.work / name
        path.write_bytes(data)
        return path


class RefusalTests(Case):
    def test_block_device_is_refused_before_it_is_opened(self):
        device = os.stat_result((stat.S_IFBLK | 0o660, 1, 1, 1, 0, 6, 0, 0, 0, 0))
        with mock.patch.object(Path, 'lstat', return_value=device), mock.patch.object(os, 'open') as opened:
            with self.assertRaisesRegex(ValidationError, 'regular non-symlink'):
                check.check(Path('/dev/sda'))
        opened.assert_not_called()

    def test_other_file_types_are_refused(self):
        os.mkfifo(self.work / 'fifo')
        (self.work / 'device-link').symlink_to('/dev/null')
        (self.work / 'disk-link').symlink_to(self.file('disk', b'x'))
        for path in (Path('/dev/null'), self.work, self.work / 'fifo', self.work / 'device-link',
                     self.work / 'disk-link', self.work / 'absent'):
            with self.subTest(path=path):
                self.refused(path, 'regular non-symlink|Cannot inspect')

    def test_gpt_damage_is_refused(self):
        good = gpt_disk(self.work / 'good', [(ESP, 1, 1, None)])
        self.refused(good, 'No ext4 partition')
        self.refused(good, 'No such partition', partition=2)
        for offset, message in ((0x200 + 40, 'header is damaged'), (0x400 + 33, 'table is damaged'), (0x200, 'No GPT')):
            data = bytearray(good.read_bytes())
            data[offset] ^= 0xFF
            self.refused(self.file('bad', data), message)
        self.refused(self.file('empty', b''), 'No GPT')
        self.refused(self.file('cut', good.read_bytes()[:3 * MIB // 2]), 'outside the disk')
        self.refused(gpt_disk(self.work / 'overlap', [(ESP, 1, 2, None), (LINUX, 2, 2, None)]), 'overlap')

    def test_linux_partition_without_superblock_is_not_skipped(self):
        report = check.check(gpt_disk(self.work / 'disk', [(ESP, 1, 1, None), (LINUX, 2, 1, None)]))
        self.assertEqual((report['verdict'], report['partitions_not_checked']), ('NOT_CHECKED', [1]))
        self.assertEqual(report['filesystems'][0]['reasons'], ['no ext4 superblock'])

    def test_qcow2_chain_follows_only_regular_files(self):
        for backing, message in ((b'/dev/null', 'regular non-symlink'), (b'nbd://localhost/x', 'not a plain path'),
                                 (b'json:{"driver":"host_device"}', 'not a plain path'), (b'absent', 'Cannot inspect'),
                                 (b'overlay', 'too long|in process|not qcow2')):
            with self.subTest(backing=backing):
                kind = b'qcow2' if backing == b'overlay' else b'raw'
                self.refused(self.file('overlay', qcow2_header(backing, kind)), message)
        for options, message in (({'incompatible': 4}, 'external data'), ({'incompatible': 2}, 'corrupt'),
                                 ({'crypt': 2}, 'encrypted'), ({'backing': b'x', 'kind': b'host_device'}, 'backing format'),
                                 ({'backing': b'x', 'kind': b''}, 'backing format')):
            with self.subTest(options=options):
                self.refused(self.file('overlay', qcow2_header(**options)), message)
        self.refused(self.file('overlay', qcow2_header()[:60]), 'truncated')


class InUseTests(Case):
    def setUp(self):
        super().setUp()
        self.disk = gpt_disk(self.work / 'disk', [(ESP, 1, 1, None)])
        self.fd = os.open(self.disk, os.O_RDONLY)
        self.addCleanup(os.close, self.fd)

    def in_use(self, backing=False):
        try:
            check.refuse_in_use(self.disk, self.fd, backing)
        except ValidationError as exc:
            return str(exc)
        return None

    def hold(self, mode, byte=None, kind=fcntl.F_RDLCK):
        """Keep the disk open in another process, with an open-file-description lock as QEMU takes."""
        code = ('import fcntl, os, struct, sys\n'
                'fd = os.open(sys.argv[1], int(sys.argv[2]))\n'
                'if sys.argv[3] != "None":\n'
                '    fcntl.fcntl(fd, fcntl.F_OFD_SETLK, struct.pack("hhqqi4x", int(sys.argv[4]), 0, int(sys.argv[3]), 1, 0))\n'
                'print("ready", flush=True); sys.stdin.read()')
        child = subprocess.Popen([sys.executable, '-c', code, str(self.disk), str(mode), str(byte), str(kind)],
                                 stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        self.addCleanup(child.communicate)
        self.assertEqual(child.stdout.readline(), b'ready\n')

    def test_stopped_disk(self):
        self.assertIsNone(self.in_use())
        self.assertIsNone(self.in_use(backing=True))

    def test_open_in_another_process(self):
        self.hold(os.O_RDONLY)
        self.assertIn('is open in process', self.in_use())
        self.assertIsNone(self.in_use(backing=True))    # a shared base image may have readers
        self.refused(self.disk, 'is open in process')

    def test_writer_of_a_backing_file(self):
        self.hold(os.O_RDWR)
        self.assertIn('is open in process', self.in_use(backing=True))

    def test_qemu_locks_show_without_proc(self):
        with mock.patch.object(check, 'PROC', self.work / 'no-proc'):
            self.hold(os.O_RDONLY, 100)
            self.assertIn('is locked', self.in_use())
            self.assertIsNone(self.in_use(backing=True))
            self.hold(os.O_RDONLY, 101)
            self.assertIn('is locked', self.in_use(backing=True))

    def test_exclusive_lock_on_a_backing_file(self):
        with mock.patch.object(check, 'PROC', self.work / 'no-proc'):
            self.hold(os.O_RDWR, 7, fcntl.F_WRLCK)
            self.assertIn('is locked', self.in_use(backing=True))

    def test_loop_device(self):
        loop = self.work / 'block/loop3/loop'
        loop.mkdir(parents=True)
        (loop / 'backing_file').write_text(f'{self.disk}\n')
        with mock.patch.object(check, 'SYS_BLOCK', self.work / 'block'):
            self.assertIn('attached to loop3', self.in_use())


if all(E2FS.values()):
    class FilesystemTests(Case):
        def e2fs(self, name, *args, allowed=(0,)):
            result = subprocess.run([E2FS[name], *map(str, args)], capture_output=True, text=True, check=False)
            self.assertIn(result.returncode, allowed, result.stderr)
            return result.stdout

        def filesystem(self, *commands, mib=8):
            """An ext4 image with some files, then changed by debugfs commands."""
            path = self.work / 'fs.ext4'
            path.unlink(missing_ok=True)
            tree = self.work / 'tree'
            (tree / 'directory').mkdir(parents=True, exist_ok=True)
            (tree / 'file').write_bytes(b'content' * 2000)
            self.e2fs('mke2fs', '-q', *RELEASE, '-d', tree, path, f'{mib}M')
            for command in commands:
                self.e2fs('debugfs', '-w', '-R', command, path)
            return path.read_bytes()

        def disk(self, *commands, sector=512):
            return gpt_disk(self.work / 'disk.img', [(ESP, 1, 1, None), (LINUX, 2, 8, self.filesystem(*commands))], sector)

        def verdict(self, path, **options):
            """Check a disk and require that nothing about the file changed."""
            before, names = state(path), sorted(self.work.iterdir())
            report = check.check(path, work_dir=self.work, **options)
            self.assertEqual(state(path), before)
            self.assertEqual(sorted(self.work.iterdir()), names)
            return report

        def test_clean_disk_with_both_sector_sizes(self):
            for sector in (512, 4096):
                with self.subTest(sector=sector):
                    disk = self.disk(sector=sector)
                    disk.chmod(0o444)
                    report = self.verdict(disk)
                    self.assertEqual((report['verdict'], report['partitions_not_checked']), ('CLEAN', [1]))
                    self.assertEqual(report['filesystems'][0]['e2fsck_rc'], 0)
                    disk.unlink()

        def test_damage_is_reported_and_left_alone(self):
            result = self.verdict(self.disk('clri /file'))['filesystems'][0]
            self.assertEqual(result['verdict'], 'FAILED')
            self.assertTrue(result['e2fsck_rc'] & 4)
            self.assertEqual(result['notes'], [])

        def test_issue_61_unused_inode_count(self):
            count = self.e2fs('debugfs', '-R', 'show_super_stats -h', self.work / 'fs.ext4') if self.filesystem() else ''
            per_group = next(line.split()[-1] for line in count.splitlines() if line.startswith('Inodes per group'))
            result = self.verdict(self.disk(f'set_block_group 0 itable_unused {per_group}',
                                            'set_block_group 0 checksum calc'))['filesystems'][0]
            self.assertEqual(result['verdict'], 'FAILED')
            self.assertIn('issue #61', result['notes'][0])

        def test_unclosed_filesystem_is_neither_clean_nor_failed(self):
            incompat = struct.unpack_from('<I', self.filesystem(), 1024 + 96)[0]
            for command, reason in ((f'set_super_value feature_incompat {incompat | 4}', 'journal needs recovery'),
                                    ('set_super_value state 0', 'not marked clean')):
                with self.subTest(command=command):
                    result = self.verdict(self.disk(command))['filesystems'][0]
                    self.assertEqual(result['verdict'], 'UNSETTLED')
                    self.assertIn(reason, result['reasons'][0])

        def test_recorded_errors_and_size_fail(self):
            result = self.verdict(self.disk('set_super_value state 3'))['filesystems'][0]
            self.assertEqual((result['verdict'], result['reasons'][-1]), ('FAILED', 'the superblock records errors'))
            short = gpt_disk(self.work / 'short', [(LINUX, 1, 4, None), (ESP, 5, 8, None)])
            with open(short, 'r+b') as out:
                out.seek(MIB)
                out.write(self.filesystem())
            result = self.verdict(short)['filesystems'][0]
            self.assertEqual(result['verdict'], 'FAILED')
            self.assertIn('the filesystem is larger than its partition', result['reasons'])

        def test_orphan_list_is_explained(self):
            self.filesystem()
            shown = self.e2fs('debugfs', '-R', 'stat /file', self.work / 'fs.ext4')
            inode = shown.split('Inode:')[1].split()[0]
            # A file deleted while open: no name, no links, still allocated, on the list.
            result = self.verdict(self.disk('unlink /file', f'set_inode_field <{inode}> links_count 0',
                                            f'set_super_value last_orphan {inode}'))['filesystems'][0]
            self.assertEqual(result['verdict'], 'FAILED')
            # e2fsprogs 1.47.4 identifies the affected inode directly.
            self.assertTrue(any('orphaned inode list' in line or
                                f'Deleted inode {inode} has zero dtime' in line
                                for line in result['e2fsck_output']), result['e2fsck_output'])
            self.assertIn('orphan list', result['notes'][0])

        def test_unusable_superblock_is_not_clean(self):
            disk = self.disk()
            with open(self.work / 'disk.img', 'r+b') as out:
                out.seek(2 * MIB + 1024 + 0x3FC)    # s_checksum
                out.write(b'\0\0\0\0')
            self.assertNotEqual(self.verdict(disk)['verdict'], 'CLEAN')

        def test_worst_filesystem_decides(self):
            good, bad = self.filesystem(), self.filesystem('clri /file')
            disk = gpt_disk(self.work / 'disk.img', [(LINUX, 1, 8, good), (LINUX, 9, 8, bad)])
            self.assertEqual(self.verdict(disk)['verdict'], 'FAILED')
            self.assertEqual(self.verdict(disk, partition=1)['verdict'], 'CLEAN')

        def test_disk_used_during_the_check_gives_no_result(self):
            disk = self.disk()
            real = check.run

            def touched(*args):
                result = real(*args)
                os.utime(disk)
                return result
            with mock.patch.object(check, 'run', touched), self.assertRaisesRegex(ValidationError, 'discarded'):
                check.check(disk)

        def test_exit_status_and_output(self):
            disk = self.disk('clri /file')
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(check.main([str(disk)]), 1)
            self.assertTrue(out.getvalue().endswith('\nFAILED\n'))
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(check.main(['--json', str(self.disk())]), 0)
            self.assertEqual(json.loads(out.getvalue())['verdict'], 'CLEAN')
            with contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(check.main(['/dev/null']), 2)

    if QEMU_IMG:
        class Qcow2Tests(FilesystemTests):
            """Every filesystem test again on an overlay, and what only an overlay can do."""

            def disk(self, *commands, sector=512):
                base = super().disk(*commands, sector=sector)
                overlay = self.work / 'overlay.qcow2'
                overlay.unlink(missing_ok=True)
                self.create(overlay, base, 'raw')
                return overlay

            def create(self, path, base, kind):
                subprocess.run([QEMU_IMG, 'create', '-q', '-f', 'qcow2', '-F', kind, '-b', base.name, str(path)],
                               cwd=self.work, check=True)

            def test_damage_only_in_the_overlay(self):
                good = gpt_disk(self.work / 'good', [(LINUX, 1, 8, self.filesystem())])
                bad = gpt_disk(self.work / 'bad', [(LINUX, 1, 8, self.filesystem('clri /file'))])
                overlay, second = self.work / 'overlay.qcow2', self.work / 'second.qcow2'
                self.create(overlay, bad, 'raw')
                subprocess.run([QEMU_IMG, 'rebase', '-q', '-f', 'qcow2', '-F', 'raw', '-b', 'good', str(overlay)],
                               cwd=self.work, check=True)
                self.create(second, overlay, 'qcow2')
                before = state(good)
                self.assertEqual(self.verdict(good)['verdict'], 'CLEAN')
                for disk in (overlay, second):
                    self.assertEqual(self.verdict(disk)['verdict'], 'FAILED')
                self.assertEqual(state(good), before)

            def test_no_room_for_the_copy(self):
                usage = shutil.disk_usage(self.work)._replace(free=4096)
                with mock.patch.object(check.shutil, 'disk_usage', return_value=usage):
                    self.refused(self.disk(), 'use --work-dir')


if __name__ == '__main__':
    unittest.main()
