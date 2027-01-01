# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Chris Kearney and the SiliconForest contributors
"""T6000 kernel configuration check.

The ordinary tests need no kernel source. SF_T6000_XNU=<base tree>/src/Kernel/xnu adds the tests
that run GNU make, clang, tcsh, unifdef and cmake on the pinned source; without it they are not defined, so a run that
lists no PinnedSourceTests says nothing about that source.
"""
import contextlib
import copy
import io
import json
import os
from pathlib import Path
import re
import tempfile
import unittest
from unittest import mock

from tools import m1_host_inventory as inv
from tools import t6000_kernel_config as cfg
from tools.lab import ValidationError

ROOT = Path(__file__).resolve().parents[1]
T8103 = ROOT / 'fixtures/apple-platform/t8103-j293.json'
T6000 = ROOT / 'fixtures/apple-platform/t6000-j314s.json'

# What collect() returned for the pinned source; PinnedSourceTests compares it with the source.
GUARD = ('{0}: error: "M1 {1} the explicit native DEBUG or DEVELOPMENT bringup configuration"')
FLAGS = ['-DARM64_BOARD_CONFIG_{0}', '-DCURRENT_MACHINE_CONFIG_LC={1}', '-mcpu=apple-m1',
         '-D__ARM_ARCH_8_2__=1', '-DDARWIN_LAB_M1_BRINGUP=1']
EVIDENCE = {
    'T8103': {
        'supported': True, 'own_boards': ['ARM64_BOARD_CONFIG_T8103'], 'large_memory': True, 'master': True,
        'flags_from': 'T8103', 'flags': [f.format('T8103', 't8103') for f in FLAGS],
        'boards': ['ARM64_BOARD_CONFIG_T8103'], 'ips': 2,
        'max_cpus': 8, 'max_cpu_clusters': 2, 'max_cpu_cluster_phy_id': 1,
        'private_selectors': [], 'private_header': False,
        'errors': {cfg.START: [], cfg.CACHES: []}, 'el2_entry': True,
    },
    'T6000': {
        'supported': False, 'own_boards': [], 'large_memory': False, 'master': False,
        'flags_from': 'T8103, board macro replaced', 'flags': [f.format('T6000', 't6000') for f in FLAGS],
        'boards': ['ARM64_BOARD_CONFIG_T6000'], 'ips': 3,
        'max_cpus': 20, 'max_cpu_clusters': 6, 'max_cpu_cluster_phy_id': 10,
        'private_selectors': ['KERNEL_INTEGRITY_CTRR', 'PMAP_CS', 'PMAP_CS_ENABLE', 'XNU_MONITOR'],
        'private_header': True,
        'errors': {
            cfg.START: [GUARD.format('osfmk/arm64/m1_progress_entry.inc:9:2', 'progress requires')],
            cfg.CACHES: [GUARD.format('osfmk/arm64/m1_cache_helpers.inc:11:2', 'cache wrappers require')]},
        'el2_entry': False,
    },
}
LAYOUT = {'ARM64_LINK_ADDR': ['0xfffffe0007004000'], 'ARM64_KC_BASE': ['0xfffffe0006000000'],
          'ARM64_PLKSEG_ADDR': ['0xfffffe0004004000']}
SELECTION = {'layout': LAYOUT, 'control_layout': LAYOUT, 'flags_differ': [],
             'options': {'DEVELOPMENT': 213, 'DEBUG': 217}, 'options_differ': {'DEVELOPMENT': [], 'DEBUG': []},
             'refused': ['RELEASE', 'KASAN'], 'control_changed': []}
# The same with --diagnostic: T6000 is selected by its own flags, and the rest does not change.
DIAGNOSTIC = {
    'T8103': {**EVIDENCE['T8103'], 'selection': SELECTION},
    'T6000': {**EVIDENCE['T6000'], 'supported': True, 'own_boards': ['ARM64_BOARD_CONFIG_T6000'],
              'large_memory': True, 'master': True, 'flags_from': 'T6000', 'selection': SELECTION},
}
# A T6000 configuration as it would have to be. No such source exists.
WANTED = {**EVIDENCE['T6000'], 'supported': True, 'own_boards': ['ARM64_BOARD_CONFIG_T6000'],
          'large_memory': True, 'master': True, 'private_selectors': [], 'private_header': False,
          'errors': {cfg.START: [], cfg.CACHES: []}, 'el2_entry': True}


def open_checks(evidence, fixture, config):
    return cfg.evaluate(evidence, inv.load(fixture), config)['open']


