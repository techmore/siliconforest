"""Fixture-only checks of J314s firmware eligibility. No mounts or device writes."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tools import j314s_firmware as firmware


UUID = 'aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee'
OTHER = 'ffffffff-1111-2222-3333-444444444444'


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(data, str):
        data = data.encode()
    path.write_bytes(data)


def dt(path, text):
    write(path, text.encode() + b'\x00')


def u32(path, value):
    write(path, int(value).to_bytes(4, 'big'))


class Fixture:
    def __init__(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.esp = self.root / 'esp'
        self.esp.mkdir()
        self.tree = self.root / 'device-tree'
        self.chosen = self.tree / 'chosen'
        self.sys_dev = self.root / 'sys-dev-block'
        self.sys_class = self.root / 'sys-class-block'
        self.mountinfo = self.root / 'mountinfo'
        self.policy = self.root / 'j314s.json'
        self.policy.write_text(json.dumps({
            'schema_version': 1,
            'execution_mode': 'offline_only',
            'roles': {'target': {'board_id': 'J314sAP', 'soc_id': 'T6000'}},
            'safety': {'boot_policy_changes': False},
        }))
        dt(self.tree / 'compatible', 'apple,j314s')
        write(self.tree / 'compatible', b'apple,j314s\x00apple,t6000\x00apple,arm-platform\x00')
        dt(self.chosen / 'aurora,efi-system-partition', UUID)
        dt(self.chosen / 'asahi,efi-system-partition', UUID)
        dt(self.chosen / 'aurora,aura-stage1-version', '1.0.0b23')
        dt(self.chosen / 'asahi,m1n1-stage1-version', '1.0.0b23')
        security = self.chosen / 'aurora,boot-security'
        dt(security / 'compatible', 'aurora,boot-security-v1')
        dt(security / 'policy', 'enforce')
        dt(security / 'state', 'verified')
        dt(security / 'flavour', 'dev')
        dt(security / 'stage1-flavour', 'dev')
        measure = security / 'measurement@0'
        dt(measure / 'stage', 'stage1')
        dt(measure / 'policy', 'enforce')
        dt(measure / 'component', 'next-stage')
        dt(measure / 'verdict', 'verified')
        u32(measure / 'security-version', 7)
        write(self.sys_dev / '8:1' / 'uevent', f'PARTUUID={UUID}\n')
        write(self.sys_class / 'fixturep1' / 'uevent', f'PARTUUID={UUID}\n')
        self.mountinfo.write_text(
            f'1 0 8:1 / {self.esp} rw - vfat /dev/fixturep1 rw\n')
        self.patches = [
            patch.object(firmware, 'TREE', self.tree),
            patch.object(firmware, 'CHOSEN', self.chosen),
            patch.object(firmware, 'MOUNTINFO', self.mountinfo),
            patch.object(firmware, 'SYS_DEV_BLOCK', self.sys_dev),
            patch.object(firmware, 'SYS_CLASS_BLOCK', self.sys_class),
            patch.object(firmware, 'POLICY', self.policy),
        ]

    def start(self):
        for item in self.patches:
            item.start()

    def close(self):
        for item in self.patches:
            item.stop()
        self.tmp.cleanup()

    def inspect(self):
        return firmware.inspect_firmware(self.esp)

    def snapshot(self):
        recorded = {}
        for path in sorted(self.root.rglob('*')):
            if path.is_file():
                recorded[str(path.relative_to(self.root))] = path.read_bytes()
        return recorded


class FirmwareEligibility(unittest.TestCase):
    def setUp(self):
        self.fx = Fixture()
        self.fx.start()
        self.addCleanup(self.fx.close)

    def assert_denied(self, result, fragment):
        self.assertIs(result['eligible'], False)
        self.assertTrue(result['reasons'])
        self.assertTrue(any(fragment in reason for reason in result['reasons']), result['reasons'])
        blob = json.dumps(result)
        self.assertNotIn(UUID, blob)
        self.assertNotIn(OTHER, blob)
        self.assertNotIn('/dev/', blob)

    def test_matching_signed_enforce_fixture_is_eligible(self):
        before = self.fx.snapshot()
        result = self.fx.inspect()
        self.assertEqual(result, {'eligible': True, 'reasons': []})
        self.assertEqual(self.fx.snapshot(), before)
        blob = json.dumps(result)
        self.assertNotIn(UUID, blob)

    def test_uuid_mismatch_is_denied_without_identifiers(self):
        dt(self.fx.chosen / 'aurora,efi-system-partition', OTHER)
        dt(self.fx.chosen / 'asahi,efi-system-partition', OTHER)
        self.assert_denied(self.fx.inspect(), 'does not match')

    def test_non_fat_mount_is_denied(self):
        self.fx.mountinfo.write_text(
            f'1 0 8:1 / {self.fx.esp} rw - ext4 /dev/fixturep1 rw\n')
        self.assert_denied(self.fx.inspect(), 'not FAT')

    def test_unknown_policy_is_denied(self):
        dt(self.fx.chosen / 'aurora,boot-security' / 'policy', 'mystery')
        self.assert_denied(self.fx.inspect(), 'policy is unknown')

    def test_weaker_policy_is_denied(self):
        for policy in ('off', 'audit'):
            dt(self.fx.chosen / 'aurora,boot-security' / 'policy', policy)
            dt(self.fx.chosen / 'aurora,boot-security' / 'measurement@0' / 'policy', policy)
            self.assert_denied(self.fx.inspect(), 'weaker than enforce')

    def test_unverified_next_stage_is_denied(self):
        dt(self.fx.chosen / 'aurora,boot-security' / 'measurement@0' / 'verdict', 'unsigned')
        self.assert_denied(self.fx.inspect(), 'not verified')

    def test_unknown_verdict_is_denied(self):
        dt(self.fx.chosen / 'aurora,boot-security' / 'measurement@0' / 'verdict', 'maybe')
        self.assert_denied(self.fx.inspect(), 'verdict is unknown')

    def test_old_stage1_does_not_support_trial(self):
        dt(self.fx.chosen / 'aurora,aura-stage1-version', '1.0.0b3')
        dt(self.fx.chosen / 'asahi,m1n1-stage1-version', '1.0.0b3')
        self.assert_denied(self.fx.inspect(), 'does not support')

    def test_unknown_stage1_version_is_denied(self):
        dt(self.fx.chosen / 'aurora,aura-stage1-version', 'not-a-version')
        self.assert_denied(self.fx.inspect(), 'Stage 1 version is unknown')

    def test_inactive_destination_is_distinct_from_trial(self):
        dt(self.fx.chosen / 'aurora,boot-security/policy', 'off')
        self.assertTrue(firmware.inspect_destination(self.fx.esp)['eligible'])
        self.assertFalse(self.fx.inspect()['eligible'])
        dt(self.fx.chosen / 'aurora,efi-system-partition', OTHER)
        self.assertFalse(firmware.inspect_destination(self.fx.esp)['eligible'])

    def test_trial_requires_matching_key_id(self):
        def check():
            return firmware.inspect_firmware(self.fx.esp, candidate_key_id=b'abcdefgh')
        key = self.fx.chosen / 'aurora,boot-security/measurement@0/key-id'
        self.assertFalse(check()['eligible'])
        write(key, b'12345678')
        self.assertFalse(check()['eligible'])
        write(key, b'abcdefgh')
        self.assertTrue(check()['eligible'])

    def test_wrong_board_is_denied(self):
        write(self.fx.tree / 'compatible', b'apple,j293\x00apple,t8103\x00')
        self.assert_denied(self.fx.inspect(), 'not J314s/T6000')

    def test_missing_aurora_uuid_is_denied(self):
        (self.fx.chosen / 'aurora,efi-system-partition').unlink()
        self.assert_denied(self.fx.inspect(), 'chosen ESP partition is unknown')

    def test_conflicting_chosen_uuids_are_denied(self):
        dt(self.fx.chosen / 'asahi,efi-system-partition', OTHER)
        self.assert_denied(self.fx.inspect(), 'records disagree')

    def test_policy_change_flag_is_denied(self):
        data = json.loads(self.fx.policy.read_text())
        data['safety']['boot_policy_changes'] = True
        self.fx.policy.write_text(json.dumps(data))
        self.assert_denied(self.fx.inspect(), 'boot-policy changes')

    def test_low_security_version_is_denied(self):
        u32(self.fx.chosen / 'aurora,boot-security' / 'measurement@0' / 'security-version', 6)
        self.assert_denied(self.fx.inspect(), 'below the signed floor')

    def test_missing_boot_security_is_denied(self):
        security = self.fx.chosen / 'aurora,boot-security'
        for path in sorted(security.rglob('*'), reverse=True):
            if path.is_file():
                path.unlink()
            elif path.is_dir():
                path.rmdir()
        security.rmdir()
        self.assert_denied(self.fx.inspect(), 'boot-security record is unknown')

    def test_partial_state_is_denied(self):
        dt(self.fx.chosen / 'aurora,boot-security' / 'state', 'partial')
        self.assert_denied(self.fx.inspect(), 'weaker than verified')

    def test_unmounted_esp_is_denied(self):
        self.fx.mountinfo.write_text('1 0 8:1 / /elsewhere rw - vfat /dev/fixturep1 rw\n')
        self.assert_denied(self.fx.inspect(), 'not a unique mounted filesystem')


if __name__ == '__main__':
    unittest.main()
