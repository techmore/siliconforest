#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Chris Kearney and the SiliconForest contributors
"""Compare static import surveys of several Mac apps, and catch regressions between two roots.

  report --lab DIR [--sysroot ROOT] [--survey ID=FILE]... [--json OUT] [--markdown OUT]
  render REPORT.json
  check  --lab DIR [--survey ID=FILE]... [--baseline REPORT.json]

The input is the JSON written by integrations/siliconforest/cocoa/cocoa_survey.py. This program
reads those files, and the libraries under --sysroot when given. It never opens an app bundle
or a profile, runs an app or uses the network.

For each app it follows the strong links of the main program (and of the engine it opens with
dlopen) and keeps what stops dyld there: absent libraries and strong imports bound at load.
Strong imports bound at first call, weak imports, and blockers elsewhere in the bundle are
counted separately. --sysroot also tells an API that no library in the root exports from one
that the root exports under another library than the app binds to.

check exits 0 without regressions, 1 with them, 2 if the surveys cannot be compared.
No static blocker is not evidence that an app starts. See docs/MAC_APP_COVERAGE.md.
"""
from __future__ import annotations

import argparse
import collections
import hashlib
import json
from pathlib import Path, PurePosixPath
import posixpath
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
APPS = Path(__file__).with_name('mac_app_coverage_apps.json')
BASELINE = Path(__file__).with_name('mac_app_coverage_baseline.json')
SCHEMA = 1
ABSENT, ELSEWHERE, NOWHERE, UNKNOWN = 'library-absent', 'exported-elsewhere', 'no-export', 'not-classified'


class CoverageError(Exception):
    """The input cannot support a comparison."""


def read_json(path):
    try:
        data = Path(path).read_bytes()
        value = json.loads(data)
    except (OSError, ValueError) as e:
        raise CoverageError('%s: %s' % (path, e)) from e
    if not isinstance(value, dict):
        raise CoverageError('%s: not a JSON object' % path)
    return value, hashlib.sha256(data).hexdigest()


def short(library):
    if '.framework/' in library:
        return library.split('.framework/')[0].rsplit('/', 1)[-1]
    return library.rsplit('/', 1)[-1].removesuffix('.dylib')


ROWS = ('blocking', 'lazy', 'weak')


def save_report(report, path):
    """Write a report with neighbouring rows that differ only in the symbol folded into one."""
    def fold(rows):
        out = []
        for r in rows:
            r = dict(r)
            symbol = r.pop('symbol')
            if out and {k: v for k, v in out[-1].items() if k != 'symbols'} == r:
                out[-1]['symbols'].append(symbol)
            else:
                out.append(dict(r, symbols=[symbol]))
        return out
    apps = [{k: fold(v) if k in ROWS else v for k, v in a.items()} for a in report['apps']]
    Path(path).write_text(json.dumps(dict(report, apps=apps), indent=1) + '\n')


def load_report(path):
    report = read_json(path)[0]
    if report.get('schema') != SCHEMA:
        raise CoverageError('%s: not a report of schema %d' % (path, SCHEMA))
    try:
        for a in report['apps']:
            for k in ROWS:
                if k in a:
                    a[k] = [dict({n: v for n, v in r.items() if n != 'symbols'}, symbol=s) for r in a[k] for s in r['symbols']]
    except (KeyError, TypeError) as e:
        raise CoverageError('%s: damaged report (%s: %s)' % (path, type(e).__name__, e)) from e
    return report


# ---- one survey -----------------------------------------------------------------------------

def fingerprint(survey):
    """Identifies the app's side of a survey: nothing in it depends on the system root."""
    rows = sorted([i['path'], i.get('minos'), i.get('sdk'), i.get('imports'),
                   [[d['name'], d['kind']] for d in i.get('libraries', [])]] for i in survey['images'])
    return hashlib.sha256(json.dumps(rows, separators=(',', ':')).encode()).hexdigest()


