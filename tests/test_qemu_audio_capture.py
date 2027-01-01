# SPDX-License-Identifier: MIT
"""sfpcmcap and the guest's sound capture script, on the host: real pseudo-terminals and real
captured files, but stand-ins for coreaudiod and its clients. No guest, no sound device. What
passes here says nothing about the real server in QEMU."""
import array
import math
import os
from pathlib import Path
import shutil
import signal
import stat
import struct
import subprocess
import sys
import tempfile
import time
import unittest

AUDIO = Path(__file__).resolve().parents[1] / 'integrations/siliconforest/m1-sound/sysaudio'
CC = os.environ.get('CC') or next((c for c in ('cc', 'clang', 'gcc') if shutil.which(c)), None)
RATE = 48000

# The server's side as coreaudiod has it for a stand-in node: an engine line, periods of 512 frames
# paced by the host clock while a client plays, the sum of the clients. A client is a file with
# its side and frequency; renaming it tells the client that it was played.
SERVER = r'''
import math, os, pathlib, struct, sys, time
run = pathlib.Path(os.environ['SFQC_ROOT'], 'run'); node = os.environ['COREAUDIOD_SPEAKER_DEVICE']
say = lambda s: print('coreaudiod: ' + s, file=sys.stderr, flush=True)
mode = os.environ.get('FAKE', '')
if mode == 'busy': say('the name is taken'); sys.exit(1)
say('Speakers (SFAudio:speakers) on %s at 48000 Hz, 2 channels, software volume' % node)
say('serving org.siliconforest.audio.coreaudiod')
prefs = pathlib.Path(os.environ['SFQC_ROOT'], 'Library/Preferences/org.siliconforest.audio.plist')
prefs.write_text('changed by the server')
fd = os.open(node, os.O_WRONLY | os.O_NOCTTY); at = {}; due = time.time(); periods = 0
while True:
    clients = list(run.glob('*.play'))
    if not clients: time.sleep(.01); due = time.time(); continue
    mix = [0.0] * 1024
    for c in clients:
        side, hertz, total = c.read_text().split(); k = at.get(c, 0); total = int(total)
        for i in range(min(512, total - k)):
            mix[2 * i + (side == 'r')] += 3276.7 * math.sin(2 * math.pi * float(hertz) * (k + i) / 48000)
        at[c] = k + 512
        if at[c] >= total: c.rename(c.with_suffix('.done'))
    periods += 1
    if mode == 'drop' and periods == 100: continue
    data = struct.pack('<1024h', *map(round, mix))
    while data: data = data[os.write(fd, data):]
    due += 512 / 48000; time.sleep(max(0, due - time.time()))
'''
TONE = r'''
import os, pathlib, sys, time
if sys.argv[1] == '-l':
    extra = os.environ.get('FAKE') == 'second'
    if extra: print('sftone: device Real:codec "Codec"')
    print('sftone: device SFAudio:speakers "Speakers" (default output)')
    print('sftone: %s' % ('2 devices' if extra else '1 device')); sys.exit()
a = dict(zip(sys.argv[1::2], sys.argv[2::2])); run = pathlib.Path(os.environ['SFQC_ROOT'], 'run')
f = run / (a['-n'] + '.tmp'); f.write_text('%s %s %d' % (a['-c'], a['-f'], float(a['-s']) * 48000))
f.rename(f.with_suffix('.play'))
while not f.with_suffix('.done').exists(): time.sleep(.02)
'''


def tone(left=440.0, right=997.0, length=2.0, lead=(0, 0), amplitude=3276.8):
    frames = int(length * RATE)
    pcm = array.array('h', bytes(4 * (frames + max(lead) + 100)))
    for side, hertz in enumerate((left, right)):
        for i in range(frames):
            pcm[2 * (i + lead[side]) + side] = round(amplitude * math.sin(2 * math.pi * hertz * i / RATE))
    return pcm


