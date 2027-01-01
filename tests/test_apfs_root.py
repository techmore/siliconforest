# SPDX-License-Identifier: MIT
# Copyright (c) 2026 SiliconForest contributors
"""The offline APFS root preparation for QEMU (integrations/siliconforest/qemu-dev/apfs-root).

Small synthetic images only: the loader and kernel collection are stubs with the markers the
tool looks for, so nothing here says that an image boots. The image tests need e2fsprogs, sfdisk
and mtools; the conversion tests also apfsrw, mkapfs and apfsck, from PATH or SF_APFS_TOOLS=DIR.
"""
import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / 'integrations/siliconforest/qemu-dev/apfs-root/apfs_root.py'
spec = importlib.util.spec_from_file_location('apfs_root', SCRIPT)
ar = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ar)

TOOL_PATH = os.pathsep.join(p for p in (os.environ.get('SF_APFS_TOOLS'), os.environ.get('PATH')) if p)
have = lambda names: all(shutil.which(n, path=TOOL_PATH) for n in names)
HOST = have(ar.HOST_TOOLS + ('mke2fs', 'mformat', 'mmd'))
APFS = HOST and have(ar.APFS_TOOLS)
MIB = 1 << 20


def setUpModule():
    patch = mock.patch.dict(os.environ, PATH=TOOL_PATH)
    patch.start()
    unittest.addModuleCleanup(patch.stop)


def tool(*argv, **kw):
    return subprocess.run([str(a) for a in argv], check=True, capture_output=True, text=True, **kw).stdout


def loader(marker='found APFS container UUID', machine=0xaa64):
    head = bytearray(0x40)
    head[:2] = b'MZ'
    struct.pack_into('<I', head, 0x3c, 0x40)
    return bytes(head) + b'PE\0\0' + struct.pack('<H', machine) + bytes(64) + marker.encode('utf-16-le')


def kernel(members=ar.MEMBERS, hints=(ar.APFS_TYPE, ar.VOLUME_HINT), waits=ar.FULL_WAITS[0], kind=12):
    commands = b''
    for name in members:
        text = name.encode() + b'\0'
        text += bytes(-len(text) % 8)
        commands += struct.pack('<IIQQII', 0x80000035, 32 + len(text), 0, 0, 32, 0) + text
    info = ' '.join(hints).encode()
    at = 32 + len(commands) + 72
    commands += struct.pack('<II16s4Q4I', 0x19, 72, b'__PRELINK_INFO', 0, len(info), at, len(info), 1, 1, 0, 0)
    return struct.pack('<8I', 0xfeedfacf, 0x0100000c, 0, kind, len(members) + 1, len(commands), 0, 0) + commands + info + waits


def make_root(tree):
    for d in ('sbin', 'usr/lib', 'usr/share/deep/er', 'dev', 'etc', 'private/tmp', 'var/root'):
        (tree / d).mkdir(parents=True)
    for name, data in {'sbin/launchd': b'launchd', 'usr/lib/dyld': b'dyld' * 5000, 'usr/lib/libSystem.B.dylib': b'sys',
                       'etc/fstab': b'# no entries\n', 'etc/empty': b'', 'var/root/with space': os.urandom(300000),
                       'usr/share/deep/er/caf\u00e9': b'name'}.items():
        (tree / name).write_bytes(data)
    (tree / 'sbin/launchd').chmod(0o4755)
    (tree / 'private/tmp').chmod(0o1777)
    (tree / 'var/root').chmod(0o700)
    (tree / 'tmp').symlink_to('private/tmp')
    (tree / 'usr/share/odd').symlink_to('a 100% odd target')
    os.link(tree / 'usr/lib/dyld', tree / 'usr/lib/dyld-link')