def find_image(link, user, main, paths):
    """The bundle image a @rpath, @loader_path or @executable_path link names, or None."""
    prefix, _, rest = link.partition('/')
    base = {'@executable_path': main, '@loader_path': user}.get(prefix)
    if base is not None:
        exact = posixpath.normpath(posixpath.join(posixpath.dirname(base), rest))
        if exact in paths:
            return exact
    # The survey has no LC_RPATH. Match the end of the path, else the framework and file name.
    rest = re.sub(r'^(\.\./)+', '', rest)
    found = [p for p in paths if p == rest or p.endswith('/' + rest)]
    framework = re.search(r'([^/]+\.framework)/(?:.*/)?([^/]+)$', rest)
    if not found and framework:
        found = [p for p in paths if p.rsplit('/', 1)[-1] == framework[2]
                 and ('/' + p).rfind('/' + framework[1] + '/') >= 0]

    def distance(p):
        common = len(posixpath.commonpath([p, user]).split('/')) if p.split('/')[0] == user.split('/')[0] else 0
        return -common, len(p), p
    return min(found, key=distance) if found else None


def launch_closure(images, main, engine):
    """(images reached over strong links in load order, links not found in the bundle)."""
    todo, seen, lost = collections.deque([main, *engine]), [], []
    while todo:
        path = todo.popleft()
        if path in seen:
            continue
        seen.append(path)
        for d in images[path].get('libraries', []):
            if d['kind'] == 'weak' or not d['name'].startswith('@'):
                continue
            target = find_image(d['name'], path, main, images)
            if target is None:
                if d['name'] not in lost:
                    lost.append(d['name'])
            elif target not in seen:
                todo.append(target)
    return seen, lost


def analyse(survey, app):
    """What the survey says about starting this app, in the order the survey met it."""
    try:
        images = {i['path']: i for i in survey['images']}
        libraries = survey['libraries']
        bundle = PurePosixPath(survey['summary']['app']).name
        if bundle != app['bundle']:
            raise CoverageError('%s: the survey is of %s, not %s' % (app['id'], bundle, app['bundle']))
        for path in [app['main'], *app.get('engine', [])]:
            if path not in images:
                raise CoverageError('%s: the survey has no image %s' % (app['id'], path))
        if libraries and not any(v['present'] for v in libraries.values()):
            raise CoverageError('%s: every system library is absent. This is an inventory against an '
                                'empty root, where "missing" only means "imported"' % app['id'])
        closure, lost = launch_closure(images, app['main'], app.get('engine', []))
        absent, blocking, lazy, weak, weak_absent = [], {}, {}, {}, []
        for path in closure:
            i = images[path]
            kinds = {d['name']: d['kind'] for d in i.get('libraries', [])}
            absent += [n for n in i.get('missing_libraries', []) if n not in absent]
            weak_absent += [n for n, k in kinds.items() if k == 'weak' and n in libraries
                            and not libraries[n]['present'] and n not in weak_absent]
            load = i.get('load_blocking', {})
            for lib, symbols in load.items():
                # ld marks imports from a weakly linked library weak; do not call a stray one strong.
                into = weak if kinds.get(lib) == 'weak' and not libraries[lib]['present'] else blocking
                for s in symbols:
                    into.setdefault((lib, s), path)
            for lib, symbols in i.get('missing_symbols', {}).items():
                for s in symbols:
                    if s not in load.get(lib, []):
                        lazy.setdefault((lib, s), path)
            for lib, symbols in i.get('weak_missing_symbols', {}).items():
                for s in symbols:
                    weak.setdefault((lib, s), path)
        rest = {(lib, s) for p, i in images.items() if p not in closure
                for lib, symbols in i.get('load_blocking', {}).items() for s in symbols} - set(blocking)
        unreadable = [p for p in closure if 'error' in images[p]]
        rest_absent = {n for p, i in images.items() if p not in closure for n in i.get('missing_libraries', [])}
    except (KeyError, TypeError, AttributeError) as e:
        raise CoverageError('%s: not a cocoa_survey.py report (%s: %s)' % (app['id'], type(e).__name__, e)) from e

    def row(items):
        return [dict(library=lib, symbol=s, image=p) for (lib, s), p in items.items()]
    return dict(
        images=len(images), unreadable_images=sum('error' in i for i in images.values()),
        fingerprint=fingerprint(survey),
        launch_images=closure, unresolved_links=lost + unreadable,
        absent_libraries=absent, blocking=row(blocking),
        lazy=row({k: v for k, v in lazy.items() if k not in blocking}),
        weak=row({k: v for k, v in weak.items() if k not in blocking and k not in lazy}),
        weak_absent_libraries=[n for n in weak_absent if n not in absent],
        elsewhere=dict(blocking=len(rest), absent_libraries=len(rest_absent - set(absent))))


def verdict(app):
    if app['status'] != 'surveyed':
        return 'unavailable'
    if app['absent_libraries'] or app['blocking']:
        return 'blocked'
    return 'incomplete' if app['unresolved_links'] else 'no static blocker'


