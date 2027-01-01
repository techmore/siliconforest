"""Only disposable directories and synthetic, preverified-record stand-ins."""
import hashlib
import os
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch

from tools import j314s_rotation as rotation, j314s_transaction as tx


class RotationTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.esp = Path(temp.name)
        self.stage = self.esp / 'm1n1'
        self.stage.mkdir()
        (self.esp / 'sf').mkdir()
        self.boot = self.stage / 'boot.bin'
        self.boot.write_bytes(b'fallback')
        self.kernel = self.esp / tx.PAYLOAD
        self.kernel.write_bytes(b'kernel')
        self.loader = self.esp / tx.LOADER
        footer = struct.pack('<Q', 4) + b'AURSIGT1'
        self.old = b'body' + bytes(4096) + footer
        self.new = b'body' + b'x' * 4096 + footer
        self.loader.write_bytes(self.old)
        self.backup = self.stage / rotation.backup_name(self.old)

    def run_rotation(self, **kw):
        return rotation.rotate(self.esp, self.old, self.new,
                               boot_digest=hashlib.sha256(b'fallback').hexdigest(),
                               kernel_digest=hashlib.sha256(b'kernel').hexdigest(), **kw)

    def test_plan_rotate_retry_restore(self):
        plan = self.run_rotation()
        self.assertFalse(plan['changed'])
        self.assertEqual(len(plan['writes']), 3)
        self.assertCountEqual(self.stage.iterdir(), [self.boot, self.loader])
        self.assertTrue(self.run_rotation(apply=True)['changed'])
        self.assertEqual(self.loader.read_bytes(), self.new)
        self.assertFalse(self.run_rotation(apply=True)['changed'])
        self.assertTrue(self.run_rotation(apply=True, restore=True)['changed'])
        self.assertEqual(self.loader.read_bytes(), self.old)
        self.assertEqual(self.backup.read_bytes(), self.old)
        self.assertEqual(self.boot.read_bytes(), b'fallback')
        self.assertEqual(self.kernel.read_bytes(), b'kernel')
        self.assertFalse((self.esp / 'aura-try').exists())

    def test_preflight_conflicts(self):
        for name in ('aura-try', 'aura-proxy', 'm1n1/boot.bin.next', 'm1n1/boot.bin.next.json',
                     self.run_rotation()['staged'], self.backup, self.loader, self.boot, self.kernel):
            with self.subTest(name=name):
                path = self.esp / name
                original = path.read_bytes() if path.exists() else None
                path.write_bytes(b'unrelated')
                with self.assertRaises(ValueError):
                    self.run_rotation(apply=True)
                self.assertEqual(path.read_bytes(), b'unrelated')
                if original:
                    path.write_bytes(original)
                else:
                    path.unlink()
                self.assertCountEqual(self.stage.iterdir(), [self.boot, self.loader])

    def test_unsafe_files(self):
        self.backup.symlink_to(self.loader)
        with self.assertRaises(ValueError):
            self.run_rotation(apply=True)
        self.backup.unlink()
        os.link(self.loader, self.backup)
        with self.assertRaises(ValueError):
            self.run_rotation(apply=True)

    def test_record_boundaries(self):
        for new in (b'X' + self.new[1:], self.new[:-1] + b'!', self.old, self.new[:-1]):
            self.new = new
            with self.assertRaises(ValueError):
                self.run_rotation(apply=True)
        self.assertFalse(self.backup.exists())

    def test_interrupted_before_replace(self):
        with patch.object(os, 'replace', side_effect=OSError):
            with self.assertRaises(OSError):
                self.run_rotation(apply=True)
        self.assertEqual(self.loader.read_bytes(), self.old)
        self.assertEqual(self.backup.read_bytes(), self.old)
        self.assertEqual(self.run_rotation()['writes'], [tx.LOADER])
        self.run_rotation(apply=True)
        self.assertEqual(self.loader.read_bytes(), self.new)

    def test_interrupted_after_replace(self):
        replace = os.replace

        def interrupt(*args, **kw):
            replace(*args, **kw)
            raise OSError

        with patch.object(os, 'replace', interrupt):
            with self.assertRaises(OSError):
                self.run_rotation(apply=True)
        self.assertFalse(self.run_rotation(apply=True)['changed'])
        self.assertEqual(self.loader.read_bytes(), self.new)
        self.assertEqual(self.backup.read_bytes(), self.old)

    def test_last_guard(self):
        create = tx._create

        def activate(*args):
            create(*args)
            (self.esp / 'aura-try').write_bytes(tx.MARKER)

        with patch.object(tx, '_create', activate):
            with self.assertRaises(ValueError):
                self.run_rotation(apply=True)
        self.assertEqual(self.loader.read_bytes(), self.old)

    def test_insufficient_space(self):
        with patch.object(os, 'fstatvfs') as fs:
            fs.return_value.f_flag = 0
            fs.return_value.f_bavail = 0
            fs.return_value.f_frsize = 4096
            with self.assertRaisesRegex(ValueError, 'space'):
                self.run_rotation(apply=True)
        self.assertFalse(self.backup.exists())

    def test_readback_failure(self):
        replace = os.replace

        def damage(*args, **kw):
            replace(*args, **kw)
            self.loader.write_bytes(b'damaged')

        with patch.object(os, 'replace', damage):
            with self.assertRaises(ValueError):
                self.run_rotation(apply=True)
        self.assertEqual(self.backup.read_bytes(), self.old)
        with self.assertRaises(ValueError):
            self.run_rotation(apply=True, restore=True)
        self.assertEqual(self.loader.read_bytes(), b'damaged')
