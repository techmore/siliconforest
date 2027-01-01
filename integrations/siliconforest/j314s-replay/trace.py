# SPDX-License-Identifier: MIT
"""Trace one rebuilt T6000 pair to launchd with the lab panel. Offline QEMU TCG only.

check.py follows linked addresses of an older kernel. This uses the same
loader, guest and symbol-based observer as runtime.py, and writes the fields
test_aura_md0.py and signed-root.py compare. Nothing is carried over from an
earlier trace. entry and x0 are checked against the running guest by execute().
"""
import argparse
from contextlib import chdir
import json
from pathlib import Path
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / 't6000-loader'))
from check import (PANEL_OFFSET, PANEL_SIZE, RESET_VALUES, Stage, collection, execute,
                   layout, macho_model, require, topology_tree)
from nvram_fixture import with_options
from ram_root import describe, prepare
from runtime import observer
from timer_fixture import with_timer
from vm_fixture import with_boot_seed, with_dram, with_memory_map


def symbols_of(kernel):
    found = {}
    for row in subprocess.check_output(['llvm-nm', kernel], text=True).splitlines():
        fields = row.split()
        if len(fields) == 3 and fields[1] in ('S', 's', 'D', 'd'):
            found[fields[2]] = int(fields[0], 16)
    return found


def run(kernel, kc, root, panels):
    root, panels = prepare(root), panels.absolute()
    raw = collection.bounded_file(kc)
    pair = collection.inspect_pair(collection.bounded_file(kernel), raw)
    require(pair['version'].endswith('/DEVELOPMENT_ARM64_T6000') and pair['members'] == 11,
            'Expected T6000 development storage pair')
    symbols = symbols_of(kernel)
    panels.mkdir(mode=0o700)
    Stage.setUpClass()
    try:
        test = Stage()
        with tempfile.TemporaryDirectory() as tmp, chdir(tmp):
            parsed = test.run_c('macho', test.write('kc', raw), 'loaded')
            low, high, entry, count, image = macho_model(raw)
            require(parsed[0] == 'ret 0 ' and image == Path('loaded').read_bytes(), 'KC mapping mismatch')
            tree = topology_tree(defaults=True).ljust(0x5c284, b'\0')
            size = root.stat().st_size
            base, lay = layout(test, high - low, tree, size)
            tree = with_options(with_timer(with_memory_map(with_dram(tree, base, 8 << 30), lay)))
            tree = describe(tree, lay, root)
            slide = lay['virt_base'] + lay['guest_base'] - lay['phys_base'] - low
            site = slide + symbols['_cpc_counter_set_value'] + 0x20
            require(site - (slide + symbols['_set_bp_ret'] + 12) == 0xa174, 'PMU layout changed')
            runs = [execute(image, base, lay, with_boot_seed(tree), entry - low, True, True, reset,
                            corrected='launchd', pmu_site=site, root_file=root, panel_dir=panels,
                            observer=observer(symbols, slide, False, True, size))
                    for reset in RESET_VALUES]
    finally:
        Stage.tearDownClass()
    first = {k: runs[0][k] for k in ('entry', 'observed_branch_target', 'x0')}
    require(all({k: r[k] for k in first} == first for r in runs), 'Entry differs between resets')
    lay.update(panel_base=base + PANEL_OFFSET, panel_size=PANEL_SIZE)
    return dict(control='DEVELOPMENT_ARM64_T6000', trace='symbol-based launchd observer',
                verified_pair=pair, collection_sha256=pair['collection_sha256'],
                linked_entry=hex(entry), segments=count, geometry='J314s 8 GiB fixture',
                layout={k: hex(v) for k, v in lay.items()},
                qemu_tcg=dict(first, launchd=[r['bootstrap'] for r in runs]),
                userspace_started=False, install_eligible=False, hardware_boot_observed=False)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('kernel', 'kc', 'root', 'panels'):
        parser.add_argument(name, type=Path)
    print(json.dumps(run(**vars(parser.parse_args())), indent=2))
