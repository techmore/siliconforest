#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Put Mozilla's Firefox on a disposable copy of the built QEMU desktop, and check its window.

  stage  copy the image; add the bundle, this tree's launcher and an offline test page (no mount,
         no root, no download). The built image is only read.
  run    boot the staged disk, wait for the page's title, and look for the page's own pattern in
         captures of the guest screen. Exit 0 only when Firefox painted it.
  check  look for the pattern in one saved capture (PPM).

Host tools: debugfs and e2fsck (e2fsprogs), cp (coreutils).
"""
import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import plistlib
import re
import secrets
import shutil
import signal
import subprocess
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
GUEST = HERE / 'qemu-page'
COCOA = HERE.parent / 'cocoa/guest'
CONTENTS = '/Applications/Firefox.app/Contents'
MOZILLA = CONTENTS + '/Resources/Mozilla.app'
RUNTIME = '/usr/local/lib/siliconforest/firefox/160-system1'
PYTHON = '/opt/homebrew/bin/python3'        # the launcher's interpreter in the release root
PROOF = '/private/var/db/sffx/qemu-proof'
SPARE = 128 << 20                           # left for the guest's own writes
PALETTE = [(204, 51, 51), (51, 153, 51), (51, 115, 204), (230, 180, 30), (150, 60, 180), (20, 160, 170)]
BLOCKS = 12


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


smoke = load('sffx_qemu_smoke', REPO / 'release/qemu-smoke.py')
vnc = load('sffx_vnc_shot', REPO / 'release/image/qemu/vnc-shot.py')
daily = load('sffx_daily_launch', HERE / 'daily-launch.py')


def digest(path, algorithm='sha256'):
    with open(path, 'rb') as stream:
        return hashlib.file_digest(stream, algorithm).hexdigest()


# Input checks

def verify_bundle(app, dmg, selection):
    """Mozilla's archive by checksum, then the unpacked bundle by count, version and code seals.
    Returns (files with SHA256, files no seal covers)."""
    if digest(dmg, 'sha512') != selection['mozilla_sha512']:
        raise ValueError('The DMG is not the Firefox archive this release selects')
    if any(p.is_symlink() for p in app.rglob('*')):
        raise ValueError('Unexpected symbolic link in the Firefox bundle')
    files = {str(p.relative_to(app)): digest(p) for p in sorted(app.rglob('*')) if p.is_file()}
    if len(files) != selection['official_bundle_files']:
        raise ValueError('Expected %d bundle files, found %d' % (selection['official_bundle_files'], len(files)))
    info = plistlib.loads((app / 'Contents/Info.plist').read_bytes())
    if info['CFBundleShortVersionString'] != selection['version']:
        raise ValueError('The bundle is another Firefox version')
    sealed = set()
    for seal in app.rglob('_CodeSignature/CodeResources'):
        base = seal.parents[1].relative_to(app)
        for name, entry in plistlib.loads(seal.read_bytes())['files2'].items():
            if not isinstance(entry, dict) or 'hash2' not in entry:
                continue                            # nested code, sealed by a signature hash instead
            path = str(base / name)
            if files.get(path) != entry['hash2'].hex():
                raise ValueError('Bundle file differs from its code seal: ' + path)
            sealed.add(path)
    if not sealed:
        raise ValueError('The Firefox bundle has no code seal')
    return files, sorted(set(files) - sealed)


# Image access

def debugfs(disk, command):
    offset, _ = smoke.partitions(disk)[1]
    return subprocess.run(['debugfs', '-R', command, '%s?offset=%d' % (disk, offset)],
                          capture_output=True, text=True, errors='replace').stdout


def exists(disk, path):
    return 'Type:' in debugfs(disk, 'stat ' + smoke.quote(path))


def free_space(disk):
    """(free bytes, free inodes) of the root filesystem."""
    stats = debugfs(disk, 'stats -h')
    value = lambda name: int(re.search(r'^%s:\s+(\d+)' % name, stats, re.M)[1])
    return value('Free blocks') * value('Block size'), value('Free inodes')


def read_back(disk, source, work):
    """SHA256 and execute bit of every regular file below an image directory."""
    target = Path(tempfile.mkdtemp(dir=work))
    debugfs(disk, 'rdump %s %s' % (smoke.quote(source), smoke.quote(target)))
    root = target / Path(source).name
    return {str(p.relative_to(root)): (digest(p), os.access(p, os.X_OK))
            for p in root.rglob('*') if p.is_file() and not p.is_symlink()}


def check_launch(disk):
    """Ask this tree's launcher for its QEMU plan and find the plan's files in the image."""
    manifest = json.loads(debugfs(disk, 'cat %s/release.json' % RUNTIME))
    if manifest.get('target') != RUNTIME:
        raise ValueError('Unexpected Firefox runtime in the image')
    command, env = daily.plan(Path(RUNTIME), ['--profile', PROOF + '/profile'], manifest, 'qemu')
    needed = [PYTHON] + command[:3] + env['DYLD_INSERT_LIBRARIES'].split(':')
    needed.append(RUNTIME + '/avfoundation/Frameworks/AVFoundation.framework/Versions/A/AVFoundation')
    searched = env['DYLD_FRAMEWORK_PATH'].split(':') + env['DYLD_LIBRARY_PATH'].split(':')
    needed += [p for p in searched if p.startswith(RUNTIME + '/')]
    missing = [p for p in needed if not exists(disk, p)]
    if missing:
        raise ValueError('The image lacks what the launcher needs: ' + ', '.join(missing))
    # dyld skips an absent search directory; say so instead of guessing what it means.
    return [p for p in searched if p not in needed and not exists(disk, p)]


# Test page

def pattern(nonce):
    """The nonce as colours: no block equals its neighbour, so each is one run of pixels."""
    out = []
    for byte in hashlib.sha256(nonce.encode()).digest()[:BLOCKS]:
        choices = [c for c in PALETTE if not out or c != out[-1]]
        out.append(choices[byte % len(choices)])
    return out


def write_page(out, nonce):
    out.mkdir()
    blocks = ''.join('<i style="background:rgb(%d,%d,%d)"></i>' % c for c in pattern(nonce))
    text = (GUEST / 'index.html.in').read_text()
    (out / 'index.html').write_text(text.replace('@NONCE@', nonce).replace('@BLOCKS@', blocks))
    shutil.copyfile(COCOA / 'firefox-page/picture.png', out / 'picture.png')


def profile_preferences():
    """The QEMU checks' quiet profile, without the two keys the launcher must choose itself."""
    lines = (COCOA / 'firefox-profile/user.js').read_text().splitlines(keepends=True)
    return ''.join(l for l in lines if not re.match(r'user_pref\("(gfx\.webrender\.software|layers\.gpu-process\.enabled)"', l))


