# SPDX-License-Identifier: MIT
"""The host end of QEMU guest sound: real loopback connections and files, synthetic samples and a
stand-in for pw-cat. No guest, no PipeWire, no sound device."""
import os
from pathlib import Path
import re
import signal
import socket
import struct
import subprocess
import sys
import tempfile
import time
import unittest
import wave

TOOL = Path(__file__).resolve().parents[1] / 'integrations/siliconforest/qemu-dev/audio-playback/sf_audio_playback.py'
SELF = os.path.basename(os.path.realpath(sys.executable))
SECOND = 192000

# Reads at the pace of 48 kHz stereo, as a sound clock would, and keeps what it read.
PLAYER = r'''
import os, pathlib, sys, time
run = pathlib.Path(os.environ['FAKE_RUN'])
(run / 'args').write_text('\n'.join(sys.argv[1:])); (run / 'pid').write_text(str(os.getpid()))
if os.environ.get('FAKE') == 'fail': sys.exit(1)
due = time.monotonic()
with open(run / 'played', 'wb', buffering=0) as out:
    while data := os.read(0, 1920):
        out.write(data); due += len(data) / 192000; time.sleep(max(0, due - time.monotonic()))
'''


def samples(frames, start=1):
    """Frames that differ from each other and from silence."""
    return b''.join(struct.pack('<hh', 1 + (start + i) % 30000, -1 - (start + i) % 30000) for i in range(frames))


