# SPDX-License-Identifier: MIT
"""Aurora trees and Aura watchdog bring-up. Host process only; no device and no boot."""
import hashlib
import os
from pathlib import Path
import unittest
from unittest import mock

HERE = Path(__file__).resolve().parent
import sys
sys.path[:0] = [str(HERE), str(HERE.parent / 't6000-stage'), str(HERE.parent / 'j314s-adt-transfer'),
                str(HERE.parent / 'j314s-aic'), str(HERE.parent / 'm1-native-boot/b1')]
import prerequisite as pre
import recovery_check as check
from test_recovery import tree
from test_b1 import adt_build

ADT = os.getenv('SF_ADT_COLLECTION')
AURA = os.getenv('SF_AURA')


class Prerequisite(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not ADT or not AURA:
            raise unittest.SkipTest('set SF_ADT_COLLECTION and SF_AURA')
        cls.tmp, cls.binary = pre.compile_wdt(pre.aura_src())
        cls.addClassCleanup(cls.tmp.cleanup)
        cls.trees = pre.collection()

    def test_reviewed_sources(self):
        self.assertEqual(hashlib.sha256((pre.aura_src() / 'src/wdt.c').read_bytes()).hexdigest(), pre.WDT_SHA)
        for version, digest in pre.HASHES.items():
            path = self.trees / 'extracted' / version / 't6000-j314s.txt'
            self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), digest)

    def test_public_trees_cannot_arm(self):
        for version in pre.RESTORE:
            with self.subTest(version=version):
                got = pre.public_tree(self.binary, self.trees, version)
                self.assertEqual(got['watchdog']['arm'], -1)
                self.assertEqual(got['tree']['tree.watchdog-version'], 'UNKNOWN')
                self.assertEqual(got['tree']['tree.usb0'], 'MATCH')

    def test_blank_version_leaves_the_secondary_watchdog(self):
        blob = pre.packed(self.trees, '13.5', 't6000-j314s')
        ran = pre.run_wdt(self.binary, blob)
        self.assertEqual(ran['version'], 0)
        self.assertEqual(ran['disable_secondary'], 0xffffffff)
        self.assertEqual(ran['arm'], -1)

    def test_synthetic_versions(self):
        blob = pre.packed(self.trees, '13.5', 't6000-j314s')
        armed = pre.synthetic(self.binary, blob, 2, True, True)
        self.assertEqual((armed['arm'], armed['arm_ctl'], armed['arm_alarm']), (0, 4, 60))
        pre.synthetic(self.binary, blob, 3, False, True)
        pre.synthetic(self.binary, blob, 1, False, False)

    def test_other_machines_are_rejected(self):
        for name in pre.OTHER:
            with self.subTest(name=name), self.assertRaisesRegex(check.ValidationError, 'not a J314s'):
                check.check_tree(pre.packed(self.trees, '13.5', name))

    def test_changed_watchdog_source_is_refused(self):
        with mock.patch.object(pre, 'WDT_SHA', '0' * 64), self.assertRaisesRegex(check.ValidationError, 'reviewed'):
            pre.compile_wdt(pre.aura_src())

    def test_command_stays_blocked(self):
        result = pre.run()
        self.assertEqual(result['status'], 'BLOCKED')
        self.assertIs(result['execution_permitted'], False)
        self.assertIs(result['hardware_boot_observed'], False)
        self.assertIn('prerequisite.watchdog-version', result['open'])
        self.assertIn('tree', result['open'])
        self.assertIn('window.board', result['open'])
        self.assertEqual(result['controls']['version-2']['arm'], 0)

    def test_complete_synthetic_tree_still_needs_a_real_version(self):
        ran = pre.run_wdt(self.binary, adt_build(tree()))
        self.assertEqual(ran['version'], 2)
        self.assertEqual(ran['arm'], 0)
        self.assertEqual(ran['primary'], pre.WDT_PHYS)


class MissingInputs(unittest.TestCase):
    def test_missing_collection_is_rejected(self):
        with mock.patch.dict(os.environ, {'SF_ADT_COLLECTION': ''}, clear=False), \
                mock.patch('sys.stdout'):
            self.assertEqual(pre.main([]), 1)


if __name__ == '__main__':
    unittest.main()
