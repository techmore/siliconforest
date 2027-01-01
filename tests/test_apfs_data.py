# SPDX-License-Identifier: MIT
# Copyright (c) 2026 SiliconForest contributors
"""The APFS data-disk test of the QEMU guest (integrations/siliconforest/qemu-dev/apfs-data).

Host-only: no QEMU, guest or mount. The guest script runs in the host's shells against fixture
device files and fake mount commands, so a PASS here says nothing about Darwin's APFS driver.
SF_APFS_TOOLS=<dir with mkapfs, apfsrw> adds the real image tools; mke2fs and debugfs on PATH
add the staging test."""
import argparse
import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HERE = Path(__file__).resolve().parents[1] / 'integrations/siliconforest/qemu-dev/apfs-data'
spec = importlib.util.spec_from_file_location('apfs_data', HERE / 'apfs_data.py')
apfs = importlib.util.module_from_spec(spec)
spec.loader.exec_module(apfs)

NONCE = '0123456789abcdef' * 2
SHELLS = [s for s in ('sh', 'bash', 'dash', 'zsh') if shutil.which(s)]
REAL_TOOLS = os.environ.get('SF_APFS_TOOLS')

# A container header and a sidecar directory stand in for APFS.
MKAPFS = '''#!%s
import struct, sys, uuid, os
path = sys.argv[-1]; u = uuid.UUID(sys.argv[sys.argv.index('-U') + 1])
with open(path, 'r+b') as f:
    f.write(bytes(32) + struct.pack('<4sIQ', b'NXSB', 4096, os.stat(path).st_size // 4096) + bytes(24) + u.bytes)
'''
APFSRW = '''#!%s
import sys, os
action, image, name = sys.argv[1:4]
side = image + '.files'; path = side + '/' + name.strip('/').replace('/', '_')
if action == 'write':
    os.makedirs(side, exist_ok=True); open(path, 'wb').write(sys.stdin.buffer.read())
elif os.path.exists(path):
    sys.stdout.buffer.write(open(path, 'rb').read())
else:
    sys.exit('apfsrw: cat: not found')
'''

MOUNT = '''#!/bin/sh
# no arguments: the table. Otherwise -t apfs NODE DIR: DIR becomes a link to the volume's files.
state=@STATE@; fault=$(cat "$state/fault")
if [ $# = 0 ]; then cat "$state/table"; exit 0; fi
echo "$4" >> "$state/mounts"
[ "$fault" = mount ] && exit 1
count=$(wc -l < "$state/mounts")
[ "$fault" = remount ] && [ "$count" -gt 1 ] && exit 1
type=apfs; [ "$fault" = type ] && type=ext4
rmdir "$4" && ln -s "$state/volume" "$4" && echo "$3 on $4 ($type, local)" >> "$state/table"
'''.replace('echo "$4" >>', 'echo "$3" >>')
UMOUNT = '''#!/bin/sh
state=@STATE@; fault=$(cat "$state/fault")
[ "$fault" = umount ] && exit 1
rm "$1" && mkdir "$1" && grep -vF " on $1 (" "$state/table" > "$state/new"; mv "$state/new" "$state/table"
[ "$fault" = lost ] && : > "$state/volume/guest/marker"
[ "$fault" = under ] && : > "$1/host-token"
exit 0
'''


def container(blocks=16384, unique=b'\x11' * 16):
    return (bytes(32) + struct.pack('<4sIQ', b'NXSB', 4096, blocks) + bytes(24) + unique).ljust(4096, b'\0')


def executable(path, text):
    path.write_text(text)
    path.chmod(0o755)