class EvaluateTests(unittest.TestCase):
    def test_t8103_configuration_matches_its_own_soc(self):
        report = cfg.evaluate(EVIDENCE['T8103'], inv.load(T8103), 'T8103')
        self.assertEqual((report['status'], report['open']), ('CONFIGURATION_MATCHES', []))

    def test_t8103_defaults_are_refused_for_t6000(self):
        self.assertEqual(open_checks(EVIDENCE['T8103'], T6000, 'T8103'), [
            'target.soc', 'board.physical-address', 'board.cpu-count', 'board.cpu-clusters',
            'board.cluster-ids'])

    def test_t8103_limits_behind_a_t6000_name_are_refused(self):
        limits = ('ips', 'max_cpus', 'max_cpu_clusters', 'max_cpu_cluster_phy_id')
        evidence = {**WANTED, **{key: EVIDENCE['T8103'][key] for key in limits}}
        self.assertEqual(open_checks(evidence, T6000, 'T6000'), [
            'board.physical-address', 'board.cpu-count', 'board.cpu-clusters', 'board.cluster-ids'])

    def test_t6000_board_section_fits_but_configuration_is_blocked(self):
        report = cfg.evaluate(EVIDENCE['T6000'], inv.load(T6000), 'T6000')
        status = {item['id']: item['status'] for item in report['checks']}
        self.assertEqual(report['status'], 'BLOCKED')
        self.assertEqual([k for k, v in status.items() if v == 'MATCH'], [
            'target.soc', 'board.section', 'board.physical-address', 'board.cpu-count',
            'board.cpu-clusters', 'board.cluster-ids'])
        self.assertEqual([k for k, v in status.items() if v == 'UNPROVEN'], ['source.el2-entry'])

    def test_each_fact_can_block_alone(self):
        self.assertEqual(open_checks(WANTED, T6000, 'T6000'), [])
        both = ['ARM64_BOARD_CONFIG_T6000', 'ARM64_BOARD_CONFIG_T8103']
        for change, ident in (
                ({'supported': False}, 'target.supported'),
                ({'own_boards': []}, 'target.flags'),
                ({'own_boards': ['ARM64_BOARD_CONFIG_T8103']}, 'target.flags'),
                ({'own_boards': both}, 'target.flags'),
                ({'large_memory': False}, 'target.geometry'),
                ({'master': False}, 'target.master'),
                ({'boards': both}, 'board.section'),
                ({'ips': 2}, 'board.physical-address'),
                ({'ips': 7}, 'board.physical-address'),
                ({'max_cpus': 9}, 'board.cpu-count'),
                ({'max_cpu_clusters': 2}, 'board.cpu-clusters'),
                ({'max_cpu_cluster_phy_id': 1}, 'board.cluster-ids'),
                ({'private_selectors': ['XNU_MONITOR']}, 'board.private-selectors'),
                ({'private_header': True}, 'source.private-header'),
                ({'errors': {cfg.START: ['error: x'], cfg.CACHES: []}}, 'source.start'),
                ({'errors': {cfg.START: [], cfg.CACHES: ['error: x']}}, 'source.caches'),
                ({'el2_entry': False}, 'source.el2-entry')):
            with self.subTest(change=change):
                self.assertEqual(open_checks({**WANTED, **change}, T6000, 'T6000'), [ident])

    def test_diagnostic_selection_leaves_the_source_blockers(self):
        report = cfg.evaluate(DIAGNOSTIC['T6000'], inv.load(T6000), 'T6000')
        self.assertEqual((report['status'], report['diagnostic_patch']), ('BLOCKED', cfg.DIAGNOSTIC_PATCH))
        self.assertEqual(report['open'], ['board.private-selectors', 'source.private-header', 'source.start',
                                          'source.caches', 'source.el2-entry'])
        self.assertIsNone(cfg.evaluate(EVIDENCE['T6000'], inv.load(T6000), 'T6000')['diagnostic_patch'])
        self.assertEqual(open_checks(DIAGNOSTIC['T8103'], T8103, 'T8103'), [])

    def test_each_selection_fact_can_block_alone(self):
        for change, ident in (
                ({'layout': {**LAYOUT, 'ARM64_LINK_ADDR': ['0xfffffff007004000']}}, 'selection.layout'),
                ({'flags_differ': ['-DX']}, 'selection.flags'),
                ({'options_differ': {'DEVELOPMENT': [], 'DEBUG': ['options X']}}, 'selection.master-options'),
                ({'refused': ['KASAN']}, 'selection.kernel-configs'),
                ({'refused': []}, 'selection.kernel-configs'),
                ({'control_changed': ['options']}, 'selection.control')):
            with self.subTest(change=change):
                evidence = {**WANTED, 'selection': {**SELECTION, **change}}
                self.assertEqual(open_checks(evidence, T6000, 'T6000'), [ident])

    def test_compare_sees_every_difference(self):
        def machine(config, **change):
            return {**LAYOUT, 'MACHINE_FLAGS': EVIDENCE[config]['flags'], 'CFLAGS_ARM64': ['-DARM64'],
                    'LARGE_MEMORY_DEFINE': ['-DARM_LARGE_MEMORY=1'], 'refused': ['RELEASE', 'KASAN'],
                    'options': {'DEVELOPMENT': ['options A'], 'DEBUG': ['options A']}, **change}
        control = machine('T8103')
        result = cfg.compare(machine('T6000'), control, control, 'T6000')
        self.assertEqual(result, {**SELECTION, 'options': {'DEVELOPMENT': 1, 'DEBUG': 1}})
        own = machine('T6000', CFLAGS_ARM64=['-DARM64', '-DX'],
                      options={'DEVELOPMENT': ['options A', 'options B'], 'DEBUG': []})
        result = cfg.compare(own, control, machine('T8103', refused=['RELEASE']), 'T6000')
        self.assertEqual(result['flags_differ'], ['-DX'])
        self.assertEqual(result['options_differ'], {'DEVELOPMENT': ['options B'], 'DEBUG': ['options A']})
        self.assertEqual(result['control_changed'], ['refused'])

    def test_physical_address_boundary(self):
        facts = inv.load(T6000)
        for end, blocked in ((1 << 42, False), ((1 << 42) + inv.GIB, True)):
            facts['memory']['end_1gib'] = hex(end)
            self.assertEqual('board.physical-address' in cfg.evaluate(WANTED, facts, 'T6000')['open'], blocked)

    def test_clusters_that_share_aff1_are_refused(self):
        facts = inv.load(T6000)
        facts['cpus']['clusters'][2]['mpidr'] = '0x20100'
        self.assertEqual(cfg.evaluate(WANTED, facts, 'T6000')['open'], ['board.cluster-ids'])


