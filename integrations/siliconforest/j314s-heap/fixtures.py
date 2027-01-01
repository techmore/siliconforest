# SPDX-License-Identifier: MIT
"""Small signed payloads for the build. The signing key is made here and never written out."""
import os
from pathlib import Path
import random
import struct
import sys
import zlib

aura, b1, out = map(Path, sys.argv[1:])
sys.path[:0] = [str(aura / 'tools'), str(b1)]
import pdsf_pack as pack
import secboot_sign as sign

MIB = 1 << 20
BOOTARGS = 'rd=md0 cpus=10 sfcpuheld=1'


def fileset(size, seed=0):
    """A valid collection of `size` bytes: text, data with a zero-filled tail, and an entry."""
    base = 0xfffffe0007004000
    text = size - 0x8000

    def segment(name, vmaddr, vmsize, fileoff, filesize):
        return struct.pack('<II16s4Q4I', 0x19, 72, name, vmaddr, vmsize, fileoff, filesize, 0, 0, 0, 0)
    thread = struct.pack('<4I', 5, 16 + 34 * 8, 6, 68) + struct.pack('<34Q', *([0] * 32 + [base + 0x4010, 0]))
    cmds = (segment(b'__TEXT', base, text, 0x4000, text) +
            segment(b'__DATA', base + text, 0x40000, 0x4000 + text, 0x4000) + thread)
    header = struct.pack('<8I', 0xfeedfacf, 0x0100000c, 2, 0xc, 3, len(cmds), 0, 0)
    head = (header + cmds).ljust(0x4000, b'\0')
    block = random.Random(seed).randbytes(0x4000)
    return head + (block * (size // len(block)))[:size - len(head)]


def records(kernel, root, **options):
    cfg = pack.config_text(BOOTARGS, bootargs_revision=3, display=2, **options)
    return pack.records(cfg, kernel, root, level=1)


if __name__ == '__main__':
    seed = os.urandom(32)
    out.mkdir()
    (out / 'key.pub').write_bytes(sign.pubkey(seed))

    def write(name, data):
        (out / name).write_bytes(sign.make_record(seed, data, 7, sign.FORM_PAYLOADS)[0] + data)

    kernel = fileset(6 * MIB)
    root = random.Random(1).randbytes(3 * MIB) + bytes(5 * MIB)
    (out / 'kernel').write_bytes(kernel)
    (out / 'root').write_bytes(root)
    write('small', records(kernel, root))
    write('small-reserve-16', records(kernel, root, reserve_mb=16))
    # The header promises less than the collection inflates to.
    gz = zlib.compressobj(1, zlib.DEFLATED, 31)
    body = gz.compress(kernel) + gz.flush()
    config = pack.record(pack.CONFIG, pack.config_text(BOOTARGS, bootargs_revision=3, display=2))
    write('understated', config + pack.record(pack.KERNEL, body, MIB, pack.F_GZIP) +
          pack.record(pack.RAMDISK, root) + pack.record(pack.END))
    # A header that asks for almost 4 GiB of heap.
    write('overstated', config + pack.record(pack.KERNEL, body, (1 << 32) - 1, pack.F_GZIP) +
          pack.record(pack.RAMDISK, root) + pack.record(pack.END))
