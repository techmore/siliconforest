# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Chris Kearney and the SiliconForest contributors
"""Mac app coverage report.

Synthetic surveys only. SF_MAC_APP_LAB=<lab directory> adds a check of the lab's real surveys
against the baseline; without it that test is not defined. SF_MAC_APP_SURVEYS="id=file id=file"
names surveys that are not at their listed place.
"""
import contextlib
import copy
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from tools import mac_app_coverage as cov

ROOT = Path(__file__).resolve().parents[1]
DOC = ROOT / 'docs/MAC_APP_COVERAGE.md'
KIT = '/System/Library/Frameworks/Kit.framework/Versions/A/Kit'
GONE = '/System/Library/Frameworks/Gone.framework/Versions/A/Gone'
SOFT = '/System/Library/Frameworks/Soft.framework/Versions/A/Soft'
SYS = '/usr/lib/libSystem.B.dylib'
ENGINE = 'Contents/Frameworks/Engine.framework/Versions/A/Engine'


def image(path, links=(), absent=(), blocking=None, lazy=None, weak=None):
    missing = {k: list(v) for k, v in (blocking or {}).items()}
    for lib, symbols in (lazy or {}).items():
        missing.setdefault(lib, []).extend(symbols)
    return dict(path=path, minos='13.0', sdk='27.0', imports=9,
                libraries=[dict(name=n, kind=k) for n, k in links], missing_libraries=list(absent),
                missing_symbols=missing, weak_missing_symbols=weak or {}, load_blocking=blocking or {})


def survey(name='One', root='/x/root.a', main_links=(('@rpath/Engine.framework/Engine', 'load'),), **engine):
    engine.setdefault('links', [(SYS, 'load'), (GONE, 'load'), (KIT, 'load'), (SOFT, 'weak')])
    engine.setdefault('absent', [GONE])
    engine.setdefault('blocking', {KIT: ['_b', '_a'], GONE: ['_g']})
    engine.setdefault('lazy', {KIT: ['_later']})
    engine.setdefault('weak', {SOFT: ['_w']})
    return dict(
        summary=dict(app='/lab/%s.app' % name, sysroots=[root]),
        libraries={SYS: dict(present=True), KIT: dict(present=True), GONE: dict(present=False), SOFT: dict(present=False)},
        images=[image('Contents/MacOS/' + name, main_links), image(ENGINE, **engine),
                image('Contents/Helpers/updater', [(KIT, 'load')], blocking={KIT: ['_u', '_a']})])


def app(name='One', **more):
    return dict(dict(id=name.lower(), name=name, version='1', bundle=name + '.app', survey=name + '.json',
                     main='Contents/MacOS/' + name), **more)


class Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.lab = Path(tmp.name)

    def build(self, *pairs, **options):
        for a, s in pairs:
            if s is not None:
                (self.lab / a['survey']).write_text(json.dumps(s))
        return cov.build([a for a, _ in pairs], self.lab, **options)


