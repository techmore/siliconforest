# SPDX-License-Identifier: MIT
"""Host-only checks of the J314s update/recovery readiness inspector. No disk writes."""
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import update_ready as ready


LIVE = b'live-stage2-##aura_ver##1.0.0b23\x00'
QUEUED = b'queued-stage2-##aura_ver##1.0.0b23.2-2-gf9939cd4\x00'


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


class Fixture:
    def __init__(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.esp = self.root / 'esp'
        self.chosen = self.root / 'chosen'
        self.tools = self.root / 'tools'
        self.units = self.root / 'units'
        self.attempts = self.root / 'attempts'
        write(self.esp / 'm1n1/boot.bin', LIVE)
        write(self.esp / 'm1n1/boot.bin.next', QUEUED)
        digest = hashlib.sha256(QUEUED).hexdigest()
        record = {'path': 'm1n1/boot.bin.next', 'sha256': digest, 'generation': 1}
        write(self.esp / 'm1n1/boot.bin.next.json', json.dumps(record).encode())
        write(self.esp / 'aura-try', b'armed\nm1n1/boot.bin.next\n')
        factory = bytearray(b'\x00' * 512)
        factory[100:116] = b'AURORA-S1-CFG01\x00'
        factory[400:412] = b'##aura_ver##'
        factory[412:421] = b'1.0.0b23\x00'
        write(self.esp / 'aurora/stage1.bin', bytes(factory))
        write(self.chosen / 'aurora,aura-stage1-version', b'1.0.0b23\x00')
        write(self.chosen / 'aurora,aura-stage2-version', b'1.0.0b23\x00')
        measure = self.chosen / 'aurora,boot-security/measurement@0'
        write(measure / 'stage', b'stage1\x00')
        write(measure / 'component', b'next-stage\x00')
        write(measure / 'sha256', hashlib.sha256(LIVE).digest())
        write(self.tools / 'aurora-install-stage2',
              b'arms <name>.next as a one-shot aura-try trial that aurora-stage2-commit makes live\n')
        write(self.tools / 'aurora-stage2-commit', b'TARGET=$esp/m1n1/boot.bin\n')
        write(self.tools / 'aurora-stage2',
              b"TRIAL_STAGE1\naura-try\nif current[0] == 'spent' and not trial:\n"
              b'rebooting to the configured Stage 2\n')
        write(self.units / 'aurora-stage2-commit.service',
              b'ConditionPathExists=/boot/efi/aura-try\n')
        write(self.units / 'aurora-stage2-guard.service',
              b'ConditionPathExists=/proc/device-tree/chosen/aurora,trial\n'
              b'Description=Return an uncommitted Aurora trial to the configured Stage 2\n')
        write(self.units / 'aurora-stage2-guard.timer',
              b'ConditionPathExists=/proc/device-tree/chosen/aurora,trial\nOnBootSec=12min\n')
        write(self.attempts / digest, json.dumps(record).encode())
        self.digest = digest

    def close(self):
        self.tmp.cleanup()

    def assess(self):
        return ready.assess(self.esp, self.chosen, self.tools, self.units, self.attempts)

    def hashes(self):
        paths = [self.esp / 'aura-try', self.esp / 'm1n1/boot.bin', self.esp / 'm1n1/boot.bin.next',
                 self.esp / 'm1n1/boot.bin.next.json', self.esp / 'aurora/stage1.bin']
        return {str(path): hashlib.sha256(path.read_bytes()).hexdigest() for path in paths}


class UpdateReady(unittest.TestCase):
    def setUp(self):
        self.fx = Fixture()
        self.addCleanup(self.fx.close)

    def test_armed_queue_names_stage1_and_blocks_picker_claim(self):
        before = self.fx.hashes()
        result = self.fx.assess()
        self.assertEqual(result['status'], 'BLOCKED')
        self.assertFalse(result['execution_permitted'])
        self.assertFalse(result['queued_image_consumed'])
        self.assertEqual(result['consumer']['next_boot'], 'enrolled-aura-stage1-aura-try')
        self.assertTrue(result['consumer']['this_boot_loaded_live_image'])
        self.assertFalse(result['consumer']['this_boot_is_trial'])
        self.assertEqual(result['recovery']['trial_fail_returns_to'], 'configured-stage2')
        self.assertFalse(result['recovery']['automatic_picker_return'])
        self.assertFalse(result['recovery']['usable_picker_return'])
        self.assertIn('recovery.picker', result['open'])
        self.assertIn('policy.writes', result['open'])
        self.assertEqual(self.fx.hashes(), before)
        self.assertEqual((self.fx.esp / 'aura-try').read_bytes(), b'armed\nm1n1/boot.bin.next\n')

    def test_digest_mismatch_is_not_ready(self):
        (self.fx.esp / 'm1n1/boot.bin.next').write_bytes(QUEUED + b'x')
        result = self.fx.assess()
        self.assertFalse(result['esp']['matches_update_record'])
        self.assertIn('queue.digest', result['open'])
        self.assertFalse(result['execution_permitted'])

    def test_spent_marker_is_not_an_armed_consumer(self):
        (self.fx.esp / 'aura-try').write_bytes(b'spent\nm1n1/boot.bin.next\n')
        result = self.fx.assess()
        self.assertNotEqual(result['consumer']['next_boot'], 'enrolled-aura-stage1-aura-try')
        self.assertIn('queue.armed-next', result['open'])

    def test_old_stage1_does_not_claim_trial_support(self):
        write(self.fx.chosen / 'aurora,aura-stage1-version', b'1.0.0b3\x00')
        result = self.fx.assess()
        self.assertFalse(result['consumer']['stage1_supports_trial'])
        self.assertIsNone(result['consumer']['next_boot'])
        self.assertIn('consumer.stage1', result['open'])

    def test_symlink_marker_is_rejected(self):
        marker = self.fx.esp / 'aura-try'
        marker.unlink()
        marker.symlink_to(self.fx.esp / 'm1n1/boot.bin')
        with self.assertRaises(ValueError):
            self.fx.assess()

    def test_cli_check_is_blocked(self):
        code = ready.main([
            'check', '--esp', str(self.fx.esp), '--chosen', str(self.fx.chosen),
            '--tools', str(self.fx.tools), '--units', str(self.fx.units),
            '--attempts', str(self.fx.attempts),
        ])
        self.assertEqual(code, ready.BLOCKED)

    def test_live_machine_if_queued(self):
        esp = Path('/boot/efi')
        if not (esp / 'm1n1/boot.bin.next').is_file() or not Path('/proc/device-tree/chosen').is_dir():
            self.skipTest('queued ESP image is not present')
        before = {
            name: hashlib.sha256((esp / name).read_bytes()).hexdigest()
            for name in ('aura-try', 'm1n1/boot.bin', 'm1n1/boot.bin.next', 'm1n1/boot.bin.next.json')
            if (esp / name).is_file()
        }
        result = ready.assess(
            esp, Path('/proc/device-tree/chosen'), ready.default_tools(),
            Path('/etc/systemd/system'), Path('/var/lib/aurora-stage2/attempts'))
        after = {
            name: hashlib.sha256((esp / name).read_bytes()).hexdigest()
            for name in before
        }
        self.assertEqual(before, after)
        self.assertFalse(result['execution_permitted'])
        self.assertEqual(result['status'], 'BLOCKED')
        self.assertFalse(result['recovery']['usable_picker_return'])
        chosen = Path('/proc/device-tree/chosen')
        observed = ready.inspect_chosen(chosen)
        self.assertEqual(result['consumer']['enrolled_stage1_version'], observed['stage1_version'])
        self.assertEqual(result['consumer']['this_boot_loaded_live_image'],
                         observed['next_stage_sha256'] == before['m1n1/boot.bin'])


if __name__ == '__main__':
    unittest.main()
