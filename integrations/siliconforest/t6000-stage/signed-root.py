"""Authenticate complete lab records with a fresh in-memory key. No deployment."""
import argparse
import contextlib
import tempfile
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
from types import ModuleType

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / 'm1-native-boot/b1'))
import pdsf_pack as pack
sys.path.insert(0, str(HERE.parent / 't6000-entitlements'))
from trust.check import audit


def digest(data):
    return hashlib.sha256(data).hexdigest()


def require(condition, message):
    if not condition:
        raise ValueError(message)


def check(signer, kernel, root, trace, handoff, reference):
    source = signer.read_bytes()
    require(digest(source) == 'ed1ce1a87148c0b7018c7ef6ad22b1206fb2cfcb1e2059fa3017b683a0492294',
            'Expected Aura 11f47bfd signer')
    sign = ModuleType('secboot_sign')
    exec(compile(source, str(signer), 'exec'), sign.__dict__)
    report = json.loads(trace.read_text())
    layout = json.loads(handoff.read_text())
    kc, disk = kernel.read_bytes(), root.read_bytes()
    require(layout['status'] == 'OFFLINE_AURA_MD0_MATCH' and layout['display']
            and digest(kc) == report['verified_pair']['collection_sha256']
            and digest(disk) == layout['root_sha256'], 'Inputs differ from tested handoff')
    # Audit exactly the bytes we pack, even if the caller replaces the input file.
    with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(sys.stderr):
        snapshot = Path(tmp) / 'root.ext4'
        snapshot.write_bytes(disk)
        snapshot.chmod(0o400)
        hashes = audit(snapshot, reference)
    cfg = pack.config_text('rd=md0 cpus=10 sfcpuheld=1', bootargs_revision=3, display=2)
    data = pack.records(cfg, kc, disk, level=1)
    require(len(data) == layout['packed_bytes'] and len(data) + sign.RECORD_SIZE < 64 << 20,
            'Unexpected record size')
    seed = os.urandom(32)
    public = sign.pubkey(seed).hex()
    header, _ = sign.make_record(seed, data, 7, sign.FORM_PAYLOADS)
    del seed
    out = Path(subprocess.check_output(['nix-build', '--no-out-link', '--option', 'substitute',
               'false', str(HERE / 'aura-signature.nix'), '--argstr', 'publicKey', public],
               text=True).strip()) / 'bin'

    def verify(body, expected):
        result = subprocess.run([out / 'qemu-aarch64', '-cpu', 'max', out / 'verify-file'],
                                input=header + body, timeout=90)
        require(result.returncode == expected, f'Unexpected verifier result {result.returncode}')

    verify(data, 0)
    offset = 0
    for kind in (pack.CONFIG, pack.KERNEL, pack.RAMDISK):
        record = pack.HEADER.unpack_from(data, offset)
        require(record[2] == kind and record[5], 'Unexpected record')
        start = offset + pack.HEADER.size
        damaged = bytearray(data)
        damaged[start + record[5] // 2] ^= 1
        verify(damaged, 2)
        offset = (start + record[5] + 15) & ~15
    return dict(reference_matched_cdhashes=[h.hex() for h in hashes],
                records_sha256=digest(data), bytes_covered=len(data), root_sha256=digest(disk),
                collection_sha256=digest(kc), disposable_lab_signature_verified=True,
                rejected_mutations=['config', 'kernel', 'ramdisk'], t6000_chip_guard_stopped=True,
                amfi_registered=False, hardware_boot_observed=False, install_eligible=False)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ('signer', 'kernel', 'root', 'trace', 'handoff', 'reference'):
        parser.add_argument(arg, type=Path)
    print(json.dumps(check(**vars(parser.parse_args())), indent=2))