class Temporary(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.dir = Path(directory.name).resolve()


@unittest.skipUnless(SHELLS, 'no shell')
class GuestScript(Temporary):
    TOKEN = b'token\n'

    def setUp(self):
        super().setUp()
        self.reset()

    def reset(self):
        for child in self.dir.iterdir():
            shutil.rmtree(child)
        self.dev, self.state, self.bin = (self.dir / n for n in ('dev', 'state', 'bin'))
        for d in (self.dev, self.state, self.bin, self.state / 'volume'):
            d.mkdir()
        (self.state / 'volume/host-token').write_bytes(self.TOKEN)
        (self.state / 'table').write_text('%s/disk0s2 on / (ext4, local)\n' % self.dev)
        (self.state / 'fault').write_text('')
        executable(self.bin / 'mount', MOUNT.replace('@STATE@', str(self.state)))
        executable(self.bin / 'umount', UMOUNT.replace('@STATE@', str(self.state)))
        executable(self.bin / 'uname', '#!/bin/sh\necho Darwin\n')
        executable(self.bin / 'id', '#!/bin/sh\necho 0\n')
        for name in ('disk0', 'disk0s1', 'disk0s2'):
            self.node(name, b'EFI PART'.ljust(4096, b'\0'))
        # An unrelated APFS disk of the same size comes first.
        for name in ('disk1', 'disk2', 'disk2s1'):
            self.node(name, container(unique=b'\x22' * 16))
        for name in ('disk3', 'disk4', 'disk4s1'):
            self.node(name, container())

    def node(self, name, content):
        (self.dev / name).write_bytes(content)
        (self.dev / ('r' + name)).write_bytes(content)

    def run_script(self, shell=SHELLS[0], fault='', **overrides):
        (self.state / 'fault').write_text(fault)
        before = {p.name: p.read_bytes() for p in self.dev.iterdir()}
        manifest = dict(nonce=NONCE, ident=apfs.identity(container())[2], token_sha=apfs.sha(self.TOKEN),
                        marker_sha=apfs.sha(apfs.marker(NONCE)))
        values = dict(DEV=self.dev, WORK=self.dir / 'work', WAIT=0, PATH='%s:%s' % (self.bin, os.environ['PATH']))
        script = self.dir / 'check'
        script.write_text(apfs.guest_script(manifest, **dict(values, **overrides)))
        r = subprocess.run([shell, str(script)], capture_output=True, timeout=60)
        self.assertEqual(before, {p.name: p.read_bytes() for p in self.dev.iterdir()}, 'a device was written')
        self.verdict, self.stages = apfs.guest_verdict(r.stdout, NONCE)
        self.last = self.stages[-1][:2] if self.stages else None
        mounts = self.state / 'mounts'
        self.mounted = mounts.read_text().split() if mounts.exists() else []
        script.unlink()
        return r.returncode

    def test_full_cycle_in_every_shell(self):
        for shell in SHELLS:
            with self.subTest(shell=shell):
                self.reset()
                status = self.run_script(shell)
                self.assertEqual((status, self.verdict), (0, 'PASS'), self.stages)
                self.assertEqual(self.mounted, [str(self.dev / 'disk4s1')] * 2)
                self.assertEqual((self.state / 'volume/guest/marker').read_bytes(), apfs.marker(NONCE))
                self.assertEqual((self.state / 'volume/guest/after-remount').read_text(), 'SFAPFS remounted %s\n' % NONCE)
                self.assertNotIn('work', (self.state / 'table').read_text())

    def blocked_before_mount(self, stage='identify'):
        self.assertEqual((self.run_script(), self.verdict, self.last), (77, 'BLOCKED', [stage, 'BLOCKED']))
        self.assertEqual(self.mounted, [])
        self.assertFalse((self.state / 'volume/guest').exists())

    def test_absent_disk_never_falls_back_to_another(self):
        for name in ('disk3', 'disk4', 'disk4s1'):
            (self.dev / name).unlink()
            (self.dev / ('r' + name)).unlink()
        self.blocked_before_mount()

    def test_same_uuid_with_another_size_is_another_disk(self):
        for name in ('disk3', 'disk4', 'disk4s1'):
            self.node(name, container(blocks=16385))
        self.blocked_before_mount()

    def test_clone_is_ambiguous(self):
        for name in ('disk5', 'disk6', 'disk6s1'):
            self.node(name, container())
        self.blocked_before_mount()

    def test_second_volume_is_ambiguous(self):
        self.node('disk4s2', container())
        self.blocked_before_mount()

    def test_missing_volume_node(self):
        (self.dev / 'rdisk4s1').unlink()
        self.blocked_before_mount()

    def test_short_device(self):
        self.node('disk4s1', container()[:512])
        self.blocked_before_mount()

    def test_already_mounted_disk(self):
        with open(self.state / 'table', 'a') as f:
            f.write('%s/disk4s1 on /Volumes/SFDATA (apfs, local)\n' % self.dev)
        self.blocked_before_mount()

    def test_not_darwin_or_not_root(self):
        executable(self.bin / 'uname', '#!/bin/sh\necho Linux\n')
        self.blocked_before_mount('setup')
        executable(self.bin / 'uname', '#!/bin/sh\necho Darwin\n')
        executable(self.bin / 'id', '#!/bin/sh\necho 501\n')
        self.blocked_before_mount('setup')

    def test_existing_work_directory(self):
        (self.dir / 'work').mkdir()
        self.blocked_before_mount('setup')

    def test_wrong_token_writes_nothing_and_unmounts(self):
        (self.state / 'volume/host-token').write_bytes(b'other\n')
        self.assertEqual((self.run_script(), self.verdict, self.last), (77, 'BLOCKED', ['mount', 'BLOCKED']))
        self.assertFalse((self.state / 'volume/guest').exists())
        self.assertNotIn('work', (self.state / 'table').read_text())

    def test_used_volume_is_not_overwritten(self):
        (self.state / 'volume/guest').mkdir()
        (self.state / 'volume/guest/marker').write_text('old')
        self.assertEqual((self.run_script(), self.verdict), (77, 'BLOCKED'))
        self.assertEqual((self.state / 'volume/guest/marker').read_text(), 'old')

    def test_faults_are_failures(self):
        for fault, stage in (('mount', 'mount'), ('type', 'mount'), ('lost', 'remount'), ('remount', 'remount'),
                             ('under', 'unmount'), ('umount', 'cleanup')):
            with self.subTest(fault=fault):
                self.reset()
                self.assertEqual((self.run_script(fault=fault), self.verdict, self.last), (1, 'FAIL', [stage, 'FAIL']))

    def test_unfilled_template_refuses(self):
        for shell in SHELLS:
            r = subprocess.run([shell, str(HERE / 'sf-apfs-data-check.in')], capture_output=True)
            self.assertEqual((r.returncode, r.stdout), (77, b''), shell)


class Verdict(unittest.TestCase):
    def log(self, stages=apfs.STAGES, result='PASS', nonce=NONCE):
        return ('boot\r\nSFAPFS begin %s\r\n' % nonce
                + ''.join('SFAPFS stage %s PASS x\r\n' % s for s in stages)
                + ('SFAPFS result %s %s\r\n' % (result, nonce) if result else '')).encode()

    def verdict(self, log):
        return apfs.guest_verdict(log, NONCE)[0]

    def test_only_a_complete_run_passes(self):
        self.assertEqual(self.verdict(self.log()), 'PASS')
        self.assertEqual(self.verdict(self.log(result='BLOCKED', stages=())), 'BLOCKED')
        for index in range(len(apfs.STAGES)):
            self.assertEqual(self.verdict(self.log(stages=apfs.STAGES[:index] + apfs.STAGES[index + 1:])), 'FAIL')
        self.assertEqual(self.verdict(self.log(stages=apfs.STAGES[::-1])), 'FAIL')
        self.assertEqual(self.verdict(self.log(result='')), 'FAIL')
        self.assertEqual(self.verdict(self.log() + self.log()), 'FAIL')
        self.assertEqual(self.verdict(self.log() + b'panic(cpu 0)'), 'FAIL')

    def test_nothing_or_another_run_is_not_a_result(self):
        self.assertEqual(self.verdict(b'login'), 'NOT_RUN')
        self.assertEqual(self.verdict(self.log(nonce='f' * 32)), 'NOT_RUN')


class Host(Temporary):
    def setUp(self):
        super().setUp()
        self.tools = self.dir / 'tools'
        self.tools.mkdir()
        executable(self.tools / 'mkapfs', MKAPFS % sys.executable)
        executable(self.tools / 'apfsrw', APFSRW % sys.executable)
        self.image = self.dir / 'base.img'
        self.image.write_bytes(b'system')
        self.out = self.dir / 'run'

    def main(self, *argv):
        self.stderr = io.StringIO()
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(self.stderr):
            return apfs.main([str(a) for a in argv])

    def prepare(self, tools=None):
        with mock.patch.object(apfs, 'stage') as self.stage, \
                mock.patch.object(apfs.shutil, 'which', lambda name, path=None, real=shutil.which:
                                  '/debugfs' if name == 'debugfs' else real(name, path=path)):
            return self.main('prepare', '--image', self.image, '--out', self.out, '--apfs-tools', tools or self.tools)

    def prepared(self, tools=None):
        self.assertEqual(self.prepare(tools), 0, self.stderr.getvalue())
        return json.loads((self.out / 'manifest.json').read_text())

    def run_vm(self, log, *options):
        """`run` with a stand-in for the VM that leaves this serial log."""
        calls, real = [], subprocess.run

        def fake(argv, **kw):
            if 'qd_run.py' not in str(argv[2]):
                return real(argv, **kw)
            calls.append((argv, kw))
            (self.out / 'vm/serial.log').write_bytes(log)
            return mock.Mock(returncode=0)
        with mock.patch.object(apfs.subprocess, 'run', fake):
            status = self.main('run', '--out', self.out, '--apfs-tools', self.tools, *options)
        return status, calls

    def guest_writes(self, manifest):
        for name, data in (('/guest/marker', apfs.marker(manifest['nonce'])),
                           ('/guest/after-remount', b'SFAPFS remounted %s\n' % manifest['nonce'].encode())):
            subprocess.run([self.tools / 'apfsrw', 'write', self.out / 'data.img', name], input=data, check=True)

    def test_prepare_leaves_the_image_alone_and_makes_unique_disks(self):
        first = self.prepared()
        self.assertEqual(self.image.read_bytes(), b'system')
        self.assertEqual(self.stage.call_args[0][0], self.out / 'system.img')
        self.assertEqual((self.out / 'data.img').stat().st_size, 64 << 20)
        script = (self.out / 'sf-apfs-data-check').read_text()
        self.assertIn(first['ident'], script)
        self.assertIn("DEV='/dev'", script)
        self.out = self.dir / 'run2'
        second = self.prepared()
        for key in ('nonce', 'container_uuid', 'ident', 'token_sha', 'marker_sha'):
            self.assertNotEqual(first[key], second[key])

    def test_prepare_never_reuses_a_path(self):
        self.out.mkdir()
        self.assertEqual(self.prepare(), 2)
        self.assertEqual(list(self.out.iterdir()), [])

    def test_refuses_devices_and_paths_with_syntax(self):
        self.image = Path('/dev/null')
        self.assertEqual(self.prepare(), 2)
        self.image = self.dir / 'base.img'
        for name in ('a,b', 'a b', 'a@@4096', 'a?offset=1'):
            self.out = self.dir / name
            self.assertEqual(self.prepare(), 2)
            self.assertFalse(self.out.exists())

    def test_refuses_root(self):
        with mock.patch.object(apfs.os, 'geteuid', return_value=0):
            self.assertEqual(self.prepare(), 2)
        self.assertFalse(self.out.exists())

    def test_replaced_data_file_is_refused(self):
        manifest = self.prepared()
        disk, kept = self.out / 'data.img', self.out / 'kept'
        disk.rename(kept)

        def refused():
            with self.assertRaises(apfs.Refused):
                apfs.check_disk(self.out, manifest)
            self.assertEqual(self.run_vm(b'', '--boot-disposable-vm'), (2, []))
        refused()                                       # missing
        disk.symlink_to(kept)
        refused()
        disk.unlink()
        disk.symlink_to('/dev/null')
        refused()
        disk.unlink()
        shutil.copyfile(kept, disk)                     # same bytes, another file
        refused()
        disk.unlink()
        os.link(kept, disk)                             # a second name
        refused()
        kept.unlink()
        self.assertEqual(apfs.check_disk(self.out, manifest), disk)
        with open(disk, 'r+b') as f:                    # another container in the same file
            f.write(container(unique=b'\x33' * 16))
        refused()
        self.assertFalse((self.out / 'vm').exists())

    def test_run_is_opt_in_and_once(self):
        manifest = self.prepared()
        self.assertEqual(self.run_vm(b''), (2, []))
        self.assertIn('--boot-disposable-vm', self.stderr.getvalue())
        self.guest_writes(manifest)
        log = Verdict().log(nonce=manifest['nonce'])
        status, ((argv, kw),) = self.run_vm(log, '--boot-disposable-vm')
        self.assertEqual(status, 0)
        self.assertEqual(json.loads((self.out / 'result.json').read_text())['host_readback'], 'PASS')
        self.assertEqual([a for a in argv if a.startswith('--qemu-arg')], [
            '--qemu-arg=-drive', '--qemu-arg=if=none,id=sfapfsdata,file=%s,format=raw,cache=writeback' % (self.out / 'data.img'),
            '--qemu-arg=-device', '--qemu-arg=virtio-blk-pci,drive=sfapfsdata'])
        self.assertEqual(argv[argv.index('--image') + 1], str(self.out / 'system.img'))
        self.assertEqual(argv[argv.index('--accel') + 1], 'tcg')
        self.assertNotIn(manifest['nonce'], argv[argv.index('--command') + 1])
        self.assertEqual(self.run_vm(log, '--boot-disposable-vm'), (2, []))

    def test_guest_pass_needs_the_files_on_the_disk(self):
        manifest = self.prepared()
        status, _ = self.run_vm(Verdict().log(nonce=manifest['nonce']), '--boot-disposable-vm')
        self.assertEqual(status, 1)
        self.assertEqual(json.loads((self.out / 'result.json').read_text())['guest'], 'PASS')

    def test_statuses_of_a_guest_that_did_not_pass(self):
        nonce = self.prepared()['nonce']
        for log, status in ((b'', 2), (Verdict().log(nonce=nonce, stages=(), result='BLOCKED'), 77),
                            (Verdict().log(nonce=nonce, result='FAIL'), 1)):
            with self.subTest(status=status):
                self.assertEqual(self.run_vm(log, '--boot-disposable-vm')[0], status)
                shutil.rmtree(self.out / 'vm')

    def test_runner_accepts_these_arguments(self):
        manifest = self.prepared()
        spec = importlib.util.spec_from_file_location('qd_run_apfs', HERE.parent / 'qd_run.py')
        runner = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(runner)
        options = argparse.Namespace(runner=None, timeout=5, accel='tcg')
        argv = apfs.runner_command(options, self.out, manifest)[2:]
        commands = []

        def popen(command, **_):
            commands.append(command)
            raise OSError('no QEMU in this test')
        with mock.patch.object(runner.sys, 'argv', argv), mock.patch.object(runner.subprocess, 'run'), \
                mock.patch.object(runner.subprocess, 'Popen', popen), \
                mock.patch.object(runner.shutil, 'copyfile', lambda _, to: Path(to).write_bytes(b'')), \
                self.assertRaisesRegex(OSError, 'no QEMU'):
            runner.main()
        devices = [a for a in commands[0] if a.startswith('virtio-blk-pci')]
        self.assertEqual(devices, ['virtio-blk-pci,drive=system,bootindex=1', 'virtio-blk-pci,drive=sfapfsdata'])

    @unittest.skipUnless(REAL_TOOLS, 'SF_APFS_TOOLS is not set')
    def test_real_tools(self):
        manifest = self.prepared(REAL_TOOLS)
        self.tools = Path(REAL_TOOLS)
        disk, verify = self.out / 'data.img', ('verify', '--out', self.out, '--apfs-tools', REAL_TOOLS)
        self.assertEqual(self.main(*verify), 1)          # no guest wrote here
        subprocess.run([self.tools / 'apfsrw', 'mkdir', disk, '/guest'], check=True, capture_output=True)
        self.guest_writes(manifest)
        before = apfs.sha(disk.read_bytes())
        self.assertEqual(self.main(*verify), 0)
        self.assertEqual(before, apfs.sha(disk.read_bytes()), 'the read-back wrote to the disk')
        subprocess.run([self.tools / 'apfsrw', 'rm', disk, '/guest/marker'], check=True, capture_output=True)
        subprocess.run([self.tools / 'apfsrw', 'write', disk, '/guest/marker'], input=b'x', check=True, capture_output=True)
        self.assertEqual(self.main(*verify), 1)

    @unittest.skipUnless(shutil.which('mke2fs') and shutil.which('debugfs'), 'mke2fs or debugfs is not on PATH')
    def test_staging_in_an_ext4_root(self):
        image, script = self.dir / 'gpt.img', self.dir / 'check'
        first, sectors = 4096, 16384
        entries = b''.join((b'\x01' * 16 + bytes(16) + struct.pack('<QQ', a, b)).ljust(128, b'\0')
                           for a, b in ((2048, 4095), (first, first + sectors - 1)))
        with open(image, 'wb') as f:
            f.write(bytes(512) + (b'EFI PART'.ljust(72, b'\0') + struct.pack('<QII', 2, 2, 128)).ljust(512, b'\0') + entries)
            f.truncate((first + sectors) * 512)
        subprocess.run(['mke2fs', '-q', '-F', '-t', 'ext4', '-E', 'offset=%d' % (first * 512), str(image),
                        '%dk' % (sectors // 2)], check=True, capture_output=True)
        script.write_text('#!/bin/sh\necho staged\n')
        apfs.stage(image, script)
        with self.assertRaises(apfs.Refused):
            apfs.stage(self.image, script)               # not a disk image


if __name__ == '__main__':
    unittest.main()