def make_disk(work, name='base.img', tweak=None, debugfs=(), efi=loader(), kc=kernel(), args='serial=3 keepsyms=1',
              esp_files=(), types=(ar.ESP_TYPE, ar.LINUX_TYPE)):
    """A GPT disk shaped like the pinned arm64 virt images, 2 MiB ESP and 24 MiB ext4 root."""
    work = Path(tempfile.mkdtemp(dir=work))
    tree, disk = work / 'tree', work / name
    make_root(tree)
    if tweak:
        tweak(tree)
    tool('mke2fs', '-q', '-F', '-t', 'ext4', '-b', '4096', '-d', tree, work / 'ext4', '24M')
    # a build user owns the tree; give the root to root, and one file to somebody else
    commands = ['sif /etc/empty mode 0100000', 'sif / uid 0', 'sif / gid 0', 'sif /usr/lib/dyld uid 12', 'sif /usr/lib/dyld gid 34', *debugfs]
    tool('debugfs', '-w', '-f', '-', work / 'ext4', input='\n'.join(commands) + '\n')
    with open(work / 'esp', 'wb') as f:
        f.truncate(2 * MIB)
    tool('mformat', '-i', work / 'esp', '-T', 4096, '-h', 2, '-s', 32, '::')
    tool('mmd', '-i', work / 'esp', '::/EFI', '::/EFI/BOOT')
    for path, data in {ar.LOADER: efi, ar.KERNEL: kc, ar.BOOT_ARGS: args.encode(), **dict(esp_files)}.items():
        if data is not None:
            (work / 'file').write_bytes(data)
            tool('mcopy', '-o', '-i', work / 'esp', work / 'file', '::/' + path)
    with open(disk, 'wb') as f:
        f.truncate(28 * MIB)
    tool('sfdisk', '-q', disk, input='label: gpt\nstart=2048, size=4096, type=%s\nstart=6144, size=49152, type=%s\n' % types)
    with open(disk, 'r+b') as f:
        for part, offset in (('esp', 1), ('ext4', 3)):
            f.seek(offset * MIB)
            f.write((work / part).read_bytes())
    return disk


def command(*argv):
    """(exit status, parsed stdout or None, stderr) of the command line."""
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        status = ar.main([str(a) for a in argv])
    return status, json.loads(out.getvalue()) if out.getvalue() else None, err.getvalue()


