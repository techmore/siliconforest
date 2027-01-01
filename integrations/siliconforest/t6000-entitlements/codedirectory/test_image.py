# SPDX-License-Identifier: MIT
"""Exercise actual compact image bytes without running guest code."""
import ctypes as c
import hashlib
from pathlib import Path
import subprocess
import sys
import tempfile

# Regression fixture only. This checksum does not authenticate the image.
PIN = bytes.fromhex('21306ab4e9d9bf7da8ee17cdd9b43208a9d14f6a1b94dc5ad447b912b32f85bc')
SHA = c.CFUNCTYPE(c.c_int, c.c_void_p, c.c_size_t, c.c_void_p)
sizes = []


@SHA
def digest(data, size, out):
    sizes.append(size)
    c.memmove(out, hashlib.sha256(c.string_at(data, size)).digest(), 32)
    return 0


def main(image):
    data = subprocess.check_output(['debugfs', '-R', 'cat /sbin/launchd', image])
    with tempfile.TemporaryDirectory() as tmp:
        library = Path(tmp) / 'check.so'
        subprocess.run(['clang', '-shared', '-fPIC', '-Wall', '-Werror',
                        Path(__file__).resolve().parents[1] / 'claims/claims.c',
                        Path(__file__).with_name('launchd_cd.c'), '-o', library], check=True)
        check = c.CDLL(str(library)).sf_launchd_integrity
        check.argtypes = [c.c_char_p, c.c_size_t, c.c_char_p, SHA]
        check.restype = c.c_int

        def expect(result, blob=data, pin=PIN, sha=digest):
            actual = check(blob, len(blob), pin, sha)
            if actual != result:
                raise AssertionError((result, actual))

        expect(4)
        if sizes != [7648] + [4096]*235 + [1248]:
            raise AssertionError(sizes[-3:])
        expect(0, pin=None)
        expect(1, sha=SHA(lambda *args: 1))
        expect(2, pin=bytes(32))
        for ix in (0, 16, 20, 36, 2144, 2148, 963808, 963816, 963844, 963852, 963864):
            expect(0, data[:ix] + bytes([data[ix] ^ 1]) + data[ix+1:])
        expect(0, data[:-1])
        expect(0, data+b'x')
        for ix in (4095, 4096, 963807):
            expect(3, data[:ix] + bytes([data[ix] ^ 1]) + data[ix+1:])
        # Changing the code AND its embedded hash must still fail the separate pin.
        forged = bytearray(data)
        forged[4096] ^= 1
        start = 963808 + 20 + 96 + 32
        forged[start:start+32] = hashlib.sha256(forged[4096:8192]).digest()
        expect(2, bytes(forged))
        print('PASS compact launchd integrity only, 236 pages, negative checks passed')


if __name__ == '__main__':
    main(sys.argv[1])
