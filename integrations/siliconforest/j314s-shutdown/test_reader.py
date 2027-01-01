# SPDX-License-Identifier: MIT
"""The signed file reader of the transport check, when its storage stop cannot be established."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.environ['SF_TRANSPORT'])
import test_transport as lab

DID_NOT_STOP = 'PDSF: the storage controller did not stop'


class Reader(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temporary = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temporary.cleanup)
        cls.dir = Path(temporary.name)
        (cls.dir / 'no-patches').touch()
        # Each build signed its file with its own disposable key.
        cls.disks = {p: lab.Disk(cls.dir / f'{i}.img', (p / 'transport.bin').read_bytes())
                     for i, p in enumerate((OPTIONS.pinned, OPTIONS.overlay))}

    def read(self, programs, **environment):
        result = subprocess.run(
            [str(x) for x in (OPTIONS.qemu, '-cpu', 'max', programs / 'reader', self.disks[programs].path,
                              programs / 'transport.bin', self.dir / 'no-patches', lab.UUID, 0, 0)],
            capture_output=True, timeout=300, env={'ASAN_OPTIONS': 'detect_leaks=0', **environment})
        log = result.stderr.decode(errors='replace')
        self.assertEqual(result.returncode, 0, log[-3000:])
        return json.loads(result.stdout), log

    def outcome(self, r):
        return r['ret'], r['records'], r['chip_stops'], r['verdict']

    def test_reset_works(self):
        for programs in (OPTIONS.pinned, OPTIONS.overlay):
            r, log = self.read(programs)
            self.assertEqual(self.outcome(r), (-1, 1, 1, 'verified'))  # still refused for its chip
            self.assertNotIn(DID_NOT_STOP, log)

    def test_reset_refused(self):
        r, log = self.read(OPTIONS.pinned, SF_RESET_REFUSED='1')
        self.assertEqual(self.outcome(r), (-1, 1, 1, 'verified'))  # only the chip check stopped it
        self.assertNotIn(DID_NOT_STOP, log)
        r, log = self.read(OPTIONS.overlay, SF_RESET_REFUSED='1')
        self.assertEqual(self.outcome(r), (-1, 0, 0, ''))  # before the signature and the records
        self.assertIn('nvme: ANS was not reset; retaining DMA resources until reboot', log)
        self.assertIn(DID_NOT_STOP, log)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    for name in ('qemu', 'pinned', 'overlay'):
        parser.add_argument('--' + name, type=Path, required=True)
    OPTIONS, rest = parser.parse_known_args()
    unittest.main(argv=sys.argv[:1] + rest)