# ---- the system root -------------------------------------------------------------------------

def export_index(sysroot):
    """{symbol: [library path]} over every library file of the root, by its own exports."""
    sys.path.insert(0, str(ROOT / 'integrations/siliconforest/homebrew'))
    import hb_macho
    index = collections.defaultdict(list)
    for top in ('usr/lib', 'System/Library'):
        for p in sorted((Path(sysroot) / top).rglob('*')):
            if p.is_symlink() or not p.is_file():
                continue
            with open(p, 'rb') as f:
                if not hb_macho.is_macho(f.read(8)):
                    continue
            try:
                m = hb_macho.load(p)
                if m.filetype != 6:
                    continue
                own, again = m.exported()
            except (ValueError, IndexError, OSError):
                continue
            for s in own | set(again):
                index[s].append('/' + str(p.relative_to(sysroot)))
    if not index:
        raise CoverageError('%s: no library exports found under usr/lib and System/Library' % sysroot)
    return index


def classify(app, index):
    for r in app['blocking'] + app['lazy']:
        where = index.get(r['symbol'], []) if index is not None else []
        if r['library'] in app['absent_libraries']:
            r['class'] = ABSENT
        elif index is None:
            r['class'] = UNKNOWN
        else:
            r['class'] = ELSEWHERE if where else NOWHERE
        if where:
            r['exported_by'] = where[:3]


# ---- the report --------------------------------------------------------------------------------

def load_apps(path=APPS):
    apps = read_json(path)[0].get('apps')
    if not apps or len({a['id'] for a in apps}) != len(apps):
        raise CoverageError('%s: no apps, or a repeated id' % path)
    return apps


def build(apps, lab, surveys=None, sysroot=None):
    surveys = surveys or {}
    unknown = set(surveys) - {a['id'] for a in apps}
    if unknown:
        raise CoverageError('--survey: unknown app %s' % ', '.join(sorted(unknown)))
    rows, roots, present = [], {}, {}
    index = export_index(sysroot) if sysroot else None
    for app in apps:
        row = dict(id=app['id'], name=app['name'], version=app.get('version'), overlay=app.get('overlay', False))
        rows.append(row)
        given = surveys.get(app['id'])
        path = Path(given) if given else Path(lab) / app['survey'] if app.get('survey') else None
        if path is None or (given is None and not path.exists()):
            row.update(status='unavailable', reason=app.get('unavailable') or 'no survey at %s' % app.get('survey'))
            continue
        survey, digest = read_json(path)
        row.update(status='surveyed', survey=path.name, survey_sha256=digest, **analyse(survey, app))
        classify(row, index)
        names = [PurePosixPath(s).name for s in survey['summary'].get('sysroots', [])]
        if not names or (len(names) > 1 and not row['overlay']):
            raise CoverageError('%s: expected a survey against one system root, got %s' % (app['id'], names))
        roots[app['id']] = names[-1]
        if not row['overlay']:
            for lib, v in survey['libraries'].items():
                if present.setdefault(lib, (v['present'], app['id']))[0] != v['present']:
                    raise CoverageError('%s and %s disagree on whether %s exists: different roots'
                                        % (present[lib][1], app['id'], lib))
    if not roots:
        raise CoverageError('no survey found under %s' % lab)
    if len(set(roots.values())) != 1:
        raise CoverageError('surveys against different roots: %s' % roots)
    root = next(iter(roots.values()))
    if sysroot and Path(sysroot).resolve().name != root:
        raise CoverageError('--sysroot is %s but the surveys used %s' % (Path(sysroot).resolve().name, root))
    return dict(schema=SCHEMA, root=root, classified=index is not None, apps=rows)


def ranked_apps(report):
    return [a for a in report['apps'] if a['status'] == 'surveyed' and not a['overlay']]


def frameworks(report):
    """Libraries that stop at least one app, those shared by most apps first, then by demand:
    the sum over their blocking symbols of the number of apps that need each."""
    libs = {}
    for a in ranked_apps(report):
        for lib in a['absent_libraries']:
            libs.setdefault(lib, dict(library=lib, apps={}, symbols={}, absent=True))['apps'][a['id']] = 0
        for r in a['blocking']:
            f = libs.setdefault(r['library'], dict(library=r['library'], apps={}, symbols={}, absent=False))
            f['apps'][a['id']] = f['apps'].get(a['id'], 0) + 1
            f['symbols'].setdefault(r['symbol'], dict(apps=[], row=r))['apps'].append(a['id'])
    for f in libs.values():
        f['demand'] = sum(len(s['apps']) for s in f['symbols'].values())
        f['shared'] = sorted(n for n, s in f['symbols'].items() if len(s['apps']) == len(f['apps']))
    return sorted(libs.values(), key=lambda f: (-len(f['apps']), -f['demand'], f['library']))


