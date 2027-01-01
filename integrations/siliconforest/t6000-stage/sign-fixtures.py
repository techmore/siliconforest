"""Disposable fixtures for the sandboxed Aura signature check."""
import os
from pathlib import Path
import sys

sys.path[:0] = [str(Path.cwd() / "tools"), sys.argv[1]]
import secboot_sign as sign
import pdsf_pack as pack

seed = os.urandom(32)
Path("lab.pub").write_bytes(sign.pubkey(seed))
payload = pack.record(pack.CONFIG, pack.config_text("rd=md0 cpus=10 sfcpuheld=1")) + pack.record(pack.END)


def signed(key=seed, version=7, form=sign.FORM_PAYLOADS):
    return sign.make_record(key, payload, version, form)[0] + payload


def flip(data, offset):
    altered = bytearray(data)
    altered[offset] ^= 1
    return altered


good = signed()
for name, data in {
    "good": good,
    "changed-payload": flip(good, sign.RECORD_SIZE + pack.HEADER.size),
    "changed-signature": flip(good, 12 + 40),
    "untrusted": signed(os.urandom(32)),
    "rollback": signed(version=6),
    "wrong-form": signed(form=sign.FORM_IMAGE),
    "truncated": good[:-1],
    "trailing": good + b"\0",
    "unsigned": payload,
}.items():
    Path("lab-" + name).write_bytes(data)
