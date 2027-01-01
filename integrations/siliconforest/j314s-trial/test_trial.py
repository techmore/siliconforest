# SPDX-License-Identifier: MIT
"""Host-only checks of the J314s aura-try compatibility model. No device or disk."""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import trial_check as check

AURA = Path(os.getenv('SF_AURA') or check.DEFAULT_AURA)


class Marker(unittest.TestCase):
    def test_armed_path_matches_aura(self):
        self.assertEqual(check.armed_path(b'armed\nm1n1/sf-j314s.bin\n'), 'm1n1/sf-j314s.bin')
        self.assertEqual(check.armed_path(b'armed\nm1n1/boot-try.bin\n'), 'm1n1/boot-try.bin')
        self.assertEqual(check.armed_path(b'armed\nx\ntrailing'), 'x')
        self.assertIsNone(check.armed_path(b'spent\nm1n1/sf-j314s.bin\n'))
        self.assertIsNone(check.armed_path(b'armed\nno-newline'))
        self.assertIsNone(check.armed_path(b'armed'))
        self.assertIsNone(check.armed_path(b'armed\n\xff\n'))

    def test_fat_path_grammar(self):
        self.assertTrue(check.valid_fat_path('aurora/stage2.bin'))
        for path in ('', 'aurora/a\0b', 'aurora/a\x1fb', 'aurora//b', 'aurora/./b', 'aurora/../b',
                     'aurora\\stage2.bin', 'aurora;stage2.bin'):
            self.assertFalse(check.valid_fat_path(path), path)

    def test_spend_is_one_time_and_writes_one_block(self):
        model = check.simulate()
        self.assertEqual(model['first_path'], 'm1n1/sf-j314s.bin')
        self.assertEqual(model['first_writes'], [2])
        self.assertEqual(model['first_flushes'], 1)
        self.assertTrue(model['first_spent'])
        self.assertIsNone(model['second_path'])
        self.assertEqual(model['second_writes'], [2])
        self.assertIsNone(model['spent_path'])
        self.assertEqual(model['spent_writes'], [])
        self.assertIsNone(model['later_stage_path'])
        self.assertEqual(model['later_stage_writes'], [])
        self.assertIsNone(model['invalid_path'])
        self.assertEqual(model['invalid_writes'], [])
        self.assertTrue(model['untouched_without_take'])

    def test_spend_refuses_a_block_that_does_not_hold_the_marker(self):
        marker = b'armed\nm1n1/sf-j314s.bin\n'
        esp = check.MemoryEsp(marker)
        other = bytearray(marker)
        other[10] ^= 1
        self.assertFalse(esp.spend(bytes(other)))
        self.assertEqual(esp.writes, [])
        self.assertTrue(esp.contents().startswith(check.ARMED))


class Sources(unittest.TestCase):
    def test_pinned_aura_contract(self):
        if not AURA.is_dir():
            self.skipTest('Aura checkout is missing')
        with mock.patch.dict(os.environ, {'SF_AURA': str(AURA)}):
            aura = check.inspect_aura(AURA)
        self.assertEqual(aura['pin'], check.AURA_PIN)
        self.assertEqual(aura['window_ms'], 15000)
        self.assertEqual(aura['trial_watchdog_s'], 178)
        self.assertLess(aura['window_ms'], aura['trial_watchdog_s'] * 1000 // 2)
        self.assertEqual(set(aura['files']), set(check.HASHES))

    def test_changed_aura_file_is_rejected(self):
        if not AURA.is_dir():
            self.skipTest('Aura checkout is missing')
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for rel in check.HASHES:
                dest = root / rel
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes((AURA / rel).read_bytes())
            (root / 'rust/src/trial.rs').write_text('changed\n')
            with self.assertRaises(check.Rejected):
                check.inspect_aura(root)

    def test_reader_refuses_the_marker(self):
        reader = check.inspect_reader()
        self.assertTrue(reader['base_refuses_marker'])

    def test_policy_forbids_writes_and_automatic_reboot(self):
        policy = check.inspect_policy()
        self.assertFalse(policy['internal_storage_writes'])
        self.assertFalse(policy['boot_policy_changes'])
        self.assertFalse(policy['automatic_reboot'])
        self.assertTrue(policy['preserve_boot_default'])
        self.assertFalse(policy['unattended_retry'])
        self.assertEqual(policy['destinations'], ['existing-boot-picker', 'macos'])
        self.assertFalse(policy['recovery_verified'])


class Assess(unittest.TestCase):
    def test_assess_is_blocked_without_permitting_execution(self):
        if not AURA.is_dir():
            self.skipTest('Aura checkout is missing')
        with mock.patch.dict(os.environ, {'SF_AURA': str(AURA)}):
            result = check.assess()
        self.assertEqual(result['status'], 'BLOCKED')
        self.assertFalse(result['execution_permitted'])
        self.assertFalse(result['hardware_boot_observed'])
        self.assertTrue(result['persistent_changes'])
        self.assertFalse(result['j314s_policy']['internal_storage_writes'])
        self.assertTrue(result['file_reader']['base_refuses_marker'])
        self.assertEqual(result['source'][0]['status'], 'MATCH')
        self.assertIn('policy.spend-marker', result['open'])
        self.assertIn('policy.automatic-reboot', result['open'])
        self.assertNotIn('reader.aura-try', result['open'])
        self.assertIn('evidence.hardware-trial', result['open'])
        self.assertEqual(check.main(['assess']), check.BLOCKED)

    def test_missing_aura_is_rejected(self):
        with mock.patch.dict(os.environ, {'SF_AURA': '/no/such/aura'}):
            self.assertEqual(check.main(['assess']), 1)

    def test_cli_simulate_does_not_need_aura(self):
        self.assertEqual(check.main(['simulate']), 0)


if __name__ == '__main__':
    unittest.main()
