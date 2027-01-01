#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Receive one QEMU guest's sound on loopback and count it, keep it as WAVE, or play it with PipeWire.

The stream is the media lab bridge's: raw signed 16-bit little-endian stereo at 48000 Hz over TCP.
Nothing is ever sent to the guest. Nothing is audible without --sink pipewire.
Exit status: 0 sound arrived, 1 error, 2 usage, 3 nothing arrived, 4 the stream ended inside a frame."""
import argparse
import fcntl
import math
import os
from pathlib import Path
import select
import shutil
import signal
import socket
import struct
import subprocess
import sys
import time

RATE, FRAME = 48000, 4
SECOND = RATE * FRAME
CHUNK = 4096                   # at most PIPE_BUF: a write to the player is whole or not at all
PREFILL = SECOND // 10         # queued before sound starts, and again after a gap
MAX_QUEUE = SECOND // 2        # a guest that runs ahead loses its oldest sound, not our latency
PIPE = 32768                   # the default pipe holds over a second on 16 KiB pages


def say(text):
    print('sf-audio-playback: ' + text, flush=True)


def wave_header(size):
    """The header sfpcmcap writes, so that `sfpcmcap verify` reads these files too."""
    return struct.pack('<4sI8sIHHIIHH4sI', b'RIFF', 36 + size, b'WAVEfmt ', 16, 1, 2, RATE, SECOND,
                       FRAME, 16, b'data', size)


def peer_programs(conn):
    """Names of this user's programs that hold the other end of a loopback connection."""
    def address(pair):
        return '%08X:%04X' % (int.from_bytes(socket.inet_aton(pair[0]), sys.byteorder), pair[1])
    ends = [address(conn.getpeername()), address(conn.getsockname())]
    rows = (line.split() for line in Path('/proc/net/tcp').read_text().splitlines()[1:])
    inode = next((row[9] for row in rows if row[1:3] == ends), '0')
    names = set()
    if inode != '0':
        for fd in Path('/proc').glob('[0-9]*/fd/*'):
            try:
                if os.readlink(fd) == 'socket:[%s]' % inode:
                    names.add(os.path.basename(os.readlink(fd.parents[1] / 'exe')))
            except OSError:    # gone, or another user's
                pass
    return names


class Null:
    fd = None

    def write(self, data):
        pass

    def close(self, drained):
        pass


class Wave(Null):
    def __init__(self, path):
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        self.file, self.size = open(fd, 'wb'), 0
        self.file.write(wave_header(0))       # no data until the end: an interrupted file is not a capture

    def write(self, data):
        self.file.write(data)
        self.size += len(data)

    def close(self, drained):
        with self.file:
            self.file.seek(0)
            self.file.write(wave_header(self.size))


class PipeWire(Null):
    def __init__(self, volume):
        # A session, so that Ctrl-C reaches only us. The properties keep WirePlumber from saving or
        # restoring a level or target for this stream.
        self.player = subprocess.Popen(
            ['pw-cat', '--playback', '--raw', '--format', 's16', '--rate', str(RATE), '--channels', '2',
             '--latency', '50ms', '--volume', '%.3f' % volume, '--properties',
             '{ node.name = siliconforest-qemu state.restore-props = false state.restore-target = false }', '-'],
            stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, bufsize=0, start_new_session=True)
        self.fd = self.player.stdin.fileno()
        fcntl.fcntl(self.fd, fcntl.F_SETPIPE_SZ, PIPE)
        os.set_blocking(self.fd, False)

    def write(self, data):
        os.write(self.fd, data)

    def close(self, drained):
        self.player.stdin.close()
        if not drained:
            self.player.terminate()
        try:
            status = self.player.wait(5)
        except subprocess.TimeoutExpired:
            self.player.kill()
            self.player.wait()
            raise OSError('pw-cat did not end and was killed')
        if drained and status:
            raise OSError('pw-cat failed (%d)' % status)


