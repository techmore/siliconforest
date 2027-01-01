# SPDX-License-Identifier: MIT
"""Run the lab's real kernel collection and root images through the heap check. Offline.

  python3 -B lab.py SIGNER KERNEL ROOT [ROOT ...]
  python3 -B lab.py SIGNER KERNEL --file-limit

SIGNER is tools/secboot_sign.py of the pinned Aura. Needs nix, sfdisk, mkfs.fat and mtools on PATH.
Each run makes a fresh key. Only its public half reaches Nix. Nothing is kept but the report."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import random
import resource
import subprocess
import tempfile
from types import ModuleType, SimpleNamespace

import test_heap as heap
import pdsf_pack as pack
from test_heap import MIB, PAGE, Machine, Payload, transport

SIGNER = 'ed1ce1a87148c0b7018c7ef6ad22b1206fb2cfcb1e2059fa3017b683a0492294'
LIMIT = 256 * MIB  # the largest file Aura's reader takes


def build(signer):
    source = signer.read_bytes()
    if hashlib.sha256(source).hexdigest() != SIGNER:
        raise ValueError('Expected pinned Aura signer')
    sign = ModuleType('secboot_sign')
    exec(compile(source, str(signer), 'exec'), sign.__dict__)
    seed = os.urandom(32)
    out = subprocess.check_output(
        ['nix-build', '--max-jobs', '1', '--cores', '4', '--no-out-link', '--option', 'substitute', 'false', str(heap.HERE / 'programs.nix'),
         '--argstr', 'publicKey', sign.pubkey(seed).hex()], text=True).strip()
    return Path(out), lambda data: sign.make_record(seed, data, 7, sign.FORM_PAYLOADS)[0] + data


def summary(r, machine):
    h, l = r['heap'], r['layout']
    out = dict(result=r['result'], firmware_bytes_damaged=r['damaged'])
    if r['result'] != 'booted':
        return out | dict(why=r['why'])
    return out | dict(result='placed', startup_heap=h['startup'] - h['start'], payload_heap=h['layout'] - h['startup'],
                      heap_free_after_layout=l['base'] - h['end'], placed=l['top'] - l['base'],
                      heap_start_to_top=l['top'] - h['start'], ram_left=l['end'] - l['top'],
                      nvme_commands=r['commands'])


def near_limit(kernel, over):
    """A file of exactly the reader's limit, or 16 bytes more: a plain random root fills it."""
    config = pack.record(pack.CONFIG, pack.config_text(
        'rd=md0 cpus=10 sfcpuheld=1', bootargs_revision=3, display=2))
    fixed = config + pack.record(pack.KERNEL, pack.gzip_bytes(kernel, 1), len(kernel), pack.F_GZIP)
    size = LIMIT - 4096 - len(fixed) - 2 * pack.HEADER.size + over
    root = random.Random(5).randbytes(size)
    return root, fixed + pack.record(pack.RAMDISK, root) + pack.record(pack.END)


def main(signer, kernel, roots, file_limit):
    # QEMU maps the entire synthetic DRAM span. A core can be tens of GiB.
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    programs, signed = build(signer)
    heap.OPTIONS = SimpleNamespace(programs=programs, jobs=1)
    raw = kernel.read_bytes()
    report = dict(collection_bytes=len(raw), collection_sha256=hashlib.sha256(raw).hexdigest(), roots=[])
    config = pack.config_text('rd=md0 cpus=10 sfcpuheld=1', bootargs_revision=3, display=2)
    with tempfile.TemporaryDirectory() as tmp, ThreadPoolExecutor(1) as pool:
        tmp = Path(tmp)

        def payload(name, data, root, single=False):
            file = tmp / name
            file.write_bytes(signed(data))
            return Payload(tmp, name + '-disk', file, kernel, root, single=single)

        for i, path in enumerate(roots):
            disk = path.read_bytes()
            p = payload(f'root{i}', pack.records(config, raw, disk, level=1), path)
            entry = dict(root_bytes=len(disk), root_sha256=hashlib.sha256(disk).hexdigest(),
                         file_bytes=p.size)
            first = heap.run('after', p, Machine())
            if first['result'] != 'booted' or first['damaged']:
                raise ValueError(f"Initial placement failed: {summary(first, None)}")
            least = first['layout']['top'] - Machine().ram  # the last byte XNU is given first

            def one(case):
                program, kind, size, keys = case
                machine = Machine().lab() if kind == 'lab' else Machine()
                if size:
                    machine.ram_size = size
                return summary(heap.run(program, p, machine, **keys), machine)
            cases = {
                'roomy': ('after', '', 0, {}),
                'fragmented_heap_and_file': ('after', '', 0, dict(frag=1500, disk='fragmented')),
                'least_ram': ('after', '', least, {}),
                'one_page_less': ('after', '', least - PAGE, {}),
                'lab_fixture_before_overlay': ('before', 'lab', 0, dict(extra=0)),
                'lab_fixture': ('after', 'lab', 0, dict(extra=0)),
            }
            entry['cases'] = dict(zip(cases, pool.map(one, cases.values())))
            # First-entry profile: the loader must prune the other nine CPU nodes
            # and issue no hold calls. This signs a separate temporary file.
            single_cfg = pack.config_text('rd=md0 cpus=1', bootargs_revision=3, display=2)
            single = payload(f'single{i}', pack.records(single_cfg, raw, disk, level=1), path, single=True)
            result = heap.run('after', single, Machine())
            if result['result'] != 'booted' or result['damaged'] or result['held']:
                raise ValueError(f'Single-core placement failed: {summary(result, None)}')
            entry['single_core'] = dict(summary(result, None), file_bytes=single.size, held=result['held'])
            report['roots'].append(entry)

        transport.SECTORS = 620 << 8
        for over in (0, 16) if file_limit else ():
            root, data = near_limit(raw, over)
            path = tmp / f'limit{over}.root'
            path.write_bytes(root)
            p = payload(f'limit{over}', data, path)
            assert p.size == LIMIT + over
            r = summary(heap.run('after', p, Machine()), None)
            report[f'file_limit_plus_{over}'] = dict(file_bytes=p.size, **r)
    return report | dict(hardware_boot_observed=False, install_eligible=False)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('signer', type=Path)
    parser.add_argument('kernel', type=Path)
    parser.add_argument('roots', type=Path, nargs='*')
    parser.add_argument('--file-limit', action='store_true', help="try files of and just over 256 MiB")
    print(json.dumps(main(**vars(parser.parse_args())), indent=2))