def first_missing(app):
    """First absent library; first blocking symbol; first one that no library in the root exports."""
    def first(rows):
        return next(iter(rows), None)
    return (first(app['absent_libraries']), first(app['blocking']),
            first(r for r in app['blocking'] if r.get('class') == NOWHERE))


def table(head, rows):
    return ['| ' + ' | '.join(head) + ' |', '|' + '---|' * len(head),
            *('| ' + ' | '.join(str(c) for c in r) + ' |' for r in rows), '']


def name_of(row):
    return '`%s` (%s)' % (row['symbol'], short(row['library'])) if row else '–'


def render(report):
    apps, out = ranked_apps(report), []
    out += ['### Data', '']
    rows = []
    for a in report['apps']:
        if a['status'] == 'surveyed':
            rows.append([a['name'], a['version'], 'surveyed' + (' (overlay, not ranked)' if a['overlay'] else ''),
                         a['images'], '`%s`' % a['survey_sha256'][:12]])
        else:
            rows.append([a['name'], a['version'] or '–', '**unavailable**: ' + a['reason'], '–', '–'])
    out += table(['App', 'Version', 'Data', 'Images', 'Survey SHA-256'], rows)
    out += ['System root: `%s`.' % report['root'], '', '### Startup', '']
    rows = []
    for a in report['apps']:
        if a['status'] != 'surveyed':
            rows.append([a['name'], '**unavailable**'] + ['–'] * 6)
            continue
        rows.append([a['name'], verdict(a), len(a['absent_libraries']), len(a['blocking']), len(a['lazy']),
                     len(a['weak']), len(a['weak_absent_libraries']), a['elsewhere']['blocking']])
    out += table(['App', 'Static result', 'Absent libraries', 'Blocking symbols', 'Missing at first call',
                  'Weak symbols missing', 'Weak libraries absent', 'Blocking symbols outside startup'], rows)
    out += ['### First missing', '']
    rows = []
    for a in apps:
        lib, symbol, nowhere = first_missing(a)
        rows.append([a['name'], '`%s`' % short(lib) if lib else '–', name_of(symbol),
                     name_of(nowhere) if report['classified'] else 'not classified'])
    out += table(['App', 'First absent library', 'First blocking symbol', 'First API no library in the root exports'], rows)
    ranking = frameworks(report)
    out += ['### Shared frameworks', '']
    rows = []
    for f in ranking:
        if len(f['apps']) < 2:
            continue
        classes = collections.Counter(s['row'].get('class') for s in f['symbols'].values())
        rows.append(['`%s`' % short(f['library']), 'absent' if f['absent'] else 'present',
                     *(f['apps'].get(a['id'], '–') for a in apps), len(f['symbols']), len(f['shared']),
                     classes[ELSEWHERE] if report['classified'] and not f['absent'] else '–'])
    out += table(['Library', 'In root', *(a['name'] for a in apps), 'Distinct symbols', 'Needed by every app in the row',
                  'Exported by another library'], rows)
    alone = [f for f in ranking if len(f['apps']) == 1]
    if alone:
        out += ['Blocking one app only: ' + ', '.join(
            '`%s` (%s, %d)' % (short(f['library']), next(a['name'] for a in apps if a['id'] in f['apps']), len(f['symbols']))
            for f in alone) + '.', '']
    out += ['### Symbols shared by every app in the row', '',
            'Libraries in the root only. *Italic*: another library in the root exports the name.', '']
    for f in ranking:
        if len(f['apps']) < 2 or f['absent'] or not f['shared']:
            continue
        names = ['*`%s`*' % n if f['symbols'][n]['row'].get('class') == ELSEWHERE else '`%s`' % n for n in f['shared']]
        out += ['- **%s** (%d apps): %s' % (short(f['library']), len(f['apps']), ', '.join(names))]
    out += ['', '### Weak imports', '', 'These do not stop dyld. An app is expected to test for them before use.', '']
    weak = collections.defaultdict(list)
    for a in apps:
        for r in a['weak']:
            weak[(r['library'], r['symbol'])].append(a['name'])
        for lib in a['weak_absent_libraries']:
            weak[(lib, '(whole library)')].append(a['name'])
    out += table(['Library', 'Symbol', 'Apps'], [['`%s`' % short(lib), '`%s`' % s, ', '.join(names)] for (lib, s), names
                                                 in sorted(weak.items(), key=lambda kv: (-len(kv[1]), kv[0]))])
    return '\n'.join(out).rstrip() + '\n'


