# SPDX-License-Identifier: MIT
"""Host-only test. Uses the small GPT fixture and dependencies of test_wired_image."""
from pathlib import Path
import sys
import tempfile
import unittest

from test_wired_image import make_disk, debugfs

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'm1-sound/sysaudio/tools'))
import sa_release_capture as capture


class AudioImage(unittest.TestCase):
    def test_probe_is_only_in_copy(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            image = make_disk(work)
            original = image.read_bytes()
            tool = work / 'sfpcmcap'
            tool.write_text('probe fixture')
            disk = work / 'test.img'
            capture.prepare(image, tool, disk)
            self.assertEqual(original, image.read_bytes())
            self.assertEqual(debugfs(disk, 'cat /usr/bin/sfpcmcap'), 'probe fixture')
            self.assertIn('SFQC_BEGIN', debugfs(disk, 'cat /usr/bin/qemu-desktop-session'))
            with self.assertRaises(FileExistsError):
                capture.prepare(image, tool, image)


if __name__ == '__main__':
    unittest.main()
