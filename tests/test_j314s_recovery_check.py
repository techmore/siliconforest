"""Simulated Recovery commands, no device or firmware access."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


class RecoveryCheck(unittest.TestCase):
    def test_read_only(self):
        script = Path(__file__).resolve().parents[1] / 'tools/j314s_recovery_check.sh'
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'check.sh').write_bytes(script.read_bytes())
            (root / 'volume-group').write_text('aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee\n')
            for image in ('stage1-audit.macho', 'rollback.macho'):
                (root / (image + '.md5')).write_text('expected\n')
            commands = {
                'bputil': '[[ "$*" = "-d -v aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee" ]] || exit 1\necho "$POLICY"',
                'kmutil': '[[ "$*" = "inspect -z -B "*.macho" --show-mach-boot-properties" ]] || exit 1\necho "kcbz: $KCBZ"',
                'md5': 'echo "$DIGEST"',
            }
            for name, body in commands.items():
                path = root / name
                path.write_text('#!/usr/bin/env bash\n' + body + '\n')
                path.chmod(0o700)
            good = 'one true recoveryOS\nState: Paired\nKernel CTRR Status: Disabled'
            for policy, kcbz, digest, expected in (
                    (good, '0', 'expected', 0), (good, '1', 'expected', 1),
                    (good, '0', 'damaged', 1), (good.replace('Paired', 'Unpaired'), '0', 'expected', 1),
                    (good.replace('Disabled', 'Enabled'), '0', 'expected', 1),
                    (good.replace('one true recoveryOS', ''), '0', 'expected', 1)):
                env = dict(os.environ, PATH=directory + ':' + os.environ['PATH'],
                           POLICY=policy, KCBZ=kcbz, DIGEST=digest)
                proc = subprocess.run(['bash', str(root / 'check.sh')], env=env, capture_output=True)
                self.assertEqual(proc.returncode, expected, proc.stderr)
