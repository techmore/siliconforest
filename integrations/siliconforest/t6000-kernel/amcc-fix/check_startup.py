"""Compare undefined Mach-O names with relocations and candidate XNU source providers."""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess

# File names relative to osfmk. A source candidate does not establish that
# the target configuration compiles a provider or that a link resolves it.
PROVIDERS = {
    'arm/arm_init.c': {
        '_arm_init': r'^arm_init\(',
        '_arm_init_cpu': r'^arm_init_cpu\(',
        '_arm_init_idle_cpu': r'^arm_init_idle_cpu\(',
        '_sf_smp_diag': r'^volatile uint64_t sf_smp_diag\[8\];',
        '_sf_smp_marker': r'^volatile uint32_t sf_smp_marker;',
        '_const_boot_args': r'^boot_args const_boot_args BOOTARGS_SECTION_ATTR;',
    },
    'arm64/arm_vm_init.c': {
        '_bootstrap_pagetables': r'^SECURITY_READ_ONLY_LATE\(uint8_t\) bootstrap_pagetables\[',
        '_phystokv': r'^phystokv\(',
    },
    'arm/pmap/pmap.c': {'_cpu_ttep': r'^SECURITY_READ_ONLY_LATE\(pmap_paddr_t\) cpu_ttep = 0;'},
}
for source, names in {
    'arm/data.s': ['excepstack_top', 'intstack_top'],
    'arm64/locore.s': ['ExceptionVectorsBase'],
    'arm64/machine_routines_asm.s': ['set_bp_ret', 'set_mmu_ttb', 'set_nex_pg'],
}.items():
    PROVIDERS[source] = {'_' + name: rf'^LEXT\({name}\)' for name in names}


def inspect(path, xnu):
    nm = subprocess.check_output([os.getenv('LLVM_NM', 'llvm-nm'), '-u', '-j', path], text=True)
    relocs = subprocess.check_output([os.getenv('LLVM_OBJDUMP', 'llvm-objdump'), '-r', path], text=True)
    names = set(nm.splitlines())
    used = set(l.split()[-1] for l in relocs.splitlines() if 'ARM64_RELOC_' in l)
    candidates = {}
    for source, patterns in PROVIDERS.items():
        text = (xnu / 'osfmk' / source).read_text()
        for name, pattern in patterns.items():
            if name in names and re.search(pattern, text, re.M):
                candidates[name] = source
    return dict(source_candidates=candidates, linker=sorted(names & {'__mh_execute_header'}),
                unreferenced=sorted(names - used),
                unknown=sorted(names - set(candidates) - {'__mh_execute_header'}),
                link_observed=False)


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('object', type=Path)
    p.add_argument('xnu', type=Path)
    args = p.parse_args()
    result = inspect(args.object, args.xnu)
    print(json.dumps(result, indent=2))
    raise SystemExit(77 if result['unknown'] else 0)
