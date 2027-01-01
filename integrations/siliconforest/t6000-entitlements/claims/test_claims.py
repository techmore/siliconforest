#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Read the original launchd on stdin. No filesystem mounts or device access."""
import ctypes as c
import hashlib
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
DIGEST = '819145c7bebfcb5c3890c04a95136c7e784a43a10faae9a47119bebb5efc3004'
INVALID, UNSUPPORTED, ABSENT = range(3)


def main():
    binary = sys.stdin.buffer.read(971477)
    if hashlib.sha256(binary).hexdigest() != DIGEST:
        raise ValueError('Expected the lab virt-minimal ARM64 launchd')
    ncmds, sizeofcmds = struct.unpack_from('<II', binary, 16)
    pos, signatures = 32, []
    for _ in range(ncmds):
        cmd, size = struct.unpack_from('<II', binary, pos)
        if cmd == 0x1d:
            signatures.append(struct.unpack_from('<II', binary, pos + 8))
        pos += size
    assert pos == 32 + sizeofcmds and len(signatures) == 1
    offset, length = signatures[0]
    blob = binary[offset:]
    assert (offset, length) == (963808, 7668) and len(blob) == length
    with tempfile.TemporaryDirectory() as tmp:
        lib = Path(tmp) / 'claims.so'
        subprocess.run([os.getenv('CC', 'cc'), '-std=c11', '-Wall', '-Wextra', '-Werror',
                        '-O2', '-shared', '-fPIC', HERE / 'claims.c', '-o', lib], check=True)
        inspect = c.CDLL(str(lib)).sf_inspect_claims
        inspect.argtypes = (c.c_void_p, c.c_size_t, c.c_uint64)
        inspect.restype = c.c_int
        assert inspect(blob, length, offset) == ABSENT
        assert inspect(None, length, offset) == INVALID
        assert inspect(blob, length, offset + 1) == INVALID
        assert inspect(blob, length, (1 << 64) - 1) == INVALID
        aligned = c.create_string_buffer(b'!' + blob)
        assert inspect(c.byref(aligned, 1), length, offset) == ABSENT
        for end in range(length):
            assert inspect(blob, end, offset) == INVALID
        for field, value in [(0, 0), (4, 3), (8, 0), (8, 0xffffffff), (16, 0xffffffff),
                             (20, 0), (24, length), (36, 0xffffffff), (40, 0),
                             (48, 0xffffffff), (52, 0), (112, 0)]:
            changed = bytearray(blob)
            struct.pack_into('>I', changed, field, value)
            assert inspect(bytes(changed), length, offset) == INVALID, field
        for field, value in [(8, 2), (12, 5), (12, 7), (28, 0x20500), (44, 5), (44, 7),
                             (56, 0), (64, 20)]:
            changed = bytearray(blob)
            struct.pack_into('>I', changed, field, value)
            assert inspect(bytes(changed), length, offset) == UNSUPPORTED, field
    print('launchd: no embedded entitlement slots; all 7668 truncations and mutation cases rejected')


if __name__ == '__main__':
    main()
