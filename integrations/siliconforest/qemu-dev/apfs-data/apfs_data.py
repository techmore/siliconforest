#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 SiliconForest contributors
"""Opt-in test of APFS on a second, disposable virtual disk of the QEMU guest.

  prepare  make a new run directory: an APFS image file with a random container UUID, and a
           copy of a built system image with the guest check staged in it
  run      boot that copy in a new QEMU with the APFS file as second disk, run the guest check,
           then read its files back on the host
  verify   only the host's read-back

Works on regular files it made itself, without root, mounts or host block devices.
Exit status: 0 PASS, 1 FAIL, 2 could not run, 77 BLOCKED (the guest could not do the test).
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import stat
import struct
import subprocess
import sys
import uuid

HERE = Path(__file__).resolve().parent
QEMU_DEV = HERE.parent
GUEST_PATH = '/usr/libexec/sf-apfs-data-check'
BLOCK = 4096
MARKER_BYTES = 1 << 20
STAGES = ('setup', 'identify', 'mount', 'create', 'write', 'read', 'unmount', 'remount', 'rewrite', 'final-unmount')
PASS, FAIL, ERROR, BLOCKED = 0, 1, 2, 77


class Refused(Exception):
    """The run cannot start or continue safely."""


def sha(data):
    return hashlib.sha256(data).hexdigest()


def marker(nonce):
    """What the guest's `yes LINE | head -c MARKER_BYTES` writes."""
    line = b'SFAPFS marker %s\n' % nonce.encode()
    return (line * (MARKER_BYTES // len(line) + 1))[:MARKER_BYTES]


def identity(block):
    """(uuid, blocks, hash) of a container's first block. The hash covers what stays the same
    for the container's life: magic, block size, block count and UUID."""
    magic, size, blocks = struct.unpack_from('<4sIQ', block, 32)
    if magic != b'NXSB' or size != BLOCK:
        raise Refused('not an APFS container with %d-byte blocks' % BLOCK)
    return str(uuid.UUID(bytes=block[72:88])), blocks, sha(block[32:48] + block[72:88])


def plain_path(path):
    """QEMU, debugfs and apfsrw give commas, blanks, quotes, ? and @ in a path a meaning."""
    path = Path(path).resolve()
    if not re.fullmatch(r'[A-Za-z0-9_./+-]+', str(path)):
        raise Refused('unsupported character in path %s' % path)
    return path


def check_disk(out, manifest):
    """The data disk is still the regular file `prepare` made. Everything that opens it for
    writing (QEMU included) comes after this."""
    path = out / 'data.img'
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    except OSError as error:
        raise Refused('cannot open %s: %s' % (path, error.strerror)) from error
    with os.fdopen(fd, 'rb') as f:
        st = os.fstat(f.fileno())
        if not stat.S_ISREG(st.st_mode):
            raise Refused('%s is not a regular file' % path)
        if st.st_uid != os.geteuid() or st.st_nlink != 1:
            raise Refused('%s is not this user\'s own, singly linked file' % path)
        if [st.st_dev, st.st_ino, st.st_size] != manifest['data_file']:
            raise Refused('%s is not the file this run made' % path)
        found = identity(f.read(BLOCK))
    if found != (manifest['container_uuid'], manifest['data_file'][2] // BLOCK, manifest['ident']):
        raise Refused('%s does not hold this run\'s container' % path)
    return path


def command(argv, **kw):
    try:
        r = subprocess.run([str(a) for a in argv], capture_output=True, **kw)
    except OSError as error:
        raise Refused('cannot run %s: %s' % (argv[0], error.strerror)) from error
    if r.returncode:
        raise Refused('%s failed (%d): %s' % (Path(argv[0]).name, r.returncode,
                                             (r.stderr + r.stdout).decode(errors='replace').strip()[-500:]))
    return r.stdout


def find_tools(directory):
    tools = {}
    for name in ('mkapfs', 'apfsrw'):
        found = shutil.which(name, path=str(Path(directory).resolve()) if directory else None)
        if not found:
            raise Refused('no %s in %s; build the host tools with `nix build .#apfs-tools` and pass '
                          '--apfs-tools <result>/bin' % (name, directory or 'PATH'))
        tools[name] = found
    return tools


def render(values):
    """The guest script for one disk. Values go into single quotes."""
    text = (HERE / 'sf-apfs-data-check.in').read_text()
    for name, value in values.items():
        if not re.fullmatch(r'[A-Za-z0-9_./:-]+', str(value)):
            raise Refused('unusable value for %s' % name)
        text = text.replace('@%s@' % name, str(value))
    if re.search(r'@[A-Z_]+@', text):
        raise Refused('the guest script has unfilled values')
    return text


def make_data_disk(out, tools, size_mib, nonce):
    """A new bare APFS container in out/data.img with one volume holding only /host-token."""
    path = out / 'data.img'
    fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    with os.fdopen(fd, 'wb') as f:
        f.truncate(size_mib << 20)
        st = os.fstat(f.fileno())
    container = str(uuid.uuid4())
    command([tools['mkapfs'], '-L', 'SFDATA-' + nonce[:8], '-U', container, path])
    with open(path, 'rb') as f:
        found, _, ident = identity(f.read(BLOCK))
    token = b'SFAPFS host token %s\n' % secrets.token_hex(16).encode()
    manifest = dict(nonce=nonce, container_uuid=container, ident=ident, token_sha=sha(token),
                    marker_sha=sha(marker(nonce)), data_file=[st.st_dev, st.st_ino, st.st_size])
    check_disk(out, manifest)
    command([tools['apfsrw'], 'write', path, '/host-token'], input=token)
    if command([tools['apfsrw'], 'cat', path, '/host-token']) != token:
        raise Refused('the host token does not read back')
    check_disk(out, manifest)
    return manifest


def guest_script(manifest, **overrides):
    values = dict(NONCE=manifest['nonce'], IDENT=manifest['ident'], TOKEN_SHA=manifest['token_sha'],
                  MARKER_SHA=manifest['marker_sha'], MARKER_BYTES=MARKER_BYTES, DEV='/dev',
                  WORK='/private/var/run/sf-apfs-data.' + manifest['nonce'], WAIT=60,
                  PATH='/bin:/usr/bin:/sbin:/usr/sbin')
    return render(dict(values, **overrides))


def stage(system, script):
    """Write the script into the copied system image's ext4 root with debugfs (no mount)."""
    sys.path.insert(0, str(QEMU_DEV))
    try:
        import qd_image
    finally:
        sys.path.pop(0)
    try:
        qd_image.write_root(system, {GUEST_PATH: (script, True)})
        if qd_image.read_root(system, GUEST_PATH) != script.read_bytes():
            raise Refused('the staged guest check does not read back')
    except (OSError, AssertionError, IndexError, struct.error, SystemExit, subprocess.CalledProcessError) as error:
        raise Refused('cannot stage the guest check in the system image copy: %s' % error) from error


def prepare(a):
    out = plain_path(a.out)
    image = plain_path(a.image)
    if not image.is_file():
        raise Refused('%s is not a regular file' % image)
    for name in ('debugfs', 'cp'):
        if not shutil.which(name):
            raise Refused('%s is not on PATH' % name)
    tools = find_tools(a.apfs_tools)
    try:
        out.mkdir(mode=0o700)
    except OSError as error:
        raise Refused('cannot make a new run directory %s: %s' % (out, error.strerror)) from error
    manifest = make_data_disk(out, tools, a.size_mib, secrets.token_hex(16))
    script = out / 'sf-apfs-data-check'
    script.write_text(guest_script(manifest))
    system = out / 'system.img'
    command(['cp', '--reflink=auto', '--sparse=auto', '--', image, system])
    os.chmod(system, 0o600)
    stage(system, script)
    (out / 'manifest.json').write_text(json.dumps(manifest, indent=1) + '\n')
    print('apfs-data: prepared %s (container %s)' % (out, manifest['container_uuid']))
    return PASS


def load(a):
    out = plain_path(a.out)
    try:
        return out, json.loads((out / 'manifest.json').read_text())
    except (OSError, ValueError) as error:
        raise Refused('%s has no complete `prepare` result: %s' % (out, error)) from error


def host_readback(out, manifest, tools):
    """[problems] of the guest's files, read from the disk file without mounting it."""
    path = check_disk(out, manifest)
    wanted = {'/host-token': manifest['token_sha'], '/guest/marker': manifest['marker_sha'],
              '/guest/after-remount': sha(b'SFAPFS remounted %s\n' % manifest['nonce'].encode())}
    problems = []
    for name, digest in wanted.items():
        try:
            if sha(command([tools['apfsrw'], 'cat', path, name])) != digest:
                problems.append('%s has other contents' % name)
        except Refused as error:
            problems.append('%s: %s' % (name, error))
    return problems


def guest_verdict(log, nonce):
    """(verdict, stages) from the serial log. Only a complete, ordered set of PASS lines after
    this run's own begin line, closed by its own PASS result, is a PASS."""
    text = log.decode(errors='replace')
    if re.search(r'panic\(', text):
        return 'FAIL', [['kernel', 'FAIL', 'panic on the console']]
    parts = re.split(r'SFAPFS begin %s\b' % nonce, text)
    if len(parts) < 2:
        return 'NOT_RUN', []
    if len(parts) > 2:
        return 'FAIL', [['begin', 'FAIL', 'the check ran more than once']]
    body = parts[1]
    stages = [list(m) for m in re.findall(r'SFAPFS stage (\S+) (PASS|FAIL|BLOCKED) ([^\r\n]*)', body)]
    results = re.findall(r'SFAPFS result (PASS|FAIL|BLOCKED) %s\b' % nonce, body)
    if len(results) != 1:
        return 'FAIL', stages
    if results[0] == 'PASS' and [s[:2] for s in stages] != [[s, 'PASS'] for s in STAGES]:
        return 'FAIL', stages
    if results[0] == 'BLOCKED' and any(s[1] == 'FAIL' for s in stages):
        return 'FAIL', stages
    return results[0], stages


def runner_command(a, out, manifest):
    """qd_run.py's own machine plus one raw virtio disk. bootindex stays with the system disk."""
    nonce = manifest['nonce']
    argv = [str(a.runner)] if a.runner else [sys.executable, '-I', str(QEMU_DEV / 'qd_run.py')]
    return argv + [
        '--image', str(out / 'system.img'), '--out', str(out / 'vm'), '--command', 'sh ' + GUEST_PATH,
        '--begin', 'SFAPFS begin ' + nonce, '--up', 'SFAPFS begin ' + nonce,
        '--end', 'SFAPFS result [A-Z]+ ' + nonce, '--passed', 'SFAPFS result PASS ' + nonce,
        '--shot-every', '0', '--timeout', str(a.timeout), '--accel', a.accel,
        '--qemu-arg=-drive',
        '--qemu-arg=if=none,id=sfapfsdata,file=%s,format=raw,cache=writeback' % (out / 'data.img'),
        '--qemu-arg=-device', '--qemu-arg=virtio-blk-pci,drive=sfapfsdata']


def run(a):
    out, manifest = load(a)
    if not a.boot_disposable_vm:
        raise Refused('this boots a virtual machine; ask for it with --boot-disposable-vm')
    tools = find_tools(a.apfs_tools)
    check_disk(out, manifest)
    try:
        (out / 'vm').mkdir(mode=0o700)          # one boot per disk, so the evidence has one source
    except OSError as error:
        raise Refused('%s was already run; prepare a new directory' % out) from error
    # No live ramfb dumps or final picture: they can hang QEMU, and this test needs none.
    r = subprocess.run(runner_command(a, out, manifest), env=dict(os.environ, QD_NO_SHOTS='1'))
    serial = out / 'vm/serial.log'
    verdict, stages = guest_verdict(serial.read_bytes() if serial.exists() else b'', manifest['nonce'])
    return report(out, manifest, tools, verdict, stages, r.returncode)


def report(out, manifest, tools, verdict, stages, runner_status=None):
    problems = []
    if verdict == 'PASS':
        try:
            problems = host_readback(out, manifest, tools)
        except Refused as error:
            problems = [str(error)]
    status = 'FAIL' if problems else verdict
    result = dict(status=status, guest=verdict, stages=stages, runner_status=runner_status,
                  host_readback='PASS' if verdict == 'PASS' and not problems else problems or 'NOT_RUN')
    (out / 'result.json').write_text(json.dumps(result, indent=1) + '\n')
    for name, state, detail in stages:
        print('apfs-data: %-14s %-8s %s' % (name, state, detail))
    for problem in problems:
        print('apfs-data: host read-back: ' + problem)
    print('apfs-data: %s (%s)' % (status, out / 'result.json'))
    return {'PASS': PASS, 'FAIL': FAIL, 'BLOCKED': BLOCKED, 'NOT_RUN': ERROR}[status]


def verify(a):
    out, manifest = load(a)
    problems = host_readback(out, manifest, find_tools(a.apfs_tools))
    for problem in problems:
        print('apfs-data: ' + problem)
    print('apfs-data: host read-back %s' % ('FAIL' if problems else 'PASS'))
    return FAIL if problems else PASS


def size(text):
    value = int(text)
    if not 16 <= value <= 1024:
        raise argparse.ArgumentTypeError('16 to 1024 MiB')
    return value


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest='action', required=True)
    for name, function in (('prepare', prepare), ('run', run), ('verify', verify)):
        s = sub.add_parser(name)
        s.set_defaults(function=function)
        s.add_argument('--out', type=Path, required=True, help='run directory; `prepare` makes it')
        s.add_argument('--apfs-tools', type=Path, help='directory with mkapfs and apfsrw (default: PATH)')
        if name == 'prepare':
            s.add_argument('--image', type=Path, required=True, help='built system image; copied, never written')
            s.add_argument('--size-mib', type=size, default=64)
        if name == 'run':
            s.add_argument('--boot-disposable-vm', action='store_true', help='required: really start QEMU')
            s.add_argument('--runner', type=Path, help='siliconforest-qemu wrapper (default: qd_run.py and QD_AAVMF)')
            s.add_argument('--accel', choices=('tcg', 'kvm'), default='tcg')
            s.add_argument('--timeout', type=int, default=1800)
    a = p.parse_args(argv)
    try:
        if os.geteuid() == 0:
            raise Refused('do not run this as root')
        return a.function(a)
    except Refused as error:
        print('apfs-data: ' + str(error), file=sys.stderr)
        return ERROR


if __name__ == '__main__':
    sys.exit(main())