class AnalysisTests(Case):
    def test_startup_follows_strong_links_only(self):
        r = self.build((app(), survey()))['apps'][0]
        self.assertEqual(r['launch_images'], ['Contents/MacOS/One', ENGINE])
        self.assertEqual(r['absent_libraries'], [GONE])
        self.assertEqual([x['symbol'] for x in r['blocking']], ['_b', '_a', '_g'])     # survey order, not sorted
        self.assertEqual([x['symbol'] for x in r['lazy']], ['_later'])
        self.assertEqual(r['elsewhere'], dict(blocking=1, absent_libraries=0))         # _u; _a blocks startup already
        self.assertEqual(cov.verdict(r), 'blocked')

    def test_weak_imports_are_never_blockers(self):
        s = survey(links=[(SYS, 'load'), (SOFT, 'weak')], absent=[], blocking={SOFT: ['_stray']}, lazy={})
        r = self.build((app(), s))['apps'][0]
        self.assertEqual((r['blocking'], r['absent_libraries']), ([], []))
        self.assertEqual({x['symbol'] for x in r['weak']}, {'_w', '_stray'})
        self.assertEqual(r['weak_absent_libraries'], [SOFT])
        self.assertEqual(cov.verdict(r), 'no static blocker')

    def test_engine_opened_with_dlopen_counts_only_when_listed(self):
        s = survey(main_links=())
        self.assertEqual(self.build((app(), s))['apps'][0]['blocking'], [])
        self.assertEqual(len(self.build((app(engine=[ENGINE]), s))['apps'][0]['blocking']), 3)
        with self.assertRaisesRegex(cov.CoverageError, 'no image'):
            self.build((app(engine=['Contents/MacOS/Nope']), s))

    def test_lost_link_or_unreadable_image_is_not_a_clear_result(self):
        s = survey(main_links=[('@rpath/libgone.dylib', 'load'), ('@rpath/libmaybe.dylib', 'weak')])
        r = self.build((app(), s))['apps'][0]
        self.assertEqual((cov.verdict(r), r['unresolved_links']), ('incomplete', ['@rpath/libgone.dylib']))
        s = survey()
        s['images'][1] = dict(path=ENGINE, error='no arm64 slice')
        r = self.build((app(), s))['apps'][0]
        self.assertEqual((cov.verdict(r), r['unresolved_links']), ('incomplete', [ENGINE]))

    def test_bundle_links(self):
        main = 'Contents/MacOS/One'
        paths = [main, ENGINE, 'Contents/MacOS/liba.dylib', 'Contents/Other.app/Contents/MacOS/liba.dylib',
                 'Contents/Frameworks/My Engine.framework/Versions/A/Engine']
        find = lambda link, user=main: cov.find_image(link, user, main, paths)
        self.assertEqual(find('@rpath/Engine.framework/Engine'), ENGINE)
        self.assertEqual(find('@rpath/Engine.framework/Versions/A/Engine'), ENGINE)
        self.assertEqual(find('@executable_path/../Frameworks/Engine.framework/Versions/A/Engine'), ENGINE)
        self.assertEqual(find('@rpath/liba.dylib'), 'Contents/MacOS/liba.dylib')
        self.assertEqual(find('@loader_path/liba.dylib', paths[3].replace('liba', 'libb')), paths[3])
        self.assertIsNone(find('@rpath/a.dylib'))

    def test_wrong_input_is_refused(self):
        empty = survey()
        for v in empty['libraries'].values():
            v['present'] = False
        for bad, why in ((empty, 'empty root'), (survey('Two'), 'not One.app'), (dict(a=1), 'not a cocoa_survey'),
                         ([], 'not a JSON object')):
            with self.subTest(why), self.assertRaisesRegex(cov.CoverageError, why):
                self.build((app(), bad))


class ReportTests(Case):
    def test_missing_survey_is_unavailable_not_compatible(self):
        apps = [(app(), survey()), (app('Two'), None), (app('Three', survey=None, unavailable='no bundle'), None)]
        report = self.build(*apps)
        self.assertEqual([a['status'] for a in report['apps']], ['surveyed', 'unavailable', 'unavailable'])
        page = cov.render(report)
        self.assertIn('**unavailable**: no survey at Two.json', page)
        self.assertIn('| Three | **unavailable** | – |', page)
        self.assertEqual([a['name'] for a in cov.ranked_apps(report)], ['One'])
        with self.assertRaisesRegex(cov.CoverageError, 'no survey found'):
            self.build((app('Four'), None))

    def test_surveys_of_different_roots_are_not_mixed(self):
        with self.assertRaisesRegex(cov.CoverageError, 'different roots'):
            self.build((app(), survey()), (app('Two'), survey('Two', root='/y/root.b')))
        other = survey('Two', root='/y/root.a')
        other['libraries'][GONE]['present'] = True
        with self.assertRaisesRegex(cov.CoverageError, 'disagree'):
            self.build((app(), survey()), (app('Two'), other))

    def test_shared_frameworks_come_first_and_overlays_do_not_count(self):
        two = survey('Two', blocking={KIT: ['_a']}, absent=[], links=[(KIT, 'load')], weak={})
        over = survey('Over')
        over['summary']['sysroots'] = ['/tmp/overlay', '/x/root.a']
        report = self.build((app(), survey()), (app('Two'), two), (app('Over', overlay=True), over))
        first, second = cov.frameworks(report)
        self.assertEqual((first['library'], first['apps'], first['demand'], first['shared']),
                         (KIT, {'one': 2, 'two': 1}, 3, ['_a']))
        self.assertEqual((second['library'], second['absent'], second['apps']), (GONE, True, {'one': 1}))
        with self.assertRaisesRegex(cov.CoverageError, 'one system root'):
            self.build((app('Over'), over))

    def test_missing_api_is_told_from_one_exported_elsewhere(self):
        with mock.patch.object(cov, 'export_index', return_value={'_b': ['/usr/lib/libother.dylib']}):
            (self.lab / 'root.a').mkdir()
            report = self.build((app(), survey()), sysroot=self.lab / 'root.a')
            with self.assertRaisesRegex(cov.CoverageError, 'surveys used root.a'):
                self.build((app(), survey()), sysroot=self.lab)
        a = report['apps'][0]
        self.assertEqual([r['class'] for r in a['blocking']], [cov.ELSEWHERE, cov.NOWHERE, cov.ABSENT])
        lib, symbol, nowhere = cov.first_missing(a)
        self.assertEqual((lib, symbol['symbol'], nowhere['symbol']), (GONE, '_b', '_a'))

    def test_saved_report_reads_back_unchanged(self):
        report = self.build((app(), survey()))
        cov.save_report(report, self.lab / 'r.json')
        self.assertEqual(cov.load_report(self.lab / 'r.json'), report)


