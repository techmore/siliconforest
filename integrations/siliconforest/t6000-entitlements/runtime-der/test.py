# SPDX-License-Identifier: MIT
"""Offline test. Only the temporary output has claims. Never execute it."""
import hashlib
import os
from pathlib import Path
import plistlib
import struct
import subprocess
import sys
import tempfile

here = Path(__file__).resolve().parent
xnu = (Path(os.environ['XNU']) / 'bsd/kern/ubc_subr.c').read_text()
launchd = Path(sys.argv[1]).resolve()
assert hashlib.sha256(launchd.read_bytes()).hexdigest() == (
    '819145c7bebfcb5c3890c04a95136c7e784a43a10faae9a47119bebb5efc3004')


def body(name):
    start = xnu.index('\n' + name + '(')
    return xnu[start:xnu.index('\n}', start) + 2]


with tempfile.TemporaryDirectory() as tmp:
    d = Path(tmp)
    (d / 'xnu.inc').write_text('static const uint8_t *' + body('find_special_slot') +
        '\nstatic uint8_t cshash_zero[CS_HASH_MAX_SIZE];\nstatic int' +
        body('csblob_get_der_entitlements') + '\n')
    subprocess.run([os.getenv('CC', 'cc'), '-std=c11', '-Wall', '-Wextra', '-Werror',
                    '-Wno-deprecated-declarations', '-fsanitize=address,undefined',
                    '-fno-sanitize-recover=all', '-I', tmp, here / 'test.c', '-lcrypto',
                    '-o', d / 'test'], check=True)
    (d / 'test.plist').write_bytes(plistlib.dumps({'a': True, 'blocked': False, 'name': 'lab'}))
    subprocess.run(['rcodesign', 'sign', '--entitlements-xml-path', d / 'test.plist',
                    launchd, d / 'sample'], check=True)
    data = (d / 'sample').read_bytes()
    pos = 32
    signatures = []
    for _ in range(struct.unpack_from('<I', data, 16)[0]):
        cmd, size = struct.unpack_from('<II', data, pos)
        if cmd == 0x1d:
            signatures.append(struct.unpack_from('<II', data, pos + 8))
        pos += size
    [(offset, size)] = signatures
    sig = data[offset:offset + size]
    magic, length, count = struct.unpack_from('>III', sig)
    assert magic == 0xfade0cc0 and length <= len(sig)
    slots = {}
    for i in range(count):
        kind, start = struct.unpack_from('>II', sig, 12 + 8*i)
        end = start + struct.unpack_from('>I', sig, start + 4)[0]
        assert kind not in slots and end <= length
        slots[kind] = sig[start:end]
    assert len(slots[7]) == 50 and slots[0][96:128] == hashlib.sha256(slots[7]).digest()
    subprocess.run([d / 'test'], input=slots[0][:320] + slots[7], check=True)