# ---- regressions -----------------------------------------------------------------------------------

def key(rows):
    return {(r['library'], r['symbol']) for r in rows}


def text(item):
    return item if isinstance(item, str) else '%s %s' % (short(item[0]), item[1])


def compare(old, new):
    """(regressions, improvements, notes). Raises CoverageError when the two cannot be compared."""
    after = {a['id']: a for a in new['apps']}
    worse, better, notes = [], [], []
    compared = 0
    for a in old['apps']:
        b = after.get(a['id'])
        if a['status'] != 'surveyed':
            if b and b['status'] == 'surveyed':
                notes.append('%s: now surveyed; not in the baseline' % a['name'])
            continue
        if b is None or b['status'] != 'surveyed':
            raise CoverageError('%s: in the baseline, but there is no survey now' % a['name'])
        if a['fingerprint'] != b['fingerprint']:
            raise CoverageError('%s: the app bundle differs from the baseline; a difference would not '
                                'show a change in the system root' % a['name'])
        compared += 1
        for what, before, now, fatal in (
                ('absent library', set(a['absent_libraries']), set(b['absent_libraries']), True),
                ('strong import missing', key(a['blocking'] + a['lazy']), key(b['blocking'] + b['lazy']), True),
                ('link not found in the bundle', set(a['unresolved_links']), set(b['unresolved_links']), True),
                ('weak import missing', key(a['weak']), key(b['weak']), False),
                ('weak library absent', set(a['weak_absent_libraries']), set(b['weak_absent_libraries']), False)):
            (worse if fatal else notes).extend('%s: %s: %s' % (a['name'], what, text(x)) for x in sorted(now - before))
            better.extend('%s: no longer %s: %s' % (a['name'], what, text(x)) for x in sorted(before - now))
        before, now = a['elsewhere'], b['elsewhere']
        if before != now:
            notes.append('%s: outside startup: %s -> %s' % (a['name'], before, now))
    if not compared:
        raise CoverageError('the baseline has no surveyed app')
    return worse, better, notes


def survey_option(text):
    name, sep, path = text.partition('=')
    if not (sep and name and path):
        raise argparse.ArgumentTypeError('expected ID=FILE')
    return name, path


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest='command', required=True)
    for name in ('report', 'check'):
        p = sub.add_parser(name)
        p.add_argument('--lab', type=Path, required=True)
        p.add_argument('--apps', type=Path, default=APPS)
        p.add_argument('--survey', type=survey_option, action='append', default=[], metavar='ID=FILE')
        if name == 'report':
            p.add_argument('--sysroot', type=Path)
            p.add_argument('--json', type=Path)
            p.add_argument('--markdown', type=Path)
        else:
            p.add_argument('--baseline', type=Path, default=BASELINE)
    sub.add_parser('render').add_argument('report', type=Path)
    a = ap.parse_args(argv)
    try:
        if a.command == 'render':
            print(render(load_report(a.report)), end='')
            return 0
        report = build(load_apps(a.apps), a.lab, dict(a.survey), getattr(a, 'sysroot', None))
        if a.command == 'report':
            page = render(report)
            if a.json:
                save_report(report, a.json)
            if a.markdown:
                a.markdown.write_text(page)
            if not (a.json or a.markdown):
                print(page, end='')
            return 0
        worse, better, notes = compare(load_report(a.baseline), report)
    except CoverageError as e:
        print('mac_app_coverage: %s' % e, file=sys.stderr)
        return 2
    for title, lines in (('REGRESSIONS', worse), ('Improvements', better), ('Notes', notes)):
        if lines:
            print('%s (%d)' % (title, len(lines)), *lines, sep='\n  ')
    print('FAILED: %d regression(s)' % len(worse) if worse else 'No static regression. Nothing was run.')
    return 1 if worse else 0


if __name__ == '__main__':
    sys.exit(main())
