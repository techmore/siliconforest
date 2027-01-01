# SPDX-License-Identifier: MIT
"""Replay a verified lab payload through the offline Aura file reader."""
from pathlib import Path
import argparse
import hashlib
import json
import os
import subprocess
import sys
import tempfile
from types import ModuleType, SimpleNamespace

import test_transport as lab

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / 'm1-native-boot/b1'))
import pdsf_pack as pack


def digest(data):
    return hashlib.sha256(data).hexdigest()


def run(signer, kernel, root, report):
    source = signer.read_bytes()
    if digest(source) != 'ed1ce1a87148c0b7018c7ef6ad22b1206fb2cfcb1e2059fa3017b683a0492294':
        raise ValueError('Expected pinned Aura signer')
    sign = ModuleType('secboot_sign')
    exec(compile(source, str(signer), 'exec'), sign.__dict__)
    previous = json.loads(report.read_text())
    kc, disk = kernel.read_bytes(), root.read_bytes()
    if (previous['disposable_lab_signature_verified'] is not True or
            digest(kc) != previous['collection_sha256'] or digest(disk) != previous['root_sha256']):
        raise ValueError('Inputs differ from signed-root report')
    cfg = pack.config_text('rd=md0 cpus=10 sfcpuheld=1', bootargs_revision=3, display=2)
    data = pack.records(cfg, kc, disk, level=1)
    if digest(data) != previous['records_sha256'] or len(data) + sign.RECORD_SIZE >= 64 << 20:
        raise ValueError('Unexpected record list')
    seed = os.urandom(32)
    public = sign.pubkey(seed).hex()
    header, _ = sign.make_record(seed, data, 7, sign.FORM_PAYLOADS)
    del seed
    out = Path(subprocess.check_output(['nix-build', '--no-out-link', '--option', 'substitute',
               'false', str(HERE / 'programs.nix'), '--argstr', 'publicKey', public], text=True).strip())
    with tempfile.TemporaryDirectory() as temp:
        folder = Path(temp)
        (folder / 'reader').symlink_to(out / 'reader')
        (folder / 'transport.bin').write_bytes(header + data)
        lab.OPTIONS = SimpleNamespace(programs=folder, qemu=out / 'qemu-aarch64')
        lab.Transport.setUpClass()
        try:
            case = lab.Transport()
            plain = case.accepted(case.read())
            fragmented = case.accepted(case.read(case.disk.fragment()))
            case.assertGreater(fragmented['commands'], plain['commands'])
            offset = 0
            for kind in (pack.CONFIG, pack.KERNEL, pack.RAMDISK):
                record = pack.HEADER.unpack_from(data, offset)
                case.assertEqual(record[2], kind)
                case.assertGreater(record[5], 0)
                start = offset + pack.HEADER.size
                block, pos = divmod(len(header) + start + record[5] // 2, lab.BLOCK)
                at = case.disk.cluster(case.disk.chain[block]) + pos
                case.refused(case.read({at: bytes([case.disk.data[at] ^ 1])}),
                             lab.NOT_VERIFIED, 'bad-signature')
                offset = (start + record[5] + 15) & ~15
        finally:
            lab.Transport.doClassCleanups()
    return dict(file_bytes=len(header) + len(data), records_sha256=digest(data),
                contiguous=plain, fragmented=fragmented, rejected_mutations=['config', 'kernel', 'ramdisk'],
                hardware_boot_observed=False, install_eligible=False)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('signer', 'kernel', 'root', 'report'):
        parser.add_argument(name, type=Path)
    print(json.dumps(run(**vars(parser.parse_args())), indent=2))