class Temporary(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.work = Path(d.name)

    def refused(self, text, *argv):
        status, out, err = command(*argv)
        self.assertEqual((status, out), (2, None), err)
        self.assertIn(text, err)


class BootChain(unittest.TestCase):
    def refuses(self, text, function, *args):
        with self.assertRaisesRegex(ar.Refused, text):
            function(*args)

    def test_loader(self):
        ar.check_loader(loader())
        self.refuses('no APFS root scan', ar.check_loader, loader('found ext4 boot UUID'))
        self.refuses('not an arm64', ar.check_loader, loader(machine=0x8664))
        self.refuses('not an EFI program', ar.check_loader, b'\x7fELF' + bytes(100))

    def test_kernel_needs_every_member(self):
        self.assertEqual(ar.check_kernel(kernel()), sorted(ar.MEMBERS))
        for name in ar.MEMBERS:
            self.refuses('lacks ' + name, ar.check_kernel, kernel([m for m in ar.MEMBERS if m != name]))

    def test_kernel_needs_both_personalities(self):
        self.refuses('attaches to APFS partitions', ar.check_kernel, kernel(hints=(ar.VOLUME_HINT,)))
        self.refuses('takes an APFS volume as root', ar.check_kernel, kernel(hints=(ar.APFS_TYPE,)))

    def test_kernel_with_shortened_or_unknown_waits_is_refused(self):
        ar.check_kernel(kernel(waits=ar.FULL_WAITS[1]))
        for waits in (b'', ar.FULL_WAITS[0] * 2):
            self.refuses('waits are shortened', ar.check_kernel, kernel(waits=waits))

    def test_the_loops_own_wait_patch_is_recognised(self):
        """qd_image.patch_time_waits() is what makes the waits of a loop template short."""
        source = importlib.util.spec_from_file_location('qd_image', SCRIPT.parents[1] / 'qd_image.py')
        qd = importlib.util.module_from_spec(source)
        source.loader.exec_module(qd)
        code = ar.FULL_WAITS[0] + bytes(8) + bytes.fromhex('f30300f9' '00000000' 'e1030091')
        patched, done = qd.patch_time_waits(kernel(waits=code), 1, 2)
        self.assertTrue(done)
        ar.check_kernel(kernel(waits=code))
        self.refuses('waits are shortened', ar.check_kernel, patched)

    def test_malformed_kernel(self):
        self.refuses('not an arm64 kernel collection', ar.check_kernel, kernel(kind=2))
        for data in (b'', kernel()[:100]):
            self.refuses('truncated|bad load', ar.check_kernel, data)

    def test_boot_arguments_may_not_choose_a_root(self):
        self.assertEqual(ar.check_boot_args('-v serial=3\n'), '-v serial=3')
        for key in ar.ROOT_ARGS:
            self.refuses('choose a root', ar.check_boot_args, 'serial=3 %s=x' % key)

    def test_root_contents(self):
        def entries(**change):
            e = {p: {'kind': 'file', 'mode': 0o755} for p in ('/sbin/launchd', '/usr/lib/dyld', '/usr/lib/libSystem.B.dylib')}
            e.update({'/dev': {'kind': 'dir', 'mode': 0o755}})
            e.update(change.pop('add', {}))
            return {p: v for p, v in e.items() if p not in change.get('drop', ())}
        none = lambda p: b''
        ar.check_root(entries(), none)
        for path in entries():
            self.refuses('no ' + path, ar.check_root, entries(drop=[path]), none)
        self.refuses('differ only in case', ar.check_root, entries(add={'/Dev': {'kind': 'dir', 'mode': 0}}), none)
        self.refuses('not executable', ar.check_root, entries(add={'/sbin/launchd': {'kind': 'file', 'mode': 0o644}}), none)
        fstab = {'/etc/fstab': {'kind': 'file', 'mode': 0o644}}
        ar.check_root(entries(add=fstab), lambda p: b'# comment\n\n')
        self.refuses('fstab has entries', ar.check_root, entries(add=fstab), lambda p: b'/dev/disk0s2 / ext4 rw 0 0\n')
        link = {'kind': 'link', 'mode': 0o777}
        store = entries(drop=['/sbin/launchd'], add={'/sbin': link, '/store/launchd': {'kind': 'file', 'mode': 0o555}})
        ar.check_root(store, lambda p: b'/store')
        self.refuses('symbolic links', ar.check_root, store, lambda p: b'/sbin/x')


@unittest.skipUnless(HOST, 'needs debugfs, e2fsck, mke2fs, sfdisk and mtools')
class BaseImage(Temporary):
    def base(self, text, **kw):
        self.refused(text, 'check-base', make_disk(self.work, **kw))

    def test_accepted_and_only_read(self):
        disk = make_disk(self.work)
        before = disk.read_bytes()
        disk.chmod(0o444)
        status, out, err = command('check-base', disk)
        self.assertEqual(status, 0, err)
        self.assertFalse(out['booted'])
        self.assertEqual(out['root']['symlinks'], 2)
        self.assertEqual(disk.read_bytes(), before)

    def test_boot_partition(self):
        self.base('no APFS root scan', efi=loader('x'))
        self.base('lacks com.apple.filesystems.apfs', kc=kernel([m for m in ar.MEMBERS if 'apfs' not in m]))
        self.base('choose a root', args='rd=disk0s2')
        self.base('no EFI/BOOT/kernel', kc=None)
        self.base('ramdisk.img', esp_files={'RAMDISK.IMG': b'x'}.items())

    def test_partition_table(self):
        self.base('expected exactly', types=(ar.ESP_TYPE, ar.APFS_TYPE))
        disk = make_disk(self.work)
        with open(disk, 'r+b') as f:
            f.seek(2 * 512 + 40)
            f.write(b'\x55')
        self.refused('checksum mismatch', 'check-base', disk)
        (self.work / 'plain').write_bytes(bytes(MIB))
        self.refused('no GPT header', 'check-base', self.work / 'plain')
        self.refused('not a regular file', 'check-base', '/dev/null')

    def test_entries_apfsrw_would_lose(self):
        self.base('device, socket or fifo', tweak=lambda t: os.mkfifo(t / 'etc/pipe'))
        (self.work / 'value').write_bytes(b'x')
        self.base('extended attributes would be lost: /usr/lib/dyld',
                  debugfs=['ea_set -f %s /usr/lib/dyld trusted.bsdflags' % (self.work / 'value')])
        self.base('lost+found is not empty', debugfs=['mkdir /lost+found/a'])
        self.base('differ only in case', tweak=lambda t: (t / 'etc/FSTAB').write_bytes(b''))

    def test_damaged_ext4(self):
        self.base('e2fsck failed', debugfs=['sif /etc/fstab links_count 9'])
        self.base('not unmounted cleanly', debugfs=['feature needs_recovery'])


@unittest.skipUnless(APFS, 'needs apfsrw, mkapfs and apfsck as well (SF_APFS_TOOLS=DIR)')
class Conversion(Temporary):
    @classmethod
    def setUpClass(cls):
        d = tempfile.TemporaryDirectory()
        cls.addClassCleanup(d.cleanup)
        cls.shared = Path(d.name)
        cls.source = make_disk(cls.shared)
        cls.before = cls.source.read_bytes()
        # a directory name that mtools, debugfs and apfsrw would each take for an offset
        cls.home = cls.shared / 'odd @@1 ?offset=2'
        cls.home.mkdir()
        cls.image = cls.home / 'new.img'
        cls.status, cls.out, cls.err = command('prepare', '--base', cls.source, '--output', cls.image)

    def volume(self, image):
        root = self.work / 'root'
        root.write_bytes(image.read_bytes()[3 * MIB:27 * MIB])
        return root

    def damaged(self, *argv):
        """A copy of the image with one apfsrw command applied to its volume."""
        root = self.volume(self.image)
        tool('apfsrw', argv[0], root, *argv[1:])
        bad = self.work / 'bad.img'
        data = bytearray(self.image.read_bytes())
        data[3 * MIB:27 * MIB] = root.read_bytes()
        bad.write_bytes(data)
        return bad

    def test_result(self):
        self.assertEqual(self.status, 0, self.err)
        self.assertEqual(self.source.read_bytes(), self.before)
        self.assertEqual(os.listdir(self.home), ['new.img'])
        self.assertEqual([p['type'] for p in ar.partitions(self.image)], [ar.ESP_TYPE, ar.APFS_TYPE])
        data = self.image.read_bytes()
        self.assertEqual(data[MIB:3 * MIB], self.before[MIB:3 * MIB])
        self.assertEqual((self.out['booted'], self.out['volume']['role'], self.out['hard_links_split']), (False, 'System', 1))
        status, again, err = command('check', self.image)
        self.assertEqual(status, 0, err)
        self.assertEqual({k: again[k] for k in ('boot', 'container', 'volume', 'root')},
                         {k: self.out[k] for k in ('boot', 'container', 'volume', 'root')})

    def test_attributes_and_contents(self):
        root = self.volume(self.image)
        found = ar.read_apfs(root, self.work)
        self.assertEqual({p: (found[p]['mode'], found[p]['uid'], found[p]['gid']) for p in ('/usr/lib/dyld',)},
                         {'/usr/lib/dyld': (0o644, 12, 34)})
        for path, mode in {'/sbin/launchd': 0o4755, '/etc/empty': 0, '/private/tmp': 0o1777, '/var/root': 0o700}.items():
            self.assertEqual(found[path]['mode'], mode, path)
        self.assertEqual(found['/usr/share/odd']['target'], 'a 100% odd target')
        self.assertIn('/usr/share/deep/er/caf\u00e9', found)
        self.assertNotIn('/lost+found', found)
        content = subprocess.run(['apfsrw', 'cat', root, '/var/root/with space'], check=True, capture_output=True).stdout
        self.assertEqual(content, (self.source.parent / 'tree/var/root/with space').read_bytes())

    def test_output_is_never_replaced(self):
        kept = self.work / 'kept'
        kept.write_text('mine')
        self.refused('exists', 'prepare', '--base', self.source, '--output', kept)
        self.assertEqual(kept.read_text(), 'mine')
        (self.work / 'link').symlink_to(self.work / 'nowhere')
        self.refused('exists', 'prepare', '--base', self.source, '--output', self.work / 'link')
        self.refused('exists', 'prepare', '--base', self.source, '--output', self.source)

    def test_failure_leaves_nothing_behind(self):
        out = self.work / 'new.img'
        self.refused('failed', 'prepare', '--base', self.source, '--output', out, '--root-mib', 1)
        bad = make_disk(self.shared, efi=loader('x'))
        self.refused('no APFS root scan', 'prepare', '--base', bad, '--output', out)
        self.assertEqual(os.listdir(self.work), [])

    def test_check_refuses_a_volume_the_kernel_would_not_root_from(self):
        self.refused('not System', 'check', self.damaged('role', 'none'))
        # The 24 MiB disk allows just one volume. Exercise the same guard
        # with a sparse container large enough for a real second volume.
        multi = self.work / 'multi.apfs'
        tool('apfsrw', 'mkcontainer', multi, '524288', 'System')
        tool('apfsrw', 'role', multi, 'system')
        tool('apfsrw', 'newvol', multi, 'Data', 'data')
        with self.assertRaisesRegex(ar.Refused, 'expected one APFS volume, found 2'):
            ar.system_volume(multi, self.work)
        self.refused('no /sbin/launchd', 'check', self.damaged('rm', '/sbin/launchd'))

    def test_check_refuses_ext4_and_damage(self):
        self.refused('expected exactly', 'check', self.source)
        self.refused('expected exactly', 'check-base', self.image)
        data = bytearray(self.image.read_bytes())
        data[3 * MIB + 32:3 * MIB + 36] = b'NOPE'
        (self.work / 'x').write_bytes(data)
        self.refused('no APFS container', 'check', self.work / 'x')

    def test_verification_notices_a_changed_volume(self):
        root = self.volume(self.image)
        with ar.workspace(self.work, self.source) as work:
            _, part, _, entries = ar.inspect_base(work)
            tree = ar.stage('image', part['offset'], entries, work)
            ar.verify_apfs(root, entries, tree, work)
            Path(tree, 'usr/lib/dyld').write_bytes(b'dylD' * 5000)
            shutil.rmtree(os.path.join(work, 'back'))
            with self.assertRaisesRegex(ar.Refused, 'contents differ.*dyld'):
                ar.verify_apfs(root, entries, tree, work)
            tool('apfsrw', 'chmod', root, '/etc/fstab', '600')
            with self.assertRaisesRegex(ar.Refused, '1 entries differ.*/etc/fstab'):
                ar.verify_apfs(root, entries, tree, work)


if __name__ == '__main__':
    unittest.main()
