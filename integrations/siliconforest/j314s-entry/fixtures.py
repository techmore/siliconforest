"""In-memory payloads and device trees. The signing key is made here and never written out."""
import os
from pathlib import Path
import struct
import sys

aura, stage, out = map(Path, sys.argv[1:])
sys.path[:0] = [str(aura / 'tools'), str(stage), str(stage.parent / 'm1-native-boot/b1')]
import pdsf_pack as pack
import secboot_sign as sign
from test_stage import adt_build, node, sample, u32

seed = os.urandom(32)
out.mkdir()
(out / 'key.pub').write_bytes(sign.pubkey(seed))


def signed(payload, key=seed):
    return sign.make_record(key, payload, 1, sign.FORM_PAYLOADS)[0] + payload


def flip(data, offset):
    data = bytearray(data)
    data[offset] ^= 1
    return bytes(data)


def fdt():
    """A root node with the compatible string Aura builds from the device tree's target-type."""
    value = b'apple,j314s\0'
    body = struct.pack('>IIIII', 1, 0, 3, len(value), 0) + value + struct.pack('>II', 2, 9)
    names = b'compatible\0'
    off = 40 + 16
    total = off + len(body) + len(names)
    return struct.pack('>10I', 0xd00dfeed, total, off, off + len(body), 40, 17, 16, 0,
                       len(names), len(body)) + bytes(16) + body + names


def tree(chip):
    root = sample()
    root.set('model', b'MacBookPro18,3\0')
    root.children.append(node('chosen', **{'chip-id': u32(chip), 'board-id': u32(8)}))
    return adt_build(root)


kernel = struct.pack('<2I6QII', 0, 0, 0, 4096, 0, 0, 0, 0, 0x644d5241, 0).ljust(4096, b'K')
linux = fdt() + kernel
config = pack.record(pack.CONFIG, pack.config_text('rd=md0 cpus=10 sfcpuheld=1'))
end = pack.record(pack.END)
records = config + pack.record(pack.KERNEL, bytes(64)) + end
chainload = b'chosen.sf-test=1\nchainload=00000000-0000-0000-0000-000000000000;next.bin\n'

for name, data in {
    'pdsf-signed': signed(records),
    'pdsf-signed-end': signed(end),
    'pdsf-signed-damaged': signed(flip(records, pack.HEADER.size + len(config) - 32)),
    'pdsf-unsigned': records,
    'pdsf-altered': flip(signed(records), sign.RECORD_SIZE + 40),
    'pdsf-other-key': signed(records, os.urandom(32)),
    'none': b'',
    'none-signed': signed(bytes(16)),
    'magic-short': b'PDS',
    'unknown': b'\x01unknown payload\0',
    'config': b'chosen.sf-test=1\n',
    'chainload': chainload,
    'chainload-signed': signed(chainload),
    'linux': linux,
    'linux-signed': signed(linux),
    'kernel-only-signed': signed(kernel),
}.items():
    (out / name).write_bytes(data)
for name, chip in {'t6000': 0x6000, 't8103': 0x8103}.items():
    (out / (name + '.adt')).write_bytes(tree(chip))
