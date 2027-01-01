"""Synthetic payloads and trees. The signing key is made here and never written out."""
import os
from pathlib import Path
import struct
import sys

aura, stage, out = map(Path, sys.argv[1:])
sys.path[:0] = [str(aura / 'tools'), str(stage), str(stage.parent / 'm1-native-boot/b1')]
import pdsf_pack as pack
import secboot_sign as sign
from test_stage import adt_build, node, sample, u32, words

seed = os.urandom(32)
out.mkdir()
(out / 'key.pub').write_bytes(sign.pubkey(seed))


def signed(payload, key=seed, form=sign.FORM_PAYLOADS):
    return sign.make_record(key, payload, 1, form)[0] + payload


def flip(data, offset):
    data = bytearray(data)
    data[offset] ^= 1
    return bytes(data)


config = pack.record(pack.CONFIG, pack.config_text('rd=md0 cpus=10 sfcpuheld=1'))
end = pack.record(pack.END)
records = config + pack.record(pack.KERNEL, bytes(64)) + end
test_key = sign.read_seed(aura / 'data/secboot/test-ed25519.key')
for name, data in {
    'signed': signed(records),
    'signed-end': signed(end),
    'signed-damaged': signed(flip(records, pack.HEADER.size + len(config) - 32)),
    'signed-no-end': signed(records[:-len(end)]),
    'end-outside': signed(records[:-len(end)]) + end,
    'signed-other': signed(b'chosen.sf-test=1\n'),
    'records-outside': signed(b'chosen.sf-test=1\n') + records,
    'signed-none': signed(bytes(16)),
    'unsigned': records,
    'altered': flip(signed(records), sign.RECORD_SIZE + 40),
    'altered-signature': flip(signed(records), 60),
    'other-key': signed(records, os.urandom(32)),
    'test-key': signed(records, test_key),
    'wrong-form': signed(records, form=sign.FORM_IMAGE),
    'truncated': signed(records)[:-len(end)],
    'none': b'',
}.items():
    (out / name).write_bytes(data)

CHOSEN = {'chip-id': u32(0x6000), 'board-id': u32(8), 'dram-base': words(1 << 40),
          'dram-size': words(16 << 30)}


def tree(name, root=None, edit=None, **chosen):
    top = sample()
    top.set('model', b'MacBookPro18,3\0')
    props = {k: v for k, v in (CHOSEN | {k.replace('_', '-'): v for k, v in chosen.items()}).items()
             if v is not None}
    top.children.append(node('chosen', **props))
    for path, prop, value in root or []:
        top.find(path).set(prop, value)
    if edit:
        edit(top)
    (out / (name + '.adt')).write_bytes(adt_build(top))


tree('j314s')
# Not this machine: the lab entry must return.
tree('t8103', chip_id=u32(0x8103))
tree('t6001', chip_id=u32(0x6001))
tree('t6020', chip_id=u32(0x6020))
tree('j316s', board_id=u32(0xa))
tree('no-chip', chip_id=None)
tree('no-board', board_id=None)
tree('long-chip', chip_id=words(0x6000))
tree('long-board', board_id=words(8))
tree('target-j316s', [('/', 'target-type', b'J316s\0')])
tree('target-long', [('/', 'target-type', b'J314s\0x')])
# This machine, but a layout the diagnostic rejects by name.
tree('bad-dram', dram_base=words((1 << 40) + 0x4000))
tree('small-dram', dram_size=words(32 << 20))
tree('bad-soc', [('/arm-io', 'compatible', b'arm-io,t8103\0')])
tree('bad-aic', [('/arm-io/aic', 'aic-iack-offset', words(0x2004))])
tree('bad-uart', [('/arm-io/uart0', 'interrupts', u32(73))])
tree('bad-wdt', [('/arm-io/wdt', 'reg', words(0x20, 0x4000))])
tree('bad-topology', [('/cpus/cpu9', 'cpu-id', u32(8))])
tree('nine-cpus', edit=lambda top: top.find('/cpus').children.pop())
