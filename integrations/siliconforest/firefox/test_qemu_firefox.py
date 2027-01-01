#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Host-only checks of qemu-firefox.py on a small GPT fixture, a stand-in bundle and a stand-in
VM runner. No guest, image build or Mozilla file is used: nothing here proves a painted window.

Needs debugfs, mke2fs, e2fsck, sfdisk and sh.
"""
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import plistlib
import socket
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.dont_write_bytecode = True
sys.path.insert(0, str(HERE.parent / 'qemu-dev'))
from test_wired_image import make_disk

spec = importlib.util.spec_from_file_location('qemu_firefox', HERE / 'qemu-firefox.py')
tool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tool)
R = tool.RUNTIME


def put(root, files):
    for name, text in files.items():
        path = root / name.lstrip('/')
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)


def paint(path, nonce, scale=1, left=100, top=90, text=True, cover=0, size=(1024, 768)):
    """A capture of the page as the style sheet lays it out."""
    width, height = size
    pixels = bytearray(b'\x30\x40\x38' * (width * height))

    def box(x, y, w, h, colour):
        for row in range(y, min(y + h, height)):
            pixels[(row * width + x) * 3:(row * width + x + w) * 3] = bytes(colour) * w
    block = 24 * scale
    for i, colour in enumerate(tool.pattern(nonce)):
        box(left + i * block, top, block, block, [c + 3 for c in colour])
    box(left, top + block, 12 * block, 2 * block, (255, 255, 255))
    if text:
        for i in range(20):
            box(left + (20 + i * 11) * scale, top + block + 14 * scale, 4 * scale, 20 * scale, (0, 0, 0))
    if cover:
        box(left, top, cover, 3 * block, (10, 10, 10))
    Path(path).write_bytes(b'P6\n%d %d\n255\n' % size + bytes(pixels))


class Fixture(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.work = Path(temporary.name)
        spare = patch.object(tool, 'SPARE', 1 << 16)
        spare.start()
        self.addCleanup(spare.stop)

    def bundle(self):
        app, dmg = self.work / 'Firefox.app', self.work / 'Firefox.dmg'
        put(app, {'Contents/MacOS/firefox': 'main', 'Contents/MacOS/plugin container': 'helper',
                  'Contents/Resources/omni.ja': 'archive' * 2000})
        (app / 'Contents/MacOS/firefox').chmod(0o755)
        (app / 'Contents/Info.plist').write_bytes(plistlib.dumps(dict(
            CFBundleShortVersionString='160.0', CFBundleIdentifier='org.mozilla.firefox', CFBundleExecutable='firefox')))
        seal = dict(files2={'Resources/omni.ja': dict(hash2=hashlib.sha256(
            (app / 'Contents/Resources/omni.ja').read_bytes()).digest()), 'MacOS/firefox': dict(cdhash=b'x')})
        (app / 'Contents/_CodeSignature').mkdir()
        (app / 'Contents/_CodeSignature/CodeResources').write_bytes(plistlib.dumps(seal))
        dmg.write_text('archive fixture')
        selection = dict(version='160.0', official_bundle_files=5, mozilla_sha512=tool.digest(dmg, 'sha512'))
        return dict(app=app, dmg=dmg, selection=selection)

    def runtime(self, avfoundation=True):
        tree = self.work / 'runtime'
        selection = json.loads((tool.REPO / 'release/image/firefox-selection.json').read_text())
        del selection['_comment']
        override = lambda name: R + '/overrides/' + name + '/Frameworks'
        manifest = dict(selection, target=R, original_bundle=tool.MOZILLA, network_override=override('network-v1'),
                        audio_override=override('audio-clock-v1'), video_override=override('video-clock-0172-v1'))
        put(tree, {R + '/release.json': json.dumps(manifest), R + '/surface/bin/surface-session': 'x',
                   R + '/sandbox/libsffx-sandbox.dylib': 'x', R + '/io/libsffx-io-policy.dylib': 'x',
                   R + '/compat/usr/lib/libcups.2.dylib': 'x',
                   R + '/compat/System/Library/Frameworks/Vision.framework/Vision': 'x',
                   tool.CONTENTS + '/MacOS/firefox-sf': 'launcher from before QEMU support',
                   **{override(n) + '/A.framework/A': 'x' for n in ['network-v1', 'audio-clock-v1', 'video-clock-0172-v1']}})
        if avfoundation:
            self.avfoundation(tree / (R + '/avfoundation')[1:])
        return tree

    def avfoundation(self, root):
        framework = root / 'Frameworks/AVFoundation.framework'
        put(framework, {'Versions/A/AVFoundation': 'x'})
        (framework / 'Versions/Current').symlink_to('A')
        return root

    def image(self, runtime=None, python=tool.PYTHON):
        base = make_disk(self.work)
        files, links = tool.smoke.overlay_entries(runtime) if runtime else ({}, [])
        tools = self.work / 'tools'
        put(tools, {'x': 'x'})
        files.update({'/usr/libexec/iosurfaced': (tools / 'x', True), python: (tools / 'x', True)})
        tool.smoke.write_root(base, files, links=links)
        return base


class Stage(Fixture):
    def test_versioned_python_gets_an_alias_only_in_the_copy(self):
        image = self.image(self.runtime(), python=tool.PYTHON + ".14")
        out = self.work / "out"
        tool.stage(image, out=out, **self.bundle())
        self.assertFalse(tool.exists(image, tool.PYTHON))
        stat = tool.debugfs(out / "firefox.img", "stat " + tool.PYTHON)
        self.assertIn('Fast link dest: "python3.14"', stat)

    def test_copy_has_bundle_launcher_and_page_and_the_image_is_unchanged(self):
        image, out = self.image(self.runtime()), self.work / 'out'
        before = tool.digest(image)
        given = self.bundle()
        receipt = tool.stage(image, out=out, **given)
        self.assertEqual(tool.digest(image), before)
        disk = out / 'firefox.img'
        cat = lambda path: tool.debugfs(disk, 'cat ' + tool.smoke.quote(path))
        self.assertEqual(cat(tool.MOZILLA + '/Contents/MacOS/plugin container'), 'helper')
        self.assertRegex(tool.debugfs(disk, 'stat ' + tool.MOZILLA + '/Contents/MacOS/firefox'), r'Mode:\s+0755')
        self.assertEqual(cat(tool.CONTENTS + '/MacOS/firefox-sf'), (HERE / 'daily-launch.py').read_text())
        self.assertRegex(tool.debugfs(disk, 'stat ' + tool.CONTENTS + '/MacOS/firefox-sf'), r'Mode:\s+0755')
        self.assertIn(receipt['nonce'], cat('/usr/local/share/sffx-qemu-proof/index.html'))
        self.assertIn('sffx-qemu-proof', cat('/System/Library/LaunchDaemons/org.siliconforest.sffx-qemu-proof.plist'))
        self.assertIn('<string>firefox-sf</string>', cat(tool.CONTENTS + '/Info.plist'))
        profile = cat(tool.PROOF + '/profile/user.js')
        self.assertIn('network.captive-portal-service.enabled', profile)
        self.assertNotIn('user_pref("gfx.webrender.software"', profile)
        self.assertEqual(receipt['added_support'], [])
        self.assertIn('Contents/MacOS/firefox', receipt['bundle_files_without_a_file_seal'])
        self.assertEqual(sorted(p.name for p in out.iterdir()), ['firefox.img', 'staged.json'])
        with self.assertRaisesRegex(ValueError, 'already has a Firefox bundle'):
            tool.stage(disk, out=self.work / 'again', **given)
        with self.assertRaises(FileExistsError):
            tool.stage(image, out=out, **given)
        self.assertTrue(disk.exists())

    def test_missing_support_is_named_and_can_be_supplied(self):
        runtime, given = self.runtime(avfoundation=False), self.bundle()
        image, out = self.image(), self.work / 'out'
        with self.assertRaisesRegex(ValueError, 'give --runtime'):
            tool.stage(image, out=out, **given)
        with self.assertRaisesRegex(ValueError, 'lacks .*AVFoundation'):
            tool.stage(image, out=out, runtime=runtime, **given)
        self.assertFalse(out.exists())
        receipt = tool.stage(image, out=out, runtime=runtime, avfoundation=self.avfoundation(self.work / 'av'), **given)
        self.assertEqual(receipt['added_support'], ['runtime', 'avfoundation'])
        self.assertEqual(tool.debugfs(out / 'firefox.img', 'cat %s/avfoundation/Frameworks/AVFoundation.framework/Versions/Current/AVFoundation' % R), 'x')
        self.assertIn('SFFX_DESKTOP', tool.debugfs(out / 'firefox.img', 'cat %s/MacOS/firefox-sf' % tool.CONTENTS))

    def test_wrong_inputs_are_refused_before_anything_is_written(self):
        image, out, given = self.image(self.runtime()), self.work / 'out', self.bundle()
        for change, message in [(dict(mozilla_sha512='0'), 'not the Firefox archive'), (dict(version='161.0'), 'another Firefox'),
                                (dict(official_bundle_files=6), 'bundle files')]:
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, message):
                tool.stage(image, out=out, **dict(given, selection=given['selection'] | change))
        (given['app'] / 'Contents/Resources/omni.ja').write_text('changed')
        with self.assertRaisesRegex(ValueError, 'differs from its code seal'):
            tool.stage(image, out=out, **given)
        self.assertFalse(out.exists())

    def test_full_image_is_refused_and_leaves_nothing(self):
        image, out = self.image(self.runtime()), self.work / 'out'
        with patch.object(tool, 'SPARE', 1 << 30), self.assertRaisesRegex(ValueError, 'Not enough room'):
            tool.stage(image, out=out, **self.bundle())
        self.assertFalse(out.exists())


class Painted(Fixture):
    def find(self, seen='aabbccddeeff', **how):
        paint(self.work / 'shot.ppm', seen, **how)
        return tool.find_page(self.work / 'shot.ppm', 'aabbccddeeff')

    def test_page_is_found_at_either_scale(self):
        self.assertEqual({k: self.find()[k] for k in ('left', 'top', 'block')}, dict(left=100, top=90, block=24))
        self.assertEqual(self.find(scale=2, top=91)['top'], 91)

    def test_other_pages_and_partial_paints_are_not(self):
        self.assertIsNone(self.find(seen='another nonce'))
        self.assertIsNone(self.find(text=False))
        self.assertIsNone(self.find(cover=30))
        self.assertIsNone(self.find(top=730))

    def test_neighbouring_blocks_always_differ(self):
        for n in range(200):
            colours = tool.pattern(str(n))
            self.assertTrue(all(a != b for a, b in zip(colours, colours[1:])))


RUNNER = '''#!%s
import signal, sys, time
from pathlib import Path
out = Path(sys.argv[sys.argv.index('--out') + 1]); out.mkdir()
(out / 'system-overlay.qcow2').write_text('guest writes')
(out / 'serial.log').write_text(%r)
def end(*_):
    (out / 'quit').write_text('clean'); sys.exit(0)
signal.signal(signal.SIGINT, end)
time.sleep(%s)
'''


class Run(Fixture):
    nonce = 'aabbccddeeff'

    def run_with(self, console, capture=None, seconds=30, timeout=20):
        staged, runner = self.work / 'staged', self.work / 'runner'
        put(staged, {'staged.json': json.dumps(dict(nonce=self.nonce, disk='firefox.img'))})
        runner.write_text(RUNNER % (sys.executable, console, seconds))
        runner.chmod(0o755)
        return tool.run(staged, runner, self.work / 'r', timeout=timeout, every=0.1,
                        capture=capture or (lambda _, path: paint(path, self.nonce)))

    def console(self, desktop='qemu', image='160x100'):
        return ('SFFXQ_PLAN desktop=%s\r\nSFFXQ_STARTED pid=7\r\nSFFXQ_TITLE WindowServer: window 3 is titled '
                '"SFFXQ %s loaded image=%s \u2014 Mozilla Firefox"\r\n' % (desktop, self.nonce, image))

    def test_passes_only_after_two_painted_captures_and_stops_the_vm(self):
        result = self.run_with(self.console())
        self.assertTrue(result['passed'], result)
        self.assertEqual([p['capture'] for p in result['painted']], ['painted-1.ppm', 'painted-2.ppm'])
        self.assertEqual((self.work / 'r/vm/quit').read_text(), 'clean')
        self.assertFalse((self.work / 'r/vm/system-overlay.qcow2').exists())
        self.assertTrue(json.loads((self.work / 'r/result.json').read_text())['passed'])

    def test_title_without_paint_fails(self):
        result = self.run_with(self.console(), capture=lambda _, path: paint(path, 'desktop only'), timeout=1)
        self.assertEqual((result['passed'], result['reason'], result['console']['loaded']), (False, 'Timed out', True))

    def test_paint_without_the_qemu_plan_or_the_picture_fails(self):
        for name, text in [('native', self.console(desktop='native')), ('picture', self.console(image='failed'))]:
            with self.subTest(name), tempfile.TemporaryDirectory() as directory:
                self.work = Path(directory)
                self.assertFalse(self.run_with(text, timeout=1)['passed'])

    def test_firefox_exit_and_vm_end_are_failures(self):
        result = self.run_with(self.console() + 'SFFXQ_EXIT status=139\r\n')
        self.assertEqual((result['passed'], result['reason']), (False, 'Firefox or its launcher ended: status=139'))
        with tempfile.TemporaryDirectory() as directory:
            self.work = Path(directory)
            self.assertEqual(self.run_with('', seconds=0)['reason'], 'The VM ended')


class GuestScript(Fixture):
    def run_script(self, plan):
        root = self.work
        script = (tool.GUEST / 'sffx-qemu-proof.sh').read_text()
        for old, new in [('/private/var/run/qemu-desktop', root), ('/Applications/Firefox.app/Contents/MacOS', root),
                         ('/private/var/db/sffx/qemu-proof', root), ('HOME=/var/root', 'HOME=%s' % root),
                         ('PATH=/opt/homebrew/bin:', 'PATH=%s:' % os.environ['PATH']), ('sleep 5', 'sleep 0.2')]:
            self.assertIn(old, script)
            script = script.replace(old, str(new))
        launcher = root / 'firefox-sf'
        launcher.write_text('''#!/bin/sh
[ "$1" = --sf-plan ] && { echo '%s'; exit 0; }
logs=$HOME/Library/Logs/SiliconForest/Firefox; mkdir -p "$logs"
echo "$SF_WS_TRACE $*" > "$logs/args"
echo 'WindowServer: window 3 is titled "SFFXQ abc loaded image=160x100"' > "$logs/firefox-1-$$.log"
sleep 1; exit 3
''' % plan)
        launcher.chmod(0o755)
        with socket.socket(socket.AF_UNIX) as desktop:
            desktop.bind(str(root / 'wayland-0'))
            return subprocess.run(['sh', '-c', script], env=dict(os.environ, SFFXQ_SETTLE='0'),
                                  capture_output=True, text=True, timeout=20).stdout

    def test_console_lines_are_the_ones_the_host_reads(self):
        console = self.run_script('"SFFX_DESKTOP": "qemu"')
        self.assertEqual(tool.read_console(console, 'abc'), dict(desktop='qemu', started=True, loaded=True, exit='status=3'))
        arguments = (self.work / 'Library/Logs/SiliconForest/Firefox/args').read_text()
        self.assertRegex(arguments, r'^1 --no-remote --profile \S+/profile file:///usr/local/share/sffx-qemu-proof/index\.html')
        self.assertIn('SFFXQ_LOG WindowServer', console)

    def test_another_desktop_is_refused(self):
        found = tool.read_console(self.run_script('{}'), 'abc')
        self.assertEqual((found['desktop'], found['started'], found['exit']), ('native', False, 'status=wrong-desktop'))


if __name__ == '__main__':
    unittest.main()
