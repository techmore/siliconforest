"""The fork's device match must never substitute for recovery evidence."""
import json
import subprocess
import sys
import unittest
from pathlib import Path

from tools.m1_host_inventory import load, target_check

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / 'fixtures/apple-platform'


class Target(unittest.TestCase):
    def test_identity(self):
        facts = load(FIXTURES / 't6000-j314s.json')
        result = target_check(facts)
        self.assertEqual(result['status'], 'MATCH')
        self.assertFalse(result['execution_permitted'])
        facts['services']['uart'][0]['base'] = '0x0'
        self.assertIn('services.uart', target_check(facts)['different'])

    def test_legacy(self):
        result = target_check(load(FIXTURES / 't8103-j293.json'))
        self.assertEqual(result['status'], 'BLOCKED')
        self.assertIn('soc', result['different'])

    def test_plan(self):
        plan = json.loads(subprocess.check_output([sys.executable, '-B', ROOT / 'tools/j314s_plan.py']))
        self.assertEqual(plan['target']['board_id'], 'J314sAP')
        self.assertFalse(plan['execution_permitted'])
        self.assertFalse(plan['target']['recovery_verified'])
        self.assertEqual(plan['actions_executed'], [])
