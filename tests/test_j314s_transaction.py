"""Temporary directories only. No mounted ESP or device is required."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tools import j314s_transaction as tx


class TransactionTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / 'esp'
        (self.root / 'm1n1').mkdir(parents=True)
        self.boot = self.root / 'm1n1/boot.bin'
        self.boot.write_bytes(b'fallback')
        self.marker = self.root / 'aura-try'
        self.files = {tx.LOADER: b'loader', tx.PAYLOAD: b'kernel'}

    def test_stage_resume_arm_once(self):
        result = tx.publish(self.root, self.files, arm=False)
        self.assertFalse(self.marker.exists())
        self.assertCountEqual(result['created'], self.files)
        for path, data in self.files.items():
            self.assertEqual((self.root / path).read_bytes(), data)
        result = tx.publish(self.root, self.files, arm=True)
        self.assertCountEqual(result['reused'], self.files)
        self.assertEqual(result['created'], ['aura-try'])
        with self.assertRaises(ValueError):
            tx.publish(self.root, self.files, arm=True)
        self.assertEqual(self.marker.read_bytes(), b'armed\nm1n1/sf-j314s.bin\n')
        self.assertEqual(self.boot.read_bytes(), b'fallback')

    def test_invalid_inputs(self):
        for files in ({}, {**self.files, '../other': b'bad'}, {**self.files, tx.LOADER: b''}):
            with self.assertRaises(ValueError):
                tx.publish(self.root, files, arm=True)
        self.boot.unlink()
        with self.assertRaises(FileNotFoundError):
            tx.publish(self.root, self.files, arm=True)
        self.assertFalse((self.root / 'sf').exists())

    def test_conflicts_precede_writes(self):
        (self.root / 'sf').mkdir()
        for path in ('aura-proxy', 'aura-try', 'm1n1/boot.bin.next', 'm1n1/boot.bin.next.json',
                     tx.PAYLOAD, tx.LOADER):
            with self.subTest(path=path):
                target = self.root / path
                target.write_bytes(b'old')
                before = set(self.root.rglob('*'))
                with self.assertRaises(ValueError):
                    tx.publish(self.root, self.files, arm=True)
                self.assertEqual(set(self.root.rglob('*')), before)
                self.assertEqual(target.read_bytes(), b'old')
                target.unlink()

    def test_symlinks(self):
        link = self.root.parent / 'alias'
        link.symlink_to(self.root.parent)
        with self.assertRaises(OSError):
            tx.publish(link / 'esp', self.files, arm=True)
        for path in ('aura-try', 'sf', tx.LOADER):
            target = self.root / path
            target.symlink_to(self.root.parent)
            with self.assertRaises((ValueError, OSError)):
                tx.publish(self.root, self.files, arm=True)
            target.unlink()
        self.assertFalse((self.root.parent / 'kernel.bin').exists())

    def test_competing_marker(self):
        rename = tx._rename_new

        def race(directory, source, name):
            if name == 'aura-try':
                self.marker.write_bytes(b'other')
            rename(directory, source, name)

        with patch.object(tx, '_rename_new', race), self.assertRaises(FileExistsError):
            tx.publish(self.root, self.files, arm=True)
        self.assertEqual(self.marker.read_bytes(), b'other')
        self.assertFalse(list(self.root.rglob('.sf-*')))

    def test_interruption_and_resume(self):
        rename = tx._rename_new

        def interrupt(directory, source, name):
            if name == 'kernel.bin':
                raise OSError('interrupted')
            rename(directory, source, name)

        with patch.object(tx, '_rename_new', interrupt), self.assertRaises(OSError):
            tx.publish(self.root, self.files, arm=True)
        self.assertFalse(self.marker.exists())
        self.assertFalse(list(self.root.rglob('.sf-*')))
        self.assertEqual(tx.publish(self.root, self.files, arm=True)['reused'], [tx.LOADER])

    def test_changes_before_arm(self):
        rename = tx._rename_new

        def damage(directory, source, name):
            rename(directory, source, name)
            if name == 'kernel.bin':
                (self.root / tx.LOADER).write_bytes(b'broken')

        with patch.object(tx, '_rename_new', damage), self.assertRaises(ValueError):
            tx.publish(self.root, self.files, arm=True)
        self.assertFalse(self.marker.exists())

    def test_sync_failure_blocks_arm(self):
        with patch.object(tx.os, 'fsync', side_effect=OSError), self.assertRaises(OSError):
            tx.publish(self.root, self.files, arm=True)
        self.assertFalse(self.marker.exists())
        self.assertFalse(list(self.root.rglob('.sf-*')))
