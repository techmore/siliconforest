# SPDX-License-Identifier: MIT
"""Regenerate the offline evidence chain for one kernel collection and RAM root."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
STAGE = HERE.parent / 't6000-stage'
TRANSPORT = HERE.parent / 'j314s-transport'
ENFORCED = ('cs_process_enforcement_enable', 'cs_system_enforcement_enable',
            'mac_proc_enforce', 'mac_vnode_enforce')


def require(ok, message):
    if not ok:
        raise ValueError(message)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def same(label, *values):
    require(len(set(values)) == 1, f'{label} differs: {values}')


def verify_inputs(kernel, kc, root, boot, root_report):
    """Hash the files and compare them with their own build and boot records."""
    build = json.loads((kc.parent / 'report.json').read_text())
    boot, known = json.loads(boot.read_text()), json.loads(root_report.read_text())
    inputs = dict(kernel=digest(kernel), collection=digest(kc), root=digest(root))
    same('kernel', inputs['kernel'], build['kernel_sha256'], boot['kernel'])
    same('collection', inputs['collection'], build['collection_sha256'], boot['collection'])
    same('root', inputs['root'], known['root_sha256'])
    require(len(boot['runs']) == 3 and all(
        r['stop'] == 'LAUNCHD_LOAD_PROTECT' and r['readonly_root'] and
        all(r['enforcement'][k] == 1 for k in ENFORCED) for r in boot['runs']), 'Unexpected boot record')
    for path in (kernel, kc):
        subprocess.run(['nix-store', '--verify-path', Path(*path.resolve().parts[:4])], check=True)
    return inputs


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('kernel', 'kc', 'root', 'boot', 'root_report', 'signer', 'reference', 'output'):
        parser.add_argument(name, type=Path)
    a = parser.parse_args()
    os.umask(0o077)
    inputs = verify_inputs(a.kernel, a.kc, a.root, a.boot, a.root_report)
    out = a.output.absolute()
    out.mkdir(mode=0o700)  # Never reuse or overwrite an earlier run.
    probe = subprocess.check_output(['nix-build', '--no-out-link', '--option', 'substitute', 'false',
                                     STAGE / 'aura-j314s.nix'], text=True).strip()

    def step(name, script, *args):
        print(f'== {name}', file=sys.stderr, flush=True)
        with (out / f'{name}.json').open('x') as report, (out / f'{name}.log').open('x') as log:
            code = subprocess.run([sys.executable, '-B', script, *args], stdout=report, stderr=log).returncode
        require(code == 0, f'{name} exited {code}, see {out / name}.log and .json')
        return json.loads((out / f'{name}.json').read_text())

    path = {n: out / f'{n}.json' for n in ('trace', 'handoff', 'signed-root', 'transport')}
    trace = step('trace', HERE / 'trace.py', a.kernel, a.kc, a.root, out / 'panels')
    handoff = step('handoff', STAGE / 'test_aura_md0.py', probe, a.kernel, a.kc, a.root,
                   path['trace'], '--display')
    signed = step('signed-root', STAGE / 'signed-root.py', a.signer, a.kc, a.root, path['trace'],
                  path['handoff'], a.reference)
    sent = step('transport', TRANSPORT / 'full_transport.py', a.signer, a.kc, a.root, path['signed-root'])

    same('kernel', inputs['kernel'], trace['verified_pair']['kernel_sha256'], digest(a.kernel))
    same('collection', inputs['collection'], trace['collection_sha256'], signed['collection_sha256'], digest(a.kc))
    same('root', inputs['root'], handoff['root_sha256'], signed['root_sha256'], digest(a.root))
    same('records', signed['records_sha256'], sent['records_sha256'])
    same('record bytes', handoff['packed_bytes'], signed['bytes_covered'])
    summary = dict(status='OFFLINE_REPLAY_MATCH', inputs=inputs, records_sha256=signed['records_sha256'],
                   record_bytes=signed['bytes_covered'], probe=probe,
                   reports={n: digest(p) for n, p in path.items()},
                   install_eligible=False, hardware_boot_observed=False)
    with (out / 'summary.json').open('x') as f:
        f.write(json.dumps(summary, indent=2) + '\n')
    print(json.dumps(summary, indent=2))


if __name__ == '__main__':
    main()
