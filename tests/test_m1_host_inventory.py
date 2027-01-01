# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Chris Kearney and the SiliconForest contributors
"""Host inventory and T8103-assumption checks, on public device tree facts only."""
import contextlib
import copy
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from tools import m1_host_inventory as inv
from tools.lab import ValidationError

ROOT = Path(__file__).resolve().parents[1]
T8103 = ROOT / 'fixtures/apple-platform/t8103-j293.json'
T6000 = ROOT / 'fixtures/apple-platform/t6000-j314s.json'


def document(path):
    return json.loads(path.read_text())


def statuses(facts):
    return {item['id']: item['status'] for item in inv.check(facts)['checks']}


def unpack(nodes, root):
    """Write a fixture as the directory Linux would expose."""
    for path, properties in nodes.items():
        (root / path).mkdir(parents=True, exist_ok=True)
        for name, value in properties.items():
            (root / path / name).write_bytes(inv.FixtureTree.encode(path, name, value))


class HostInventoryTests(unittest.TestCase):
    def setUp(self):
        self.t8103, self.t6000 = document(T8103), document(T6000)

    def facts(self, doc):
        return inv.inventory(inv.FixtureTree(doc['nodes']), doc['midr_parts'])

    def test_t8103_matches_every_assumption(self):
        report = inv.check(self.facts(self.t8103))
        self.assertEqual(report['status'], 'T8103_ASSUMPTIONS_MATCH')
        self.assertEqual(set(statuses(self.facts(self.t8103)).values()), {'MATCH'})

    def test_t6000_fails_every_assumption_explicitly(self):
        report = inv.check(self.facts(self.t6000))
        self.assertEqual(report['status'], 'BLOCKED')
        self.assertEqual(report['open'], [item.ident for item in inv.CHECKS])
        status = statuses(self.facts(self.t6000))
        self.assertEqual(status.pop('boot.cpu-start'), 'UNPROVEN')
        self.assertEqual(set(status.values()), {'BLOCKED'})
        self.assertTrue(all(item['consequence'] for item in report['checks']))

    def test_t6000_facts(self):
        facts = self.facts(self.t6000)
        self.assertEqual(facts['memory']['base_1gib'], '0x10000000000')
        self.assertEqual(facts['aic'], {'version': 2, 'interrupt_cells': 4,
                                       'reg': [['0x28e100000', '0xc000'], ['0x28e10c000', '0x4']]})
        self.assertEqual([c['cpus'] for c in facts['cpus']['clusters']], [2, 4, 4])
        self.assertEqual(facts['services']['uart'][0]['irq'], 1097)

    def test_no_report_claims_support_or_a_boot(self):
        for doc in (self.t8103, self.t6000):
            report = inv.check(self.facts(doc))
            self.assertIs(report['support_enabled'], False)
            self.assertIs(report['hardware_boot_observed'], False)
            self.assertTrue(report['not_observable_here'] and report['limits'])

    def test_assumptions_still_exist_in_the_code(self):
        for item in inv.CHECKS:
            self.assertTrue(item.sources or item.external, item.ident)
            for path, text in item.sources:
                with self.subTest(check=item.ident, path=path):
                    self.assertIn(text, (ROOT / path).read_text())
        self.assertEqual(len({item.ident for item in inv.CHECKS}), len(inv.CHECKS))

    def test_single_changed_fact_fails_only_its_check(self):
        changes = {
            'boot.cpu-count': lambda n: n.update({'cpus/cpu@10104': {
                'device_type': ['cpu'], 'compatible': ['apple,firestorm'], 'reg': [0, 0x10104]}}),
            'boot.watchdog': lambda n: n['soc/watchdog@23d2b0000'].update(reg=[2, 0x3d2c0000, 0, 0x4000]),
            'aic.irq-number': lambda n: n['soc/serial@235200000'].update(interrupts=[0, 1024, 4]),
            'device-tree.uart0': lambda n: n['soc/serial@235200000'].update(reg=[2, 0x35208000, 0, 0x1000]),
            'memory.physical-limit': lambda n: n['memory@800000000'].update(reg=[8, 0, 8, 0x4000]),
        }
        for ident, change in changes.items():
            with self.subTest(ident):
                doc = copy.deepcopy(self.t8103)
                change(doc['nodes'])
                self.assertEqual(inv.check(self.facts(doc))['open'], [ident])

    def test_unobserved_facts_block(self):
        doc = copy.deepcopy(self.t8103)
        del doc['nodes']['soc/watchdog@23d2b0000']
        doc['midr_parts'] = None
        report = inv.check(self.facts(doc))
        self.assertEqual(report['status'], 'BLOCKED')
        self.assertEqual(report['open'], ['boot.midr-parts', 'boot.watchdog'])
        self.assertEqual({statuses(self.facts(doc))[i] for i in report['open']}, {'UNKNOWN'})

    def test_malformed_trees_are_rejected(self):
        aic = 'soc/interrupt-controller@23b100000'
        changes = (
            lambda n: n[''].update(compatible=['apple,j293', 'apple,t8103', 'apple,t6000']),
            lambda n: n[''].update(compatible=['qemu,virt']),
            lambda n: n.pop(aic),
            lambda n: n.update({'soc/interrupt-controller@1': n[aic]}),
            lambda n: n[aic].update(reg=[2, 0x3b100000, 0]),
            lambda n: n['soc'].update({'#address-cells': [1]}),
            lambda n: n['soc/serial@235200000'].update(interrupts=[1, 605, 4]),
            lambda n: n['cpus/cpu@1'].update(reg=[0, 0]),
            lambda n: n['cpus/cpu@1'].update(compatible=['apple,firestorm']),
            lambda n: n.pop('memory@800000000'),
            lambda n: n['memory@800000000'].update(reg=[0xffffffff, 0, 2, 0]),
        )
        for index, change in enumerate(changes):
            with self.subTest(index):
                doc = copy.deepcopy(self.t8103)
                change(doc['nodes'])
                with self.assertRaises(ValidationError):
                    self.facts(doc)

    def test_directory_reader_agrees_and_opens_only_the_allowlist(self):
        for doc in (self.t8103, self.t6000):
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                unpack(doc['nodes'], root)
                (root / 'chosen').mkdir()
                for private in ('serial-number', 'model', 'chosen/bootargs', 'chosen/kaslr-seed'):
                    (root / private).write_bytes(b'PRIVATE-VALUE\0')
                opened, real = [], os.open

                def spy(path, flags, *rest, **kwargs):
                    opened.append((Path(path).name, flags))
                    return real(path, flags, *rest, **kwargs)
                with mock.patch.object(inv.os, 'open', spy):
                    facts = inv.inventory(inv.DirectoryTree(root), doc['midr_parts'])
                self.assertEqual(facts, self.facts(doc))
                self.assertNotIn('PRIVATE', json.dumps(facts))
                self.assertLessEqual({name for name, _ in opened}, inv.PROPERTIES)
                self.assertFalse([f for _, f in opened if f & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC)])

    def test_directory_reader_refuses_links_and_large_properties(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'secret').write_bytes(b'x\0')
            (root / 'compatible').symlink_to(root / 'secret')
            with self.assertRaises(OSError):
                inv.DirectoryTree(root).read('', 'compatible')
            (root / 'reg').write_bytes(bytes(inv.MAX_PROPERTY + 1))
            with self.assertRaises(ValidationError):
                inv.DirectoryTree(root).read('', 'reg')
        with self.assertRaises(ValidationError):
            inv.prop(inv.FixtureTree(self.t8103['nodes']), '', 'serial-number')

    def test_memory_is_rounded_outwards(self):
        doc = copy.deepcopy(self.t6000)
        doc['nodes']['memory@10000000000']['reg'] = [0x100, 0x225c000, 7, 0xccdcc000, 0x107, 0xcf364000, 0, 0x4000]
        self.assertEqual(self.facts(doc)['memory'], {'base_1gib': '0x10000000000', 'end_1gib': '0x10800000000'})

    def test_command_line(self):
        def run(*args):
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = inv.main([str(a) for a in args])
            return code, json.loads(out.getvalue())
        self.assertEqual(run('check', T8103)[0], 0)
        self.assertEqual(run('check', T6000)[0], inv.BLOCKED)
        code, result = run('compare', T8103, T6000)
        self.assertEqual((code, result['same']), (0, ['schema_version']))
        self.assertEqual(result['different']['aic.version'], [1, 2])
        self.assertEqual(run('check', ROOT / 'config/targets/m1-mbp13.json')[0], 1)
        self.assertEqual(run('check', ROOT / 'missing')[0], 1)


class BoardRecognitionTests(unittest.TestCase):
    def test_identify_without_m1_peripherals(self):
        for target, chip in [('J293', 't8103'), ('J313', 't8103'), ('J314s', 't6000'),
                             ('J773g', 't8132'), ('J773s', 't6040')]:
            with self.subTest(target=target):
                result = inv.identify(inv.FixtureTree({'': {'compatible': [
                    'apple,' + target.lower(), 'apple,' + chip, 'apple,arm-platform']}}))
                self.assertEqual(result['target'], target)
                self.assertFalse(result['install_eligible'])
                self.assertFalse(result['support_enabled'])

    def test_wrong_or_ambiguous_soc(self):
        wrong = ['apple,j314s', 'apple,t8103']
        self.assertEqual(inv.identify(inv.FixtureTree({'': {'compatible': wrong}}))['status'], 'BLOCKED')
        with self.assertRaises(ValidationError):
            inv.identify(inv.FixtureTree({'': {'compatible': wrong + ['apple,t6000']}}))


if __name__ == '__main__':
    unittest.main()