class RegressionTests(Case):
    def setUp(self):
        super().setUp()
        self.old = self.build((app(), survey()))

    def compare(self, **engine):
        return cov.compare(self.old, self.build((app(), survey(**engine))))

    def test_same_surveys_pass(self):
        self.assertEqual(self.compare(), ([], [], []))

    def test_new_gaps_fail_and_closed_gaps_do_not(self):
        worse, better, _ = self.compare(blocking={KIT: ['_a', '_new']}, absent=[])
        self.assertEqual(worse, ['One: strong import missing: Kit _new'])
        self.assertEqual(len(better), 3)        # _b, _g and the Gone library
        worse, _, _ = self.compare(lazy={KIT: ['_later', '_later2']})
        self.assertEqual(worse, ['One: strong import missing: Kit _later2'])
        worse, _, _ = self.compare(absent=[GONE, KIT])
        self.assertEqual(worse, ['One: absent library: ' + KIT])

    def test_new_weak_gap_is_a_note(self):
        worse, _, notes = self.compare(weak={SOFT: ['_w', '_w2']})
        self.assertEqual((worse, notes), ([], ['One: weak import missing: Soft _w2']))

    def test_lost_survey_or_changed_app_cannot_pass(self):
        (self.lab / 'One.json').unlink()
        new = self.build((app('Two'), survey('Two')), (app(), None))
        with self.assertRaisesRegex(cov.CoverageError, 'no survey now'):
            cov.compare(self.old, new)
        changed = survey()
        changed['images'][1]['imports'] += 1
        with self.assertRaisesRegex(cov.CoverageError, 'bundle differs'):
            cov.compare(self.old, self.build((app(), changed)))
        nothing = copy.deepcopy(self.old)
        nothing['apps'][0]['status'] = 'unavailable'
        with self.assertRaisesRegex(cov.CoverageError, 'no surveyed app'):
            cov.compare(nothing, self.old)

    def test_command_exit_codes(self):
        apps, base = self.lab / 'apps.json', self.lab / 'base.json'
        apps.write_text(json.dumps(dict(apps=[app()])))

        def run(*args):
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                return cov.main([*args, '--lab', str(self.lab), '--apps', str(apps)])
        self.assertEqual(run('report', '--json', str(base)), 0)
        check = ('check', '--baseline', str(base))
        self.assertEqual(run(*check), 0)
        (self.lab / 'worse.json').write_text(json.dumps(survey(blocking={KIT: ['_b', '_a', '_c'], GONE: ['_g']})))
        self.assertEqual(run(*check, '--survey', 'one=%s' % (self.lab / 'worse.json')), 1)
        self.assertEqual(run(*check, '--survey', 'who=%s' % base), 2)
        (self.lab / 'One.json').unlink()
        self.assertEqual(run(*check), 2)


class BaselineTests(unittest.TestCase):
    """The committed report. This reads no lab data."""
    def setUp(self):
        self.report = cov.load_report(cov.BASELINE)

    def test_document_tables_come_from_the_baseline(self):
        begin, end = '<!-- generated: begin -->\n', '<!-- generated: end -->'
        self.assertEqual(DOC.read_text().split(begin)[1].split(end)[0].strip(), cov.render(self.report).strip())

    def test_baseline_matches_the_app_list(self):
        self.assertEqual([(a['id'], a['version']) for a in self.report['apps']],
                         [(a['id'], a.get('version')) for a in cov.load_apps()])
        self.assertEqual([a['id'] for a in self.report['apps'] if a['status'] != 'surveyed'], ['claude'])
        self.assertTrue(self.report['classified'])

    def test_baseline_has_no_local_paths(self):
        for text in (cov.BASELINE.read_text(), DOC.read_text(), cov.APPS.read_text()):
            self.assertNotRegex(text, r'/home/|/Users/|/nix/store/')


if os.environ.get('SF_MAC_APP_LAB'):
    class LabTests(unittest.TestCase):
        def test_real_surveys_have_no_regression(self):
            surveys = dict(s.split('=', 1) for s in os.environ.get('SF_MAC_APP_SURVEYS', '').split())
            worse, _, _ = cov.compare(cov.load_report(cov.BASELINE),
                                      cov.build(cov.load_apps(), os.environ['SF_MAC_APP_LAB'], surveys))
            self.assertEqual(worse, [])


if __name__ == '__main__':
    unittest.main()