class SourceFreeTests(unittest.TestCase):
    def test_patch_list_is_the_kernel_recipe(self):
        recipe = ROOT / 'integrations/siliconforest/rebase/kernel.nix'
        code = re.sub(r'#.*', '', recipe.read_text())
        series = [os.path.normpath(recipe.parent / name) for name in re.findall(r'\.\./\S+\.patch', code)]
        self.assertGreater(len(series), len(cfg.LAB_PATCHES))
        inspected = {cfg.PREFIX + name for name in (*cfg.PINS, *cfg.ADDED)}
        touching = tuple(os.path.relpath(path, ROOT) for path in series if inspected & set(
            re.findall(r'^\+\+\+ b/(\S+)', Path(path).read_text(), re.M)))
        self.assertEqual(touching, cfg.LAB_PATCHES)

    def test_diagnostic_patch_changes_only_the_selection(self):
        text = (ROOT / cfg.DIAGNOSTIC_PATCH).read_text()
        self.assertEqual(re.findall(r'^\+\+\+ b/(\S+)', text, re.M), [cfg.PREFIX + name for name in (
            'CMakeLists.txt', 'cmake/MakeInc.def.in', 'config/MASTER.arm64.t6000')])
        removed = [line[1:] for line in text.splitlines() if re.match(r'-(?!-- )', line)]
        added = [line[1:] for line in text.splitlines() if re.match(r'\+(?!\+\+ )', line)]
        # Two lists gain T6000; every other line is new.
        self.assertEqual(len(removed), 2)
        for line in removed:
            self.assertIn(line.replace('T8103', 'T8103 T6000'), added)

    def test_no_recipe_or_launcher_uses_the_diagnostic_patch(self):
        names = (b't6000-config', Path(cfg.DIAGNOSTIC_PATCH).name.encode())
        allowed = {cfg.DIAGNOSTIC_PATCH, 'docs/T6000_KERNEL_CONFIG.md', 'tools/t6000_kernel_config.py',
                   'tests/test_t6000_kernel_config.py'}
        users = set()
        for top in ('integrations', 'tools', 'tests', 'release', 'config', '.github', 'userspace'):
            for path in (ROOT / top).rglob('*'):
                if path.is_file() and not path.is_symlink() and path.suffix in (
                        '.nix', '.sh', '.py', '.json', '.yml', '.yaml', '.patch', '.txt', '.cmake', ''):
                    data = path.read_bytes()
                    if any(name in data for name in names):
                        users.add(path.relative_to(ROOT).as_posix())
        self.assertLessEqual(users, allowed)
        self.assertIn('tools/t6000_kernel_config.py', users)

    def test_numbers(self):
        for text, value in (('20', 20), ('(2 - 1)', 1), ('(3ULL << 32ULL)', 3 << 32), ('0x1fUL', 31)):
            self.assertEqual(cfg.number(text), value)
        for text in ('MAX_CPUS', '', '1 << 900', 'f(1)', '2 ** 9'):
            with self.subTest(text=text), self.assertRaises(ValidationError):
                cfg.number(text)

    def test_borrowed_flags_name_only_the_new_machine(self):
        donor = EVIDENCE['T8103']['flags']
        self.assertEqual(cfg.borrowed(donor, 'T8103', 'T6000'), EVIDENCE['T6000']['flags'])
        with self.assertRaises(ValidationError):
            cfg.borrowed(donor[1:], 'T8103', 'T6000')

    def test_unpinned_source_is_refused_before_any_tool_runs(self):
        with tempfile.TemporaryDirectory() as name:
            work = Path(name) / 'work'
            (Path(name) / 'CMakeLists.txt').write_text('not the kernel\n')
            with mock.patch.object(cfg, 'run') as run, self.assertRaisesRegex(ValidationError, 'not the pinned'):
                cfg.prepare(Path(name), work, {})
            run.assert_not_called()

    def main(self, *args):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            code = cfg.main(['check', '--xnu', '/nonexistent', *args])
        return code, json.loads(output.getvalue())

    def test_exit_codes(self):
        with mock.patch.object(cfg.shutil, 'which', return_value='/bin/tool'):
            for config, fixture, expected in (('T8103', T8103, 0), ('T8103', T6000, 77), ('T6000', T6000, 77)):
                with mock.patch.object(cfg, 'collect', return_value=copy.deepcopy(EVIDENCE[config])):
                    self.assertEqual(self.main('--config', config, '--facts', str(fixture))[0], expected)
            self.assertEqual(self.main()[0], 1)
        with mock.patch.object(cfg.shutil, 'which', return_value=None):
            self.assertEqual(self.main()[0], 1)

    def test_diagnostic_is_opt_in(self):
        for args, wanted in (((), False), (('--diagnostic',), True)):
            with mock.patch.object(cfg.shutil, 'which', return_value='/bin/tool'), \
                    mock.patch.object(cfg, 'collect', return_value=DIAGNOSTIC['T6000']) as collect:
                self.assertEqual(self.main(*args)[0], 77)
                self.assertIs(collect.call_args.args[-1], wanted)
        with mock.patch.object(cfg.shutil, 'which', side_effect=lambda name: name != 'tcsh'), \
                mock.patch.object(cfg, 'collect', return_value=DIAGNOSTIC['T6000']):
            self.assertEqual(self.main()[0], 77)
            self.assertEqual(self.main('--diagnostic')[0], 1)

    def test_a_device_tree_directory_is_refused(self):
        with tempfile.TemporaryDirectory() as name, mock.patch.object(cfg.inventory, 'load') as load:
            self.assertEqual(self.main('--facts', name)[0], 1)
            load.assert_not_called()


