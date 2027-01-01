import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from esp_state import inspect


class TrialReservation(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / 'm1n1').mkdir()
        (self.root / 'm1n1/boot.bin').write_bytes(b'fixture')
        self.marker = self.root / 'aura-try'

    def test_absent_does_not_authorize(self):
        self.assertFalse(inspect(self.root)['execution_permitted'])
        self.assertFalse(self.marker.exists())

    def test_occupied(self):
        for state in (b'armed', b'spent'):
            for name in (b'm1n1/sf-j314s.bin', b'../../outside', b'unknown'):
                data = state + b'\n' + name + b'\n'
                self.marker.write_bytes(data)
                result = inspect(self.root)
                self.assertEqual(result['status'], 'OCCUPIED')
                self.assertFalse(result['execution_permitted'])
                self.assertEqual(self.marker.read_bytes(), data)

    def test_update(self):
        self.marker.write_bytes(b'armed\nm1n1/boot.bin.next\n')
        image = self.root / 'm1n1/boot.bin.next'
        image.write_bytes(b'test')
        image.with_suffix('.next.json').write_text(json.dumps(
            dict(path='m1n1/boot.bin.next', sha256=hashlib.sha256(b'test').hexdigest())))
        self.assertTrue(inspect(self.root)['matches_update_record'])
        image.write_bytes(b'corrupt')
        self.assertFalse(inspect(self.root)['matches_update_record'])

    def test_symlinks(self):
        self.marker.symlink_to(self.root / 'm1n1/boot.bin')
        with self.assertRaises(ValueError):
            inspect(self.root)
