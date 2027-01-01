#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Verify the offline J314s startup inspector against a matched lab collection."""
import argparse
import json
from pathlib import Path
import struct
import subprocess
import sys
import zlib

from test_aura_handoff import HEADER, KEYS, kc, macho_model
import pdsf_pack as pack


def check(probe, kernel, collection, report):
    raw = kc.bounded_file(collection)
    pair = kc.inspect_pair(kc.bounded_file(kernel), raw)
    kc.require(pair['version'].endswith('/DEVELOPMENT_ARM64_T6000'), 'Wrong kernel target')
    kc.require(report['verified_pair']['kernel_sha256'] == pair['kernel_sha256'] and
               report['collection_sha256'] == pair['collection_sha256'], 'Wrong QEMU trace')
    cmd = [probe / 'bin/qemu-aarch64', '-cpu', 'max', probe / 'bin/j314s-inspect', '--j314s-lab']
    config = pack.config_text('-v cpus=10 sfcpuheld=1')
    records = pack.records(config, raw)
    run = subprocess.run(cmd, input=records, capture_output=True, timeout=30)
    kc.require(run.returncode == 0 and b'T8103 only (chip 0x6000)' in run.stderr and
               b'root unavailable:' in run.stderr, f'Unexpected status: {run.stderr!r}')
    low, high, entry, segments, *fields = HEADER.unpack_from(run.stdout)
    kc.require(run.stdout[HEADER.size:] == raw, 'Decompressed collection mismatch')
    kc.require([low, high, entry, segments] == list(macho_model(raw)[:4]), 'Mach-O mismatch')
    layout = dict(zip(KEYS, fields, strict=True))
    kc.require(layout == {k: int(v, 16) for k, v in report['layout'].items()}, 'Layout mismatch')
    pc = layout['guest_base'] + entry - low
    kc.require(pc == int(report['qemu_tcg']['entry'], 16) and
               layout['bootargs'] == int(report['qemu_tcg']['x0'], 16), 'Entry or x0 mismatch')

    failures = []

    def reject(label, data, reason):
        case = subprocess.run(cmd, input=data, capture_output=True, timeout=30)
        kc.require(case.returncode == 77 and not case.stdout and
                   b'blocked: ' + reason in case.stderr, f'{label}: {case.stderr!r}')
        failures.append(label)

    offset = len(pack.record(pack.CONFIG, config))
    start = offset + pack.HEADER.size
    stored = pack.HEADER.unpack_from(records, offset)[5]
    reject('truncated end marker', records[:-1], b'startup gate')
    reject('trailing bytes', records + b'\x00', b'record extent')
    config_bad = bytearray(records)
    config_bad[pack.HEADER.size] ^= 1
    reject('config record corruption', config_bad, b'record CRC')
    damaged = bytearray(records)
    damaged[start] ^= 1
    reject('kernel record corruption', damaged, b'record CRC')
    # The outer checksum now matches, so the gzip decoder itself must reject it.
    struct.pack_into('<I', damaged, offset + 12, zlib.crc32(damaged[start:start + stored]))
    reject('malformed gzip', damaged, b'gzip')
    reject('invalid fileset', pack.records(config, b'invalid'), b'Mach-O')
    reject('invalid CPU count', pack.record(pack.CONFIG, pack.config_text('cpus=11 sfcpuheld=1')) +
           records[offset:], b'J314s CPU plan')
    overlap = pack.config_text('cpus=10 sfcpuheld=1', xnu_base='0x10000000000')
    reject('overlapping stage', pack.record(pack.CONFIG, overlap) + records[offset:], b'layout')
    return dict(status='OFFLINE_J314S_RECORDS_MATCH', records=len(records), decompressed=len(raw),
                collection_sha256=pair['collection_sha256'], segments=segments, entry=hex(pc),
                x0=hex(layout['bootargs']), rejected=failures, root_present=False,
                hardware_boot_observed=False, install_eligible=False)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('probe', 'kernel', 'collection', 'trace'):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    try:
        print(json.dumps(check(args.probe, args.kernel, args.collection,
                               json.loads(args.trace.read_text())), indent=2))
    except (ValueError, OSError, KeyError, TypeError, struct.error, subprocess.SubprocessError) as exc:
        print(json.dumps(dict(status='BLOCKED', error=str(exc), install_eligible=False)))
        sys.exit(77)