if os.environ.get('SF_T6000_XNU'):
    class PinnedSourceTests(unittest.TestCase):
        xnu = Path(os.environ['SF_T6000_XNU']).resolve()

        def test_recorded_evidence_is_what_the_source_says(self):
            for diagnostic, recorded in ((False, EVIDENCE), (True, DIAGNOSTIC)):
                for config in cfg.CONFIGS:
                    with self.subTest(config=config, diagnostic=diagnostic):
                        self.assertEqual(cfg.collect(self.xnu, config, os.environ.get('CLANG', 'clang'),
                                                     os.environ.get('MAKE', 'make'), diagnostic), recorded[config])

        def test_the_lab_source_alone_does_not_select_t6000(self):
            env = {'PATH': os.environ['PATH'], 'LC_ALL': 'C'}
            with tempfile.TemporaryDirectory() as name:
                work = Path(name).resolve()
                tree = cfg.prepare(self.xnu, work, env)
                self.assertEqual(cfg.refused_kernels(tree, 'T6000', work, env), [])
                with self.assertRaisesRegex(ValidationError, 'doconf did not use MASTER.arm64.t6000'):
                    cfg.master_options(tree, 'T6000', 'DEVELOPMENT', work, env)
                cfg.apply(cfg.DIAGNOSTIC_PATCH, work, env)
                master = tree / 'config/MASTER.arm64.t6000'
                whole = cfg.master_options(tree, 'T6000', 'DEVELOPMENT', work, env)
                master.write_text(master.read_text().replace('config_pmap_ppl', ''))
                self.assertEqual(set(whole) - set(cfg.master_options(tree, 'T6000', 'DEVELOPMENT', work, env)),
                                 {'options CONFIG_PMAP_PPL'})


if __name__ == '__main__':
    unittest.main()