@unittest.skipUnless(sys.platform == 'linux', 'needs Linux')
class QemuAudioPlayback(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.wav = self.tmp / 'out.wav'
        player = self.tmp / 'pw-cat'
        (self.tmp / 'player.py').write_text(PLAYER)
        player.write_text('#!/bin/sh\nexec "%s" -I "%s/player.py" "$@"\n' % (sys.executable, self.tmp))
        player.chmod(0o755)

    def start(self, *args, peer=SELF, fake=''):
        # Only the stand-in can be found, and no PipeWire socket.
        env = dict(PATH='%s:/bin' % self.tmp, FAKE_RUN=str(self.tmp), FAKE=fake, XDG_RUNTIME_DIR=str(self.tmp))
        p = subprocess.Popen([sys.executable, '-B', TOOL, '--port', '0', '--peer', peer, *map(str, args)], env=env,
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        self.addCleanup(lambda: (p.poll() is None and p.kill(), p.communicate()))
        found = re.search(r'listening on 127\.0\.0\.1:(\d+)', p.stdout.readline())
        self.assertTrue(found)
        return p, int(found[1])

    def connect(self, port, p=None):
        s = socket.create_connection(('127.0.0.1', port), 10)
        self.addCleanup(s.close)
        if p:                  # who connected can only be seen while the connection is there
            self.assertIn('guest connected', p.stdout.readline())
        return s

    def end(self, p, status):
        out = p.communicate(timeout=10)[0]
        self.assertEqual(p.returncode, status, out)
        return out

    def wait(self, test):
        give_up = time.monotonic() + 10
        while not test():
            self.assertLess(time.monotonic(), give_up)
            time.sleep(.01)

    def counts(self, out):
        return [int(n) for n in re.search(r'(\d+) bytes arrived, (\d+) frames dropped, (\d+) frames of', out).groups()]

    def payload(self):
        with wave.open(str(self.wav)) as w:
            self.assertEqual(w.getparams()[:3], (2, 2, 48000))
            return w.readframes(w.getnframes())

    def test_file_has_every_sample_whatever_the_packets(self):
        p, port = self.start('--sink', 'file', '--output', self.wav)
        data, s, at = samples(50000), self.connect(port, p), 0
        s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        for size in [1, 2, 3, 5, 4095] * 5 + [len(data)]:
            s.sendall(data[at:at + size])
            at += size
        s.close()
        self.assertEqual(self.counts(self.end(p, 0)), [len(data), 0, 0])
        self.assertEqual(self.payload(), data)
        self.assertEqual(self.wav.stat().st_mode & 0o777, 0o600)

    def test_default_keeps_and_plays_nothing(self):
        p, port = self.start()
        with self.connect(port, p) as s:
            s.sendall(samples(1000))
        self.end(p, 0)
        self.assertEqual({f.name for f in self.tmp.iterdir()}, {'pw-cat', 'player.py'})

    def test_nothing_and_a_broken_frame_are_not_success(self):
        p, port = self.start()
        self.connect(port, p).close()
        self.end(p, 3)
        p, port = self.start('--sink', 'file', '--output', self.wav)
        with self.connect(port, p) as s:
            s.sendall(samples(10) + b'x')
        self.end(p, 4)
        self.assertEqual(self.payload(), samples(10))

    def test_other_programs_are_refused_and_do_not_end_the_run(self):
        p, port = self.start('--sink', 'pipewire', peer='qemu-system-')
        for _ in range(2):
            s = self.connect(port)
            s.settimeout(10)
            self.assertEqual(s.recv(1), b'')
        p.send_signal(signal.SIGTERM)
        out = self.end(p, 3)
        self.assertEqual(out.count('refused a connection from ' + SELF), 2, out)
        self.assertFalse((self.tmp / 'args').exists())

    def test_one_guest_and_nothing_is_sent_to_it(self):
        p, port = self.start()
        s = self.connect(port, p)
        with self.assertRaises(OSError):
            socket.create_connection(('127.0.0.1', port), 5)
        s.sendall(samples(10))
        s.shutdown(socket.SHUT_WR)
        s.settimeout(10)
        self.assertEqual(s.recv(1), b'')
        self.end(p, 0)

    def test_an_existing_file_or_link_is_not_touched(self):
        self.wav.write_text('mine')
        link = self.tmp / 'link'
        link.symlink_to(self.tmp / 'elsewhere')
        for path in (self.wav, link):
            p, port = self.start('--sink', 'file', '--output', path)
            self.connect(port, p).sendall(samples(10))
            self.end(p, 1)
        self.assertEqual(self.wav.read_text(), 'mine')
        self.assertFalse((self.tmp / 'elsewhere').exists())

    def test_time_and_size_limits(self):
        p, port = self.start('--seconds', '1')
        self.end(p, 3)
        p, port = self.start('--sink', 'file', '--output', self.wav, '--seconds', '1')
        try:
            self.connect(port, p).sendall(samples(48000) * 4)
        except OSError:        # it stops reading at the limit
            pass
        self.assertLessEqual(self.counts(self.end(p, 0))[0], SECOND)
        self.assertLessEqual(len(self.payload()), SECOND)

    def test_usage(self):
        for args in (['--sink', 'file'], ['--output', self.wav], ['--seconds', '0'], ['--seconds', '3601'],
                     ['--volume', '1.1'], ['--volume', 'nan'], ['--sink', 'alsa'], ['--peer', '']):
            p = subprocess.run([sys.executable, '-B', TOOL, *args], capture_output=True, timeout=20)
            self.assertEqual(p.returncode, 2, args)

    def test_player_gets_the_sound_in_order_with_silence_in_a_gap(self):
        p, port = self.start('--sink', 'pipewire')
        first, second = samples(14400), samples(14400, 15000)
        s = self.connect(port, p)
        self.assertFalse((self.tmp / 'args').exists())
        s.sendall(first)
        time.sleep(.8)
        s.sendall(second)
        s.close()
        total, dropped, silence = self.counts(self.end(p, 0))
        self.assertEqual((total, dropped), (len(first + second), 0))
        played = (self.tmp / 'played').read_bytes()
        self.assertEqual(len(played), total + 4 * silence)
        frames = [played[i:i + 4] for i in range(0, len(played), 4)]
        self.assertEqual(b''.join(f for f in frames if f != bytes(4)), first + second)
        self.assertGreater(silence, 4800)
        args = (self.tmp / 'args').read_text().split('\n')
        self.assertEqual(args[0], '--playback')
        self.assertEqual(args[args.index('--volume') + 1], '0.250')
        self.assertFalse({'-r', '--record', '--target', '--remote'} & set(args))

    def test_a_guest_that_runs_ahead_loses_sound_but_adds_no_delay(self):
        p, port = self.start('--sink', 'pipewire')
        data = samples(48000 * 5)
        began = time.monotonic()
        with self.connect(port, p) as s:
            s.sendall(data)
        total, dropped, silence = self.counts(self.end(p, 0))
        self.assertLess(time.monotonic() - began, 3)
        self.assertEqual(total, len(data))
        self.assertGreater(dropped, 48000 * 3)
        played = (self.tmp / 'played').read_bytes()
        self.assertEqual(len(played), total - 4 * dropped + 4 * silence)
        for i in range(0, len(played), 4):     # the channels never change places
            left, right = struct.unpack_from('<hh', played, i)
            self.assertEqual(left, -right)

    def test_stop_ends_the_player(self):
        p, port = self.start('--sink', 'pipewire')
        self.connect(port, p).sendall(samples(9600))
        self.wait(lambda: (self.tmp / 'played').exists())
        p.send_signal(signal.SIGINT)
        self.end(p, 0)
        self.assertFalse(Path('/proc', (self.tmp / 'pid').read_text()).exists())

    def test_a_missing_or_failing_player_is_an_error(self):
        p, port = self.start('--sink', 'pipewire', fake='fail')
        s = self.connect(port, p)
        s.sendall(samples(9600))
        self.assertIn('error: ', self.end(p, 1))
        (self.tmp / 'pw-cat').unlink()
        p = subprocess.run([sys.executable, '-B', TOOL, '--sink', 'pipewire'], env={'PATH': str(self.tmp)},
                           capture_output=True, text=True, timeout=20)
        self.assertEqual(p.returncode, 1)
        self.assertIn('pw-cat is not installed', p.stdout)


if __name__ == '__main__':
    unittest.main()