@unittest.skipUnless(CC and sys.platform == 'linux', 'needs a C compiler on Linux')
class QemuAudioCapture(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.build = tempfile.TemporaryDirectory()
        cls.tool = Path(cls.build.name, 'sfpcmcap')
        subprocess.run([CC, '-std=c11', '-O2', '-Wall', '-Wextra', '-Werror', AUDIO / 'user/sfpcmcap.c', '-lm', '-o', cls.tool],
                       check=True)

    @classmethod
    def tearDownClass(cls):
        cls.build.cleanup()

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.wav = self.tmp / 'out.wav'

    # the tool -----------------------------------------------------------------------------------
    def capture(self, *args):
        p = subprocess.Popen([self.tool, 'capture', '-o', self.wav, *args], stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE, text=True)
        self.addCleanup(lambda: (p.poll() is None and p.kill(), p.communicate()))
        line = p.stdout.readline()
        self.assertTrue(line.startswith('sfpcmcap: node /dev/'), line)
        return p, line.split()[-1]

    def write(self, node, data):
        fd = os.open(node, os.O_WRONLY | os.O_NOCTTY)
        try:
            self.assertTrue(stat.S_ISCHR(os.fstat(fd).st_mode))
            for i in range(0, len(data), 2048):
                part = data[i:i + 2048]
                while part:
                    part = part[os.write(fd, part):]
        finally:
            os.close(fd)

    def end(self, p, status):
        p.send_signal(signal.SIGTERM)
        out, err = p.communicate(timeout=10)
        self.assertEqual(p.returncode, status, out + err)
        return out

    def payload(self):
        data = self.wav.read_bytes()
        self.assertEqual(struct.unpack('<4sI8sIHHIIHH4sI', data[:44]),
                         (b'RIFF', len(data) - 8, b'WAVEfmt ', 16, 1, 2, RATE, 192000, 4, 16, b'data', len(data) - 44))
        return data[44:]

    def verify(self, pcm, *extra, length=2):
        body = pcm if isinstance(pcm, bytes) else pcm.tobytes()
        self.wav.write_bytes(struct.pack('<4sI8sIHHIIHH4sI', b'RIFF', len(body) + 36, b'WAVEfmt ', 16, 1, 2, RATE,
                                         192000, 4, 16, b'data', len(body)) + body)
        p = subprocess.run([self.tool, 'verify', '-l', '440', '-r', '997', '-s', str(length), *extra, self.wav],
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        return p.returncode, p.stdout

    def test_every_byte_value_passes_unchanged_across_reopens(self):
        p, node = self.capture()
        data = bytes(range(256)) * 400      # includes ^C, ^D, ^O, ^S, CR and LF
        self.write(node, data)
        self.write(node, data[::-1])
        self.end(p, 0)
        self.assertEqual(self.payload(), data + data[::-1])

    def test_kept_length_is_bounded_and_the_writer_is_not_held(self):
        p, node = self.capture('-s', '1')
        self.write(node, b'\1\2\3\4' * (3 * RATE))
        self.assertIn('384000 bytes dropped', self.end(p, 0))
        self.assertEqual(len(self.payload()), 192000)

    def test_time_limit_ends_it_under_a_continuous_writer(self):
        p, node = self.capture('-t', '1')
        fd = os.open(node, os.O_WRONLY | os.O_NOCTTY | os.O_NONBLOCK)
        self.addCleanup(os.close, fd)
        give_up = time.time() + 10
        while p.poll() is None and time.time() < give_up:
            try:
                os.write(fd, bytes(2048))
            except OSError:
                pass
            time.sleep(.005)
        self.assertEqual(p.returncode, 0)
        self.assertIn('time limit', p.stdout.read())

    def test_nothing_and_a_broken_frame_are_not_success(self):
        p, _ = self.capture()
        self.end(p, 3)
        self.assertEqual(self.verify(b'')[0], 2)
        self.wav.unlink()
        p, node = self.capture()
        self.write(node, b'12345')
        self.end(p, 4)
        self.assertEqual(self.payload(), b'1234')

    def test_an_existing_file_or_link_is_not_touched(self):
        self.wav.write_text('mine')
        link = self.tmp / 'link'
        link.symlink_to(self.tmp / 'elsewhere')
        for path in (self.wav, link):
            p = subprocess.run([self.tool, 'capture', '-o', path, '-t', '1'], capture_output=True)
            self.assertEqual(p.returncode, 1)
        self.assertEqual(self.wav.read_text(), 'mine')
        self.assertFalse((self.tmp / 'elsewhere').exists())

    def test_bounds_are_enforced(self):
        for args in (['-s', '61'], ['-s', 'nan'], ['-t', '601'], ['-t', '5x'], ['extra']):
            p = subprocess.run([self.tool, 'capture', '-o', self.wav, *args], capture_output=True)
            self.assertEqual(p.returncode, 2, args)
            self.assertFalse(self.wav.exists())

    def test_verify_accepts_tones_that_start_apart(self):
        rc, out = self.verify(tone(lead=(700, 9001)))
        self.assertEqual(rc, 0, out)
        self.assertIn('-20.0 dBFS', out)

    def test_verify_refuses_what_is_not_the_tones(self):
        good = tone()
        silent_right = array.array('h', (v if i % 2 == 0 else 0 for i, v in enumerate(good)))
        gap = array.array('h', good)
        gap[60000:61024] = array.array('h', bytes(2048))
        noise = array.array('h', (v + (200 if (i // 2) % 7 == 0 else 0) for i, v in enumerate(good)))
        cases = {'silence': array.array('h', bytes(len(good) * 2)), 'silent right': silent_right, 'gap': gap,
                 'lost period': good[:60000] + good[61024:], 'noise': noise, 'swapped': tone(997, 440),
                 'quiet': tone(amplitude=1638), 'short': tone(length=1.5),
                 # exactly between two blocks (they count from frame 1, the first that is not zero): only the phase tells
                 'lost at a block edge': good[:2 * (1 + 4800 * 5)] + good[2 * (1 + 4800 * 5 + 512):]}
        for name, pcm in cases.items():
            with self.subTest(name):
                rc, out = self.verify(pcm)
                self.assertEqual(rc, 1, out)
        self.assertEqual(out.count(' 0 bad, 1 phase steps'), 2, out)
        self.assertEqual(self.verify(cases['gap'], '-g', '2')[0], 0)

    def test_verify_refuses_unfinished_files(self):
        self.verify(tone())
        whole = self.wav.read_bytes()
        for data in (whole[:-4], whole[:30], whole[:40] + bytes(4) + whole[44:], b'RIFX' + whole[4:]):
            self.wav.write_bytes(data)
            p = subprocess.run([self.tool, 'verify', '-l', '440', '-r', '997', '-s', '2', self.wav], capture_output=True)
            self.assertEqual(p.returncode, 2)

    # the guest script ---------------------------------------------------------------------------
    def guest(self, *args, fake='', prefs=None, sysctl='exit 1'):
        root = self.tmp / 'root'
        tools = self.tmp / 'bin'
        for d in (root / 'dev', root / 'run', root / 'Library/Preferences', tools):
            d.mkdir(parents=True, exist_ok=True)
        self.prefs = root / 'Library/Preferences/org.siliconforest.audio.plist'
        if prefs is not None:
            self.prefs.write_text(prefs)
        for name, body in (('coreaudiod', SERVER), ('sftone', TONE)):
            (tools / (name + '.py')).write_text(body)
            (tools / name).write_text('#!/bin/sh\necho $$ >> "$SFQC_ROOT/pids"\nexec "%s" -I "%s/%s.py" "$@"\n'
                                      % (sys.executable, tools, name))
        (tools / 'sfvolume').write_text('#!/bin/sh\necho "sfvolume: Speakers volume $2 muted 0"\n')
        (tools / 'sysctl').write_text('#!/bin/sh\n%s\n' % sysctl)
        # the script's one-second polls at four times the pace; its bounds shrink with them
        (tools / 'sleep').write_text('#!/bin/sh\n[ "$1" = 1 ] && set -- .25\nexec "%s" "$@"\n' % shutil.which('sleep'))
        shutil.copy(self.tool, tools / 'sfpcmcap')
        for f in tools.iterdir():
            f.chmod(0o755)
        env = dict(os.environ, SFQC_ROOT=str(root), SFQC_PATH='%s:%s' % (tools, os.environ['PATH']), FAKE=fake)
        p = subprocess.run(['sh', AUDIO / 'guest/qemu-sysaudio-capture.sh', *map(str, args)], env=env, text=True,
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=60)
        pids = root / 'pids'
        for pid in pids.read_text().split() if pids.exists() else ():
            self.assertFalse(Path('/proc', pid).exists(), 'left running: ' + p.stdout)
        left = list((root / 'tmp').iterdir()) if (root / 'tmp').exists() else []
        self.assertEqual(left, [], p.stdout)
        self.assertTrue(p.stdout.endswith('SFQC_END\n') or p.returncode == 2, p.stdout)
        self.assertEqual('SFQC_PASS' in p.stdout, p.returncode == 0 and '--' not in args, p.stdout)
        return p.returncode, p.stdout

    def test_check_passes_and_restores_the_settings(self):
        rc, out = self.guest('-o', self.wav, prefs='mine')
        self.assertEqual(rc, 0, out)
        self.assertEqual(out.count(' ok, '), 2, out)
        self.assertEqual(self.prefs.read_text(), 'mine')
        self.assertGreater(len(self.payload()), 3 * 192000 - 4096)

    def test_a_lost_period_fails_the_check(self):
        rc, out = self.guest(fake='drop')
        self.assertEqual(rc, 1, out)
        self.assertIn('the captured samples are not the tones', out)
        self.assertFalse(self.prefs.exists())

    def test_it_refuses_other_sound_and_a_second_server(self):
        rc, out = self.guest(sysctl='echo idle')
        self.assertEqual(rc, 1, out)
        self.assertIn('sound driver', out)
        rc, out = self.guest(fake='second')
        self.assertEqual(rc, 1, out)
        self.assertIn('not the only output device', out)
        rc, out = self.guest(fake='busy')
        self.assertEqual(rc, 1, out)
        self.assertIn('does not serve', out)
        (self.tmp / 'root/dev/sfspeaker').touch()
        rc, out = self.guest()
        self.assertEqual(rc, 1, out)
        self.assertIn('/dev/sfspeaker exists', out)

    def test_any_client_is_captured_but_not_judged(self):
        rc, out = self.guest('-o', self.wav, '--', 'sftone', '-n', 'x', '-c', 'l', '-f', '440', '-s', '1')
        self.assertEqual(rc, 0, out)
        self.assertIn('SFQC_CAPTURED', out)
        self.assertGreater(len(self.payload()), 190000)
        self.wav.unlink()
        rc, out = self.guest('-o', self.wav, '-t', '1', '--', 'sleep', '30')
        self.assertEqual(rc, 1, out)
        self.assertIn('SFQC_KILLED', out)


if __name__ == '__main__':
    unittest.main()
