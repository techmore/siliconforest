"""Exercise the deployment CLI decisions on private fixtures only."""
import fcntl
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tools import j314s_deploy as deploy


class Deployment(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.esp = Path(tmp.name)
        (self.esp / 'm1n1').mkdir()
        self.boot = self.esp / deploy.BOOT
        self.boot.write_bytes(b'original')
        self.marker = self.esp / deploy.MARKER
        self.files = {deploy.LOADER: b'stage', deploy.PAYLOAD: b'kernel'}
        self.lock = self.esp / 'lock'
        self.lock.touch()
        self.machine = {'status': 'MATCH', 'target': {'recovery_verified': True}}
        self.firmware = dict(eligible=True, reasons=[])
        for ctx in (patch.object(deploy, 'ESP', self.esp), patch.object(deploy, 'LOCK', self.lock),
                    patch.object(deploy, 'LOCK_OWNER', os.getuid()),
                    patch.object(deploy.inventory, 'load', return_value={}),
                    patch.object(deploy.inventory, 'target_check', return_value=self.machine),
                    patch.object(deploy, 'inspect_firmware', return_value=self.firmware),
                    patch('os.path.ismount', return_value=True)):
            ctx.start()
            self.addCleanup(ctx.stop)

    def run_action(self, name):
        plan = deploy.live(self.files, name, None)
        self.assertFalse(plan['changed'])
        return deploy.live(self.files, name, plan['plan_sha256'])

    def test_inactive_rotation(self):
        tail = (5).to_bytes(8, 'little') + b'AURSIGT1'
        self.files[deploy.LOADER] = b'stage' + b'a' * 4096 + tail
        new = self.files.copy()
        new[deploy.LOADER] = b'stage' + b'b' * 4096 + tail
        self.run_action('install')
        rotate = deploy.rotate_live
        plan = rotate(self.files, new)
        with self.assertRaises(ValueError):
            rotate(self.files, new, 'wrong')
        with self.assertRaises(ValueError):
            rotate(self.files, dict(new, **{deploy.PAYLOAD: b'other'}))
        self.assertTrue(rotate(self.files, new, plan['plan_sha256'])['changed'])
        self.assertEqual(rotate(self.files, new)['writes'], [])
        reverse = rotate(self.files, new, restore=True)
        rotate(self.files, new, reverse['plan_sha256'], restore=True)
        self.assertEqual((self.esp / deploy.LOADER).read_bytes(), self.files[deploy.LOADER])
        self.assertFalse(self.marker.exists())
        self.marker.write_bytes(deploy.TRIAL)
        with self.assertRaises(ValueError):
            rotate(self.files, new)

    def test_full_trial_lifecycle(self):
        self.assertEqual(self.run_action('arm')['status'], 'BLOCKED')
        self.assertEqual(self.run_action('install')['status'], 'INSTALLED')
        self.assertFalse(self.marker.exists())
        self.assertFalse(self.run_action('install')['changed'])
        self.machine['target']['recovery_verified'] = False
        self.assertEqual(self.run_action('arm')['status'], 'BLOCKED')
        self.machine['target']['recovery_verified'] = True
        self.assertEqual(self.run_action('arm')['status'], 'ARMED')
        self.assertEqual(self.run_action('retire')['status'], 'BLOCKED')
        self.assertEqual(self.marker.read_bytes(), deploy.TRIAL)
        self.marker.write_bytes(deploy.transaction.SPENT)
        self.assertEqual(self.run_action('retire')['status'], 'RETIRED')
        self.assertFalse(self.marker.exists())
        self.assertEqual(self.boot.read_bytes(), b'original')

    def test_occupied(self):
        for state in (b'armed', b'spent'):
            data = state + b'\nm1n1/boot.bin.next\n'
            self.marker.write_bytes(data)
            for action in ('install', 'arm', 'retire'):
                self.assertEqual(self.run_action(action)['status'], 'BLOCKED')
                self.assertEqual(self.marker.read_bytes(), data)
        self.assertFalse((self.esp / 'sf').exists())

    def test_expired_plan_and_lock(self):
        plan = deploy.live(self.files, 'install', None)
        self.boot.write_bytes(b'changed')
        with self.assertRaises(ValueError):
            deploy.live(self.files, 'install', plan['plan_sha256'])
        with self.lock.open() as other:
            fcntl.flock(other, fcntl.LOCK_EX)
            with self.assertRaises(BlockingIOError):
                self.run_action('install')
        self.assertFalse((self.esp / 'sf').exists())

    def test_firmware_refusal(self):
        self.firmware.update(eligible=False, reasons=['wrong ESP'])
        self.assertIn('wrong ESP', self.run_action('install')['reasons'])
        self.assertFalse((self.esp / 'sf').exists())

    def test_changed_image_preserves_spent_marker(self):
        self.run_action('install')
        self.marker.write_bytes(deploy.transaction.SPENT)
        (self.esp / deploy.PAYLOAD).write_bytes(b'different')
        self.assertEqual(self.run_action('retire')['status'], 'BLOCKED')
        self.assertTrue(self.marker.exists())

    def test_preserve_pending_update(self):
        import json
        self.marker.write_bytes(b'armed\nm1n1/boot.bin.next\n')
        update = self.esp / 'm1n1/boot.bin.next'
        receipt = self.esp / 'm1n1/boot.bin.next.json'
        update.write_bytes(b'update')
        receipt.write_text(json.dumps(dict(path='m1n1/boot.bin.next', sha256=deploy.digest(b'update'))))
        pending = deploy.transaction.pending_update(self.esp)
        self.assertIsNotNone(pending)
        with self.assertRaises(ValueError):
            deploy.transaction.publish(self.esp, self.files, arm=True, pending=pending)
        self.assertEqual(self.run_action('install')['status'], 'INSTALLED')
        self.assertEqual(deploy.transaction.pending_update(self.esp), pending)
        self.assertEqual(self.run_action('arm')['status'], 'BLOCKED')
        update.write_bytes(b'changed')
        self.assertEqual(self.run_action('install')['status'], 'BLOCKED')
        with self.assertRaises(ValueError):
            deploy.transaction.publish(self.esp, self.files, arm=False, pending=pending)

    def test_commit_retains_receipt_but_releases_slot(self):
        import json
        attempts = self.esp / 'attempts'
        attempts.mkdir()
        digest = deploy.digest(self.boot.read_bytes())
        entry = dict(path='m1n1/boot.bin.next', sha256=digest)
        receipt = self.esp / 'm1n1/boot.bin.next.json'
        receipt.write_text(json.dumps(entry))
        previous = self.esp / 'm1n1/boot.bin.prev'
        previous.write_bytes(b'previous')
        with patch.object(deploy.transaction, 'ATTEMPTS', attempts):
            record = attempts / digest
            record.write_text(json.dumps(entry))
            self.assertEqual(self.run_action('install')['status'], 'BLOCKED')
            record.write_text(json.dumps(dict(entry, result='committed')))
            self.assertEqual(self.run_action('install')['status'], 'INSTALLED')
            plan = deploy.live(self.files, 'arm', None)
            previous.write_bytes(b'different')
            with self.assertRaises(ValueError):
                deploy.live(self.files, 'arm', plan['plan_sha256'])
            self.assertFalse(self.marker.exists())
            self.assertEqual(self.run_action('arm')['status'], 'ARMED')
            self.marker.write_bytes(deploy.transaction.SPENT)
            self.assertEqual(self.run_action('retire')['status'], 'RETIRED')
            self.assertEqual(json.loads(receipt.read_text()), entry)

    def test_defer_and_restore(self):
        import json
        self.run_action('install')
        original = b'armed\nm1n1/boot.bin.next\n'
        self.marker.write_bytes(original)
        update = self.esp / 'm1n1/boot.bin.next'
        update.write_bytes(b'queued')
        receipt = self.esp / 'm1n1/boot.bin.next.json'
        receipt.write_text(json.dumps(dict(path='m1n1/boot.bin.next', sha256=deploy.digest(b'queued'))))
        self.assertEqual(self.run_action('defer')['status'], 'DEFERRED')
        self.assertFalse(self.marker.exists())
        self.assertEqual(self.run_action('defer')['status'], 'BLOCKED')
        self.assertEqual(self.run_action('arm')['status'], 'ARMED')
        self.assertEqual(self.run_action('restore')['status'], 'BLOCKED')
        self.marker.write_bytes(deploy.transaction.SPENT)
        self.assertEqual(self.run_action('retire')['status'], 'RETIRED')
        update.write_bytes(b'changed')
        with self.assertRaises(ValueError):
            self.run_action('restore')
        update.write_bytes(b'queued')
        self.assertEqual(self.run_action('restore')['status'], 'RESTORED')
        self.assertEqual(self.marker.read_bytes(), original)
        self.assertEqual(self.boot.read_bytes(), b'original')