class Receiver:
    def __init__(self, open_sink, peer, seconds):
        self.open_sink, self.peer = open_sink, peer
        self.limit, self.end = seconds * SECOND, time.monotonic() + seconds
        self.stopped = False
        self.queue = bytearray()              # always starts at a frame
        self.total = self.dropped = self.silence = 0

    def stop(self, *_):
        self.stopped = True

    def running(self):
        return not self.stopped and time.monotonic() < self.end

    def accept(self, listener):
        while self.running():
            if select.select([listener], [], [], .2)[0]:
                conn, _ = listener.accept()
                names = peer_programs(conn)
                if any(name.lstrip('.').startswith(self.peer) for name in names):
                    return conn
                conn.close()
                say('refused a connection from %s' % (', '.join(sorted(names)) or 'an unknown program'))
        return None

    def take(self, size):
        size = min(size, len(self.queue)) // FRAME * FRAME    # never part of a frame
        data = bytes(self.queue[:size])
        del self.queue[:size]
        return data

    def receive(self, conn):
        """Move sound until the guest closes, a limit or a signal. Return whether the guest closed."""
        sink, live, filling, drained = None, True, True, False
        try:
            while self.running() and self.total < self.limit:
                paced = sink is not None and sink.fd is not None
                if not live and (not paced or len(self.queue) < FRAME):
                    drained = True
                    break
                ready, room, _ = select.select([conn] if live else [], [sink.fd] if paced else [], [], .2)
                if ready:
                    data = conn.recv(min(65536, self.limit - self.total))
                    live = bool(data)
                    self.total += len(data)
                    self.queue += data
                    if sink is None and len(self.queue) >= FRAME:
                        sink = self.open_sink()       # not before the guest plays something
                        paced = sink.fd is not None
                if sink is not None and not paced:
                    sink.write(self.take(len(self.queue)))
                    continue
                if len(self.queue) > MAX_QUEUE:
                    self.dropped += len(self.take(len(self.queue) - PREFILL))
                if room:
                    filling = live and (filling and len(self.queue) < PREFILL or len(self.queue) < CHUNK)
                    data = b'' if filling else self.take(CHUNK)
                    # The player's clock asks for sound all the time, so a gap is silence, not a stall.
                    self.silence += CHUNK - len(data)
                    sink.write(data.ljust(CHUNK, b'\0'))
        finally:
            if sink is not None:
                sink.close(drained)
        return not live


def number(low, high, kind=int):
    def parse(text):
        value = kind(text)
        if not (math.isfinite(value) and low <= value <= high):
            raise argparse.ArgumentTypeError('%s is not in %s..%s' % (text, low, high))
        return value
    return parse


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--sink', choices=('null', 'file', 'pipewire'), default='null',
                        help='null (default) counts, file needs --output, pipewire is audible')
    parser.add_argument('--output', type=Path, help='new WAVE file for --sink file')
    parser.add_argument('--volume', type=number(0, 1, float), default=.25,
                        help='PipeWire stream level, 0..1 (default 0.25)')
    parser.add_argument('--port', type=number(0, 65535), default=8108, help='on 127.0.0.1 (default 8108; 0: any)')
    parser.add_argument('--seconds', type=number(1, 3600), default=600,
                        help='end of the whole run, 1..3600 (default 600)')
    parser.add_argument('--peer', default='qemu-system-',
                        help='start of the name of the program that may connect (default qemu-system-)')
    args = parser.parse_args()
    if (args.sink == 'file') != (args.output is not None):
        parser.error('--output goes with --sink file')
    if not args.peer:
        parser.error('--peer must not be empty')
    if args.sink == 'pipewire' and not shutil.which('pw-cat'):
        say('pw-cat is not installed')
        return 1
    open_sink = {'null': Null, 'file': lambda: Wave(args.output), 'pipewire': lambda: PipeWire(args.volume)}[args.sink]
    receiver = Receiver(open_sink, args.peer, args.seconds)
    signal.signal(signal.SIGINT, receiver.stop)
    signal.signal(signal.SIGTERM, receiver.stop)
    closed = False
    try:
        with socket.create_server(('127.0.0.1', args.port)) as listener:
            say('listening on 127.0.0.1:%d, sink %s' % (listener.getsockname()[1], args.sink))
            conn = receiver.accept(listener)
        if conn:                              # one guest a run; the port is closed by now
            say('guest connected')
            with conn:
                closed = receiver.receive(conn)
    except OSError as error:
        say('error: %s' % error)
        return 1
    finally:
        say('%d bytes arrived, %d frames dropped, %d frames of silence added'
            % (receiver.total, receiver.dropped // FRAME, receiver.silence // FRAME))
    if receiver.total == 0:
        return 3
    return 4 if closed and receiver.total % FRAME else 0


if __name__ == '__main__':
    sys.exit(main())
