# SPDX-License-Identifier: MIT
"""Validate the raw stage before a signer adds payloads or an image trailer."""
import hashlib
import struct
import sys
from pathlib import Path

image, table, public = map(Path, sys.argv[1:])
raw = image.read_bytes()
key = public.read_bytes()
symbols = {name: int(addr, 16) for line in table.read_text().splitlines()
           for addr, kind, name in [line.split(maxsplit=2)]}

# Pinned Aura src/start.S, src/chainload.h and chainload_run_footprint().
if symbols['_base'] or symbols['_vectors_start'] or symbols['_start'] != 0x800:
    sys.exit('unexpected vector or entry address')
if raw[0x800:0x808] != struct.pack('<II', 0x1400000a, 0):  # b 0x828, then padding
    sys.exit('entry does not branch over the Aura load header')
magic, version, flags, size, base = struct.unpack_from('<8sIIQQ', raw, 0x808)
if (magic, version, flags, base) != (b'AURALOAD', 1, 7, 0):
    sys.exit('unexpected Aura load header')
if not size or size % 0x4000 or not (size == len(raw) == symbols['_end'] == symbols['_payload_start']):
    sys.exit('invalid footprint or trailing bytes')
# aura-raw.ld limits vital bytes, excluding fonts, logos, BSS and stacks.
vital = symbols['_file_vital_end']
if not 0 < vital <= 0x120000 or vital > size:
    sys.exit('vital data crosses the DCP log boundary')
offset = symbols['secboot_pubkey']
if len(key) != 32 or offset + len(key) > vital or raw[offset:offset + 32] != key:
    sys.exit('wrong embedded Ed25519 public key')
print(f'entry=0x800 footprint={size:#x} vital_end={vital:#x} file_limit=0x120000')
print('public_key_sha256=' + hashlib.sha256(key).hexdigest())
print('raw_sha256=' + hashlib.sha256(raw).hexdigest())
