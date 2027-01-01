# SPDX-License-Identifier: MIT
"""Check the guest command with a temporary home and an argument recorder."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


class GuestCommand(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.home = Path(work.name) / 'guest home'
        self.runtime = self.home / 'Library/SiliconForest/Firefox'
        self.runtime.mkdir(parents=True)
        (self.home / 'python3').symlink_to(sys.executable)
        self.script = self.runtime / 'daily-launch.py'
        self.script.write_text('import json, os, sys\nprint(json.dumps([os.environ["SFFX_DESKTOP"], *sys.argv]))\n')
        self.config = self.runtime / 'system-runtime.json'
        self.config.write_text('{}')

    def invoke(self, *args):
        return subprocess.run(['/bin/sh', Path(__file__).with_name('firefox-qemu'), *args],
                              env={'HOME': str(self.home), 'PATH': str(self.home), 'SFFX_DESKTOP': 'native'},
                              text=True, capture_output=True)

    def test_preserves_profile_and_url(self):
        args = ['--sf-plan', '--profile', 'path with spaces', 'http://localhost/?a=1&b=*']
        result = self.invoke(*args)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), ['qemu', str(self.script), *args])

    def test_missing_configuration_stops_before_launch(self):
        self.config.unlink()
        result = self.invoke()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('Missing Firefox', result.stderr)
        self.assertEqual(result.stdout, '')


if __name__ == '__main__':
    unittest.main()
