"""Compare the unmodified Aura entry with the lab dispatch on the same bytes. No hardware."""
import os
from pathlib import Path
import subprocess
import unittest

BIN, FIX, QEMU = Path(os.environ['SF_BIN']), Path(os.environ['SF_FIXTURES']), os.environ['SF_QEMU']
POLICIES = 'audit', 'enforce'
REFUSAL = 'this stage boots T8103 only (chip 0x%x)\n' % 0x6000
LOADER = 'PDSF: SiliconForest payload at 0x41001000'
UNSUPPORTED = 'Unknown payload at 0x41001000 (magic: 50445346)'
FAIL = 'No valid payload found'
# What Aura does when nothing could be started, by policy.
PROXY = ['usb_cdc_ready', 'usb_cdc_owns_carrier', 'fb_set_active 1', 'proxy_fallback', 'usb_init',
         'usb_iodev_init', 'uartproxy_run', 'result entry=(nil)']
REBOOT = PROXY[:3] + ['udelay', 'flush_and_reboot', 'result entry=(nil)']
FALLBACK = {'audit': PROXY, 'enforce': REBOOT}
ABSENT = ('none', 'none-signed', 'magic-short', 'unknown', 'config', 'chainload',
          'chainload-signed', 'linux', 'linux-signed', 'kernel-only-signed')


class Entry(unittest.TestCase):
    def run_stage(self, stage, policy, payload, chip='t6000', again=False):
        cmd = [QEMU, '-cpu', 'max', BIN / f'{stage}-{policy}', FIX / f'{chip}.adt', FIX / payload]
        p = subprocess.run(cmd + ['again'] * again, capture_output=True, text=True, timeout=20)
        self.assertEqual(p.returncode, 0, p.stdout[-800:] + p.stderr)
        self.assertEqual(p.stderr, '')
        return p.stdout

    def calls(self, log):
        """Stub calls after the device information."""
        log = log.split('Checking for payloads...\n')[1]
        return [line[1:] for line in log.splitlines() if line.startswith('@')]

    def test_t6000_reaches_refusal(self):
        for policy in POLICIES:
            with self.subTest(policy):
                log = self.run_stage('entry', policy, 'pdsf-signed')
                self.assertIn('Chip-ID: 0x6000\n', log)
                order = ['secboot: payloads: verified', LOADER, REFUSAL, FAIL]
                self.assertEqual([log.count(s) for s in order], [1] * 4, log)
                self.assertEqual(sorted(order, key=log.index), order)
                # Nothing but the normal failure path runs, and no kernel is set.
                self.assertEqual(self.calls(log), FALLBACK[policy])

    def test_unmodified_entry_never_reaches_loader(self):
        for policy in POLICIES:
            with self.subTest(policy):
                log = self.run_stage('stock', policy, 'pdsf-signed')
                self.assertIn('secboot: payloads: verified', log)
                self.assertIn(UNSUPPORTED, log)
                self.assertNotIn('PDSF:', log)
                self.assertEqual(self.calls(log), ['cpufreq_payload_boost'] * 2 + FALLBACK[policy])

    def test_refusal_repeats(self):
        log = self.run_stage('entry', 'audit', 'pdsf-signed', again=True)
        self.assertEqual(log.count(REFUSAL), 2)
        self.assertTrue(log.endswith('@again -1 entry=(nil)\n'), log)

    def test_chip_decides(self):
        """The same bytes pass the chip check on T8103 and stop on the record contents."""
        for policy in POLICIES:
            with self.subTest(policy):
                log = self.run_stage('entry', policy, 'pdsf-signed-end', 't8103')
                self.assertIn(LOADER, log)
                self.assertNotIn('boots T8103 only', log)
                self.assertIn('config and kernel records are both needed', log)
                self.assertEqual(self.calls(log), FALLBACK[policy])
                self.assertIn(REFUSAL, self.run_stage('entry', policy, 'pdsf-signed-end'))

    def test_damaged_list(self):
        log = self.run_stage('entry', 'enforce', 'pdsf-signed-damaged')
        self.assertIn('damaged record list', log)
        self.assertEqual(self.calls(log), REBOOT)

    def test_unverified_never_reaches_loader(self):
        for payload, verdict in [('pdsf-unsigned', 'unsigned'), ('pdsf-altered', 'bad-signature'),
                                 ('pdsf-other-key', 'unknown-key')]:
            for policy in POLICIES:
                with self.subTest(payload=payload, policy=policy):
                    log = self.run_stage('entry', policy, payload)
                    stock = self.run_stage('stock', policy, payload)
                    self.assertNotIn('PDSF:', log)
                    verdicts = [[x for x in s.splitlines() if x.startswith('secboot:')]
                                for s in (log, stock)]
                    self.assertEqual(*verdicts)
                    self.assertIn(f'payloads: {verdict} ', verdicts[0][0])
                    self.assertEqual(self.calls(log), FALLBACK[policy])
                    if policy == 'enforce':
                        self.assertEqual(log, stock)

    def test_missing_payload_unchanged(self):
        for payload in ABSENT:
            for policy in POLICIES:
                for chip in ('t6000', 't8103'):
                    with self.subTest(payload=payload, policy=policy, chip=chip):
                        log = self.run_stage('entry', policy, payload, chip)
                        self.assertEqual(log, self.run_stage('stock', policy, payload, chip))
                        self.assertNotIn('PDSF', log)

    def test_missing_payload_outcomes(self):
        """The comparison above covers real behavior: each outcome is checked by name."""
        for policy in POLICIES:
            for payload, text in [('none-signed', 'No more payloads at 0x41001000'),
                                  ('kernel-only-signed', 'Kernel found but no devicetree')]:
                with self.subTest(payload=payload, policy=policy):
                    log = self.run_stage('entry', policy, payload)
                    self.assertIn(text, log)
                    self.assertIn(FAIL, log)
                    self.assertEqual(self.calls(log)[-len(FALLBACK[policy]):], FALLBACK[policy])
            with self.subTest('linux', policy=policy):
                log = self.run_stage('entry', policy, 'linux-signed')
                self.assertIn('@kboot_boot', log)
                self.assertIn('Valid payload found', log)
                self.assertNotIn('entry=(nil)', log)
            with self.subTest('chainload', policy=policy):
                log = self.run_stage('entry', policy, 'chainload-signed')
                self.assertIn('@chainload_load 00000000-0000-0000-0000-000000000000;next.bin', log)
                self.assertIn('@chainload_var chosen.sf-test=1', log)
                self.assertIn('Valid payload found', log)
        self.assertIn('No more payloads at 0x41000000', self.run_stage('entry', 'audit', 'none'))
        self.assertIn('refusing payloads', self.run_stage('entry', 'enforce', 'none'))


if __name__ == '__main__':
    unittest.main()
