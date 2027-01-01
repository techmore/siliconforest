"""Offline tests. Only private regular files and a generated FAT filesystem."""
import os
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile
import unittest

from tools import j314s_install as install


class Installer(unittest.TestCase):
    def test_existing_directory_preserved(self):
        with tempfile.TemporaryDirectory() as name:
            path = Path(name)
            with self.assertRaisesRegex(ValueError, 'new staging'):
                install.stage(None, None, path)
            self.assertFalse(list(path.iterdir()))

    def test_payload_identity_and_bounds(self):
        pack = install.pack
        data = pack.records(install.BOOT_CONFIG, b'kernel', b'root')
        self.assertEqual(install.verify_records(data),
                         dict(collection=install.sha(b'kernel'), root=install.sha(b'root')))
        for bad in (data[:-1], data + bytes(1), pack.records(b'wdt=0', b'kernel', b'root'),
                    pack.records(install.BOOT_CONFIG, b'kernel')):
            with self.assertRaises(ValueError):
                install.verify_records(bad)

    def test_signed_pair(self):
        try:
            sign = install.signer()
        except FileNotFoundError:
            self.skipTest('local Aura signer unavailable')
        seed = os.urandom(32)
        pub = sign.pubkey(seed)
        raw = bytearray(0x4000)
        struct.pack_into('<8sIIQ', raw, 0x808, b'AURALOAD', 1, 7, len(raw))
        raw[100:132] = pub
        raw[-8:] = b'STACKBOT'
        files = install.assemble(sign, seed, bytes(raw), b'kernel', b'root')
        install.verify(sign, pub, files)
        for name, data in files.items():
            for offset in (0, len(data)//2, len(data)-1):
                altered = bytearray(data)
                altered[offset] ^= 1
                with self.assertRaises(ValueError):
                    install.verify(sign, pub, files | {name: bytes(altered)})
        with self.assertRaises(ValueError):
            install.verify(sign, bytes(32), files)

    @unittest.skipUnless(all(shutil.which(c) for c in ('mkfs.fat', 'fsck.fat', 'mdir', 'mmd', 'mcopy')),
                         'requires dosfstools and mtools')
    def test_fat_roundtrip_and_marker_rejection(self):
        with tempfile.TemporaryDirectory() as name:
            path = Path(name)
            files = {install.LOADER: b'loader', install.PAYLOAD: b'payload'}
            for item, data in files.items():
                (path / item).parent.mkdir()
                (path / item).write_bytes(data)
            fat = install.disk(path, files)
            self.assertEqual(install.readback(fat), files)
            subprocess.run(['mcopy', '-i', str(fat), str(path / install.LOADER), '::aura-try'], check=True)
            with self.assertRaisesRegex(ValueError, 'unexpected installer contents'):
                install.readback(fat)
