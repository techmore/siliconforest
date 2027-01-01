#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 SiliconForest contributors
"""The QEMU images replace sf-netd's Wi-Fi job with the wired one; the release's stays as it is.

Host only: no guest, no image build. Needs nix-instantiate, debugfs, mke2fs, e2fsck and sfdisk.
"""
import json
from pathlib import Path
import plistlib
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
NATIVE = HERE.parent / 'm1-bwfm/netd/org.siliconforest.sf-netd.plist'
WIRED = HERE / 'guest/org.siliconforest.sf-netd.plist'
DEST = '/System/Library/LaunchDaemons/org.siliconforest.sf-netd.plist'
sys.path.insert(0, str(ROOT / 'release'))
sys.dont_write_bytecode = True
smoke = __import__('qemu-smoke')


def run(*args, **kwargs):
    return subprocess.run([str(a) for a in args], check=True, capture_output=True, text=True, **kwargs).stdout


def make_disk(work):
    """A small GPT disk shaped like the release's QEMU disk, with the release's job in its root."""
    root, disk, ext4 = work / 'root', work / 'base.img', work / 'root.ext4'
    for d in ('System/Library/LaunchDaemons', 'usr/bin', 'usr/libexec'):
        (root / d).mkdir(parents=True)
    (root / DEST[1:]).write_bytes(NATIVE.read_bytes())
    (root / 'System/Library/LaunchDaemons/org.siliconforest.desktop.plist').write_text('M1 desktop\n')
    run('mke2fs', '-q', '-t', 'ext4', '-d', root, ext4, '8M')
    with open(disk, 'wb') as f:
        f.truncate(12 << 20)
    run('sfdisk', '-q', disk, input='label: gpt\nstart=2048, size=2048\nstart=4096, size=16384\n')
    with open(disk, 'r+b') as f:
        f.seek(4096 * 512)
        f.write(ext4.read_bytes())
    return disk


def debugfs(disk, command):
    offset, _ = smoke.partitions(disk)[1]
    return run('debugfs', '-R', command, '%s?offset=%d' % (disk, offset))


class WiredImage(unittest.TestCase):
    def test_wired_job_differs_from_the_wifi_job_only_by_the_switch(self):
        native, wired = (plistlib.loads(p.read_bytes()) for p in (NATIVE, WIRED))
        self.assertEqual(native['ProgramArguments'], ['/usr/sbin/sf-netd', 'en0'])
        self.assertEqual(wired.pop('ProgramArguments'), ['/usr/sbin/sf-netd', '--wired', 'en0'])
        native.pop('ProgramArguments')
        self.assertEqual(wired, native)

    def image_config(self, proof):
        # Evaluates release/qemu-image.nix with stand-in builders: its JSON input is the result.
        stub = '''let pkgs = { lib.optionalString = c: s: if c then s else "";
            lib.optionalAttrs = c: a: if c then a else { };
            writeText = name: text: if name == "qemu-release-inputs.json" then text else name;
            runCommand = name: attrs: script: script;
            python3 = null; e2fsprogs = null; mtools = null; };
          in import %s { inherit pkgs; disk = "disk"; proof = %s; }''' % (
            ROOT / 'release/qemu-image.nix', 'true' if proof else 'false')
        script = json.loads(run('nix-instantiate', '--eval', '--strict', '--json', '--read-write-mode', '-E', stub))
        return json.loads(script[script.index('{'):script.rindex('}') + 1])

    def test_desktop_and_proof_images_carry_the_wired_job(self):
        for proof in (False, True):
            with self.subTest(proof=proof):
                entry = self.image_config(proof)['files'][DEST]
                self.assertEqual(Path(entry['source']).read_bytes(), WIRED.read_bytes())
                self.assertFalse(entry['executable'])

    def assert_wired(self, disk):
        self.assertEqual(debugfs(disk, 'cat ' + DEST), WIRED.read_text())
        stat = debugfs(disk, 'stat ' + DEST)
        self.assertRegex(stat, r'Mode:\s+0644')
        self.assertRegex(stat, r'User:\s+0\s+Group:\s+0')

    def test_image_writer_replaces_the_wifi_job(self):
        with tempfile.TemporaryDirectory() as directory:
            disk = make_disk(Path(directory))
            self.assertEqual(debugfs(disk, 'cat ' + DEST), NATIVE.read_text())
            smoke.write_root(disk, {DEST: (WIRED, False)})
            self.assert_wired(disk)

    def test_prepare_run_replaces_the_wifi_job_in_its_copy_only(self):
        with tempfile.TemporaryDirectory() as directory:
            work = Path(directory)
            disk = make_disk(work)
            before = disk.read_bytes()
            run('sh', ROOT / 'release/image/qemu/prepare-run.sh', disk, work / 'run', '60', 'none')
            self.assert_wired(work / 'run/disk.img')
            self.assertEqual(disk.read_bytes(), before)


if __name__ == '__main__':
    unittest.main()