def outer_info(app):
    """The outer bundle's Info.plist, as prepare-install.py makes it."""
    info = plistlib.loads((app / 'Contents/Info.plist').read_bytes())
    icon = info.get('CFBundleIconFile', 'firefox.icns')
    keys = ['CFBundleIdentifier', 'CFBundleName', 'CFBundleShortVersionString', 'CFBundleVersion',
            'CFBundleURLTypes', 'CFBundleDocumentTypes']
    return plistlib.dumps({key: info[key] for key in keys if key in info} | dict(
        CFBundleExecutable='firefox-sf', CFBundlePackageType='APPL',
        CFBundleIconFile=icon if icon.endswith('.icns') else icon + '.icns'))


# stage

def stage(image, dmg, app, out, runtime=None, avfoundation=None, selection=None):
    image, app = image.resolve(), app.resolve()
    if not image.is_file() or not (app / 'Contents/Info.plist').is_file():
        raise ValueError('Expected a built desktop image and an unpacked Firefox.app')
    selection = selection or json.loads((REPO / 'release/image/firefox-selection.json').read_text())
    bundle, unsealed = verify_bundle(app, dmg, selection)
    if exists(image, MOZILLA) or exists(image, CONTENTS + '/Info.plist'):
        raise ValueError('The image already has a Firefox bundle: use the unmodified built image')
    files = {MOZILLA + '/' + name: (app / name, os.access(app / name, os.X_OK)) for name in bundle}
    links, added = [], []
    # Some arm64 images ship only the versioned interpreter. Keep the alias in the proof copy.
    if not exists(image, PYTHON) and exists(image, PYTHON + ".14"):
        links.append((PYTHON, "python3.14"))
        added.append("python3-alias")
    if exists(image, RUNTIME + '/release.json'):
        if runtime is not None:
            raise ValueError('The image already has the private runtime: leave out --runtime')
    elif runtime is None:
        raise ValueError('The image has no private Firefox runtime: give --runtime '
                         '(the siliconforest-firefox-runtime build output)')
    else:
        if not (runtime / RUNTIME[1:] / 'release.json').is_file():
            raise ValueError('Not a Firefox runtime tree: ' + str(runtime))
        extra, extra_links = smoke.overlay_entries(runtime)
        files.update(extra)
        links += extra_links
        added.append('runtime')
    provider = RUNTIME + '/avfoundation'
    if avfoundation is not None and provider + '/Frameworks/AVFoundation.framework/Versions/A/AVFoundation' not in files \
            and not exists(image, provider):
        extra, extra_links = smoke.overlay_entries(avfoundation)
        files.update({provider + name: entry for name, entry in extra.items()})
        links += [(provider + name, to) for name, to in extra_links]
        added.append('avfoundation')
    out.mkdir(mode=0o700, parents=True, exist_ok=False)
    disk, nonce = out / 'firefox.img', secrets.token_hex(6)
    try:
        with tempfile.TemporaryDirectory(dir=out) as work:
            work = Path(work)
            write_page(work / 'page', nonce)
            (work / 'user.js').write_text(profile_preferences())
            (work / 'Info.plist').write_bytes(outer_info(app))
            files.update({
                CONTENTS + '/Info.plist': (work / 'Info.plist', False),
                CONTENTS + '/MacOS/firefox-sf': (HERE / 'daily-launch.py', True),
                CONTENTS + '/MacOS/system-runtime.json': (work / 'system-runtime.json', False),
                '/usr/local/share/sffx-qemu-proof/index.html': (work / 'page/index.html', False),
                '/usr/local/share/sffx-qemu-proof/picture.png': (work / 'page/picture.png', False),
                '/usr/libexec/sffx-qemu-proof': (GUEST / 'sffx-qemu-proof.sh', True),
                '/System/Library/LaunchDaemons/org.siliconforest.sffx-qemu-proof.plist':
                    (GUEST / 'org.siliconforest.sffx-qemu-proof.plist', False),
                PROOF + '/profile/user.js': (work / 'user.js', False)})
            (work / 'system-runtime.json').write_text(json.dumps(dict(target=RUNTIME)) + '\n')
            # Whole 4 KiB blocks, one more per file for its directory entry and extents.
            need = sum((source.stat().st_size // 4096 + 2) * 4096 for source, _ in files.values()) + SPARE
            free, inodes = free_space(image)
            if free < need or inodes < 2 * len(files):
                raise ValueError('Not enough room in the image: need %d MiB, %d MiB free, %d inodes free'
                                 % (need >> 20, free >> 20, inodes))
            subprocess.run(['cp', '--reflink=auto', '--sparse=always', '--', str(image), str(disk)], check=True)
            disk.chmod(0o600)
            smoke.write_root(disk, files, dirs=[(PROOF, 0, 0), (PROOF + '/profile', 0, 0)], links=links)
            absent = check_launch(disk)
            want = {name: (sha, files[MOZILLA + '/' + name][1]) for name, sha in bundle.items()}
            if read_back(disk, MOZILLA, work) != want:
                raise ValueError('The bundle in the copy differs from the verified one')
            offset, _ = smoke.partitions(disk)[1]
            subprocess.run(['e2fsck', '-fn', '%s?offset=%d' % (disk, offset)], check=True,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        receipt = dict(state='staged; nothing has run', image=str(image), disk=disk.name, nonce=nonce,
                       firefox=selection['version'], mozilla_sha512=selection['mozilla_sha512'],
                       launcher_sha256=digest(HERE / 'daily-launch.py'), added_support=added,
                       absent_search_directories=absent, bundle_sha256=bundle,
                       bundle_files_without_a_file_seal=unsealed)
        (out / 'staged.json').write_text(json.dumps(receipt, indent=1) + '\n')
    except BaseException:
        shutil.rmtree(out)          # made above, by us: never leave a half-written disk
        raise
    return receipt


# Painted-window check

def read_ppm(path):
    data = Path(path).read_bytes()
    header = re.match(rb'P6\s(\d+) (\d+)\s255\s', data)
    if not header:
        raise ValueError('Expected a binary PPM capture')
    width, height = int(header[1]), int(header[2])
    pixels = data[header.end():]
    if len(pixels) != width * height * 3:
        raise ValueError('Truncated capture')
    return width, height, pixels


def find_page(path, nonce, tolerance=12):
    """Find the nonce's colour strip, its full height, and legible-looking text below it.
    Returns a dict with the position, or None."""
    width, height, pixels = read_ppm(path)
    want = pattern(nonce)

    def colour(x, y):
        i = (y * width + x) * 3
        return pixels[i:i + 3]

    def near(pixel, c):
        return all(abs(a - b) <= tolerance for a, b in zip(pixel, c))

    def strip(y):
        runs, known = [], {}
        previous, start = None, 0
        for x in range(width + 1):
            pixel = colour(x, y) if x < width else None
            if pixel not in known:
                known[pixel] = next((c for c in PALETTE if pixel and near(pixel, c)), None)
            if x == width or known[pixel] != previous:
                runs.append((previous, start, x - start))
                previous, start = known[pixel], x
        for i in range(len(runs) - BLOCKS + 1):
            part = runs[i:i + BLOCKS]
            sizes = [r[2] for r in part]
            if [r[0] for r in part] == want and min(sizes) >= 8 and max(sizes) - min(sizes) <= 2:
                return part[0][1], sum(sizes)
        return None

    for top in range(0, height, 4):
        place = strip(top)
        if not place:
            continue
        left, span = place
        block = span // BLOCKS
        while top and strip(top - 1) == place:
            top -= 1
        rows = 0
        while top + rows < height and strip(top + rows) == place:
            rows += 1
        below = top + rows
        if abs(rows - block) > 2 or below + 2 * block > height:
            continue                # partly covered, or cut off by the screen
        box = [colour(x, y) for y in range(below + 2, below + 2 * block - 2) for x in range(left + 2, left + span - 2)]
        dark = sum(max(p) < 96 for p in box) / len(box)
        light = sum(min(p) > 200 for p in box) / len(box)
        if 0.02 <= dark <= 0.5 and light >= 0.4:
            return dict(left=left, top=top, block=block, text_dark=round(dark, 3), text_light=round(light, 3))
    return None


def read_console(text, nonce):
    """What the guest job has said so far; kernel output may be mixed in between lines."""
    found = dict(desktop=None, started=False, loaded=False, exit=None)
    plan = re.search(r'SFFXQ_PLAN desktop=(\w+)', text)
    found['desktop'] = plan and plan[1]
    found['started'] = 'SFFXQ_STARTED pid=' in text
    found['loaded'] = bool(re.search(r'SFFXQ_TITLE [^\n]*is titled "SFFXQ %s loaded image=160x100' % re.escape(nonce), text))
    ended = re.search(r'SFFXQ_EXIT (status=[^\r\n]*)', text)
    found['exit'] = ended and ended[1]
    return found


def stop(process):
    """SIGINT lets qd_run.py quit QEMU itself; the process group is the fallback."""
    if process.poll() is None:
        process.send_signal(signal.SIGINT)
        try:
            process.wait(60)
        except subprocess.TimeoutExpired:
            pass
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    process.wait()


def run(staged, runner, results, timeout=3600, accel='tcg', window=False, keep=False, every=10.0, capture=vnc.shot):
    receipt = json.loads((staged / 'staged.json').read_text())
    nonce = receipt['nonce']
    staged, results = staged.resolve(), results.resolve()
    sock, log = results / 'vnc.sock', results / 'vm/serial.log'
    if len(os.fsencode(results / 'vm/serial.sock')) > 100:
        raise ValueError('Results path is too long for a Unix socket: choose a shorter --results')
    results.mkdir(mode=0o700, parents=True, exist_ok=False)
    command = [str(runner.resolve()), '--image', str(staged / receipt['disk']), '--out', str(results / 'vm'),
               '--timeout', str(timeout), '--smp', '4', '--memory', '3072',
               '--pointer', 'tablet', '--input-seen', 'QDDESK_INPUT', '--shot-every', '0',
               '--qemu-arg=-vnc', '--qemu-arg=unix:%s' % sock] + (['--window'] if window else [])
    if accel != 'tcg':          # the default; runners from before --accel have only that
        command += ['--accel', accel]
    # A QMP screen dump can hang QEMU while the compositor draws (docs/release/QEMU.md).
    env = dict(os.environ, QD_NO_SHOTS='1')
    result = dict(passed=False, reason='', console=None, painted=[])
    begin = time.monotonic()
    with (results / 'runner.log').open('wb') as output:
        process = subprocess.Popen(command, stdout=output, stderr=subprocess.STDOUT, env=env, start_new_session=True)
        try:
            while True:
                over = process.poll() is not None
                console = read_console(log.read_text(errors='replace') if log.exists() else '', nonce)
                result['console'] = console
                if console['exit']:
                    result['reason'] = 'Firefox or its launcher ended: ' + console['exit']
                    break
                if over or time.monotonic() - begin > timeout:
                    result['reason'] = 'The VM ended' if over else 'Timed out'
                    break
                if console['loaded'] and console['desktop'] == 'qemu':
                    latest = results / 'latest.ppm'
                    try:
                        capture(str(sock), str(latest))
                        place = find_page(latest, nonce)
                    except (OSError, EOFError, RuntimeError, ValueError) as error:
                        result['last_capture_error'], place = str(error), None
                    if place:
                        name = 'painted-%d.ppm' % (len(result['painted']) + 1)
                        latest.replace(results / name)
                        result['painted'].append(dict(capture=name, seconds=round(time.monotonic() - begin, 1), **place))
                    else:
                        result['painted'].clear()
                    # Two in a row, apart in time: a window that stays, not one frame before a crash.
                    if len(result['painted']) == 2:
                        result.update(passed=True, reason='The page was painted in two captures while Firefox ran')
                        break
                time.sleep(every)
            (results / 'result.json').write_text(json.dumps(result, indent=1) + '\n')
            if result['passed'] and keep:
                print('Painted. The desktop stays up until its window closes or you press Ctrl-C.', flush=True)
                process.wait()
        except KeyboardInterrupt:
            if not result['passed']:
                result['reason'] = 'Interrupted'
        finally:
            stop(process)
            # The guest's writes include generated SSH keys; the staged disk stays as it was.
            (results / 'vm/system-overlay.qcow2').unlink(missing_ok=True)
            (results / 'result.json').write_text(json.dumps(result, indent=1) + '\n')
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest='command', required=True)
    s = commands.add_parser('stage')
    s.add_argument('--image', type=Path, required=True, help='built siliconforest-qemu.img (only read)')
    s.add_argument('--dmg', type=Path, required=True, help="Mozilla's Firefox DMG")
    s.add_argument('--app', type=Path, required=True, help='Firefox.app unpacked from it')
    s.add_argument('--out', type=Path, required=True, help='new directory for the disposable disk')
    s.add_argument('--runtime', type=Path, help='firefox-runtime build output, only for an image without it')
    s.add_argument('--avfoundation', type=Path, help='directory with Frameworks/AVFoundation.framework, '
                   'used only when the runtime lacks that provider')
    r = commands.add_parser('run')
    r.add_argument('--staged', type=Path, required=True, help='directory made by stage')
    r.add_argument('--runner', type=Path, required=True, help='siliconforest-qemu from .#qemu-runner')
    r.add_argument('--results', type=Path, required=True, help='new directory for the console, captures and result.json')
    r.add_argument('--timeout', type=int, default=3600)
    r.add_argument('--accel', choices=['tcg', 'kvm'], default='tcg')
    r.add_argument('--window', action='store_true', help='also show the desktop in a QEMU window')
    r.add_argument('--keep', action='store_true', help='leave the desktop up after the check passes')
    c = commands.add_parser('check')
    c.add_argument('--staged', type=Path, required=True)
    c.add_argument('capture', type=Path)
    a = parser.parse_args()
    try:
        if a.command == 'stage':
            receipt = stage(a.image, a.dmg, a.app, a.out, a.runtime, a.avfoundation)
            print(json.dumps({k: v for k, v in receipt.items() if not k.startswith('bundle_')}, indent=1))
            return 0
        if a.command == 'run':
            result = run(a.staged, a.runner, a.results, a.timeout, a.accel, a.window, a.keep)
            print(json.dumps(result, indent=1))
            return 0 if result['passed'] else 1
        place = find_page(a.capture, json.loads((a.staged / 'staged.json').read_text())['nonce'])
        print(json.dumps(place) if place else 'The test page is not painted in this capture')
        return 0 if place else 1
    except (OSError, ValueError, KeyError, subprocess.CalledProcessError) as error:
        print('qemu-firefox: %s' % error, file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main())
