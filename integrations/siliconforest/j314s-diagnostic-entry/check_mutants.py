"""Remove each check of the lab entry in turn. The tests must notice every one."""
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import subprocess
import sys

source, link, fixture, harness, tests, audit, enforce = (Path(p).resolve() for p in sys.argv[1:])
text = source.read_text()
MUTANTS = {
    'chip': ('chip_id != T6000 || ', ''),
    'board': ('board_id != J314S_BOARD || ', ''),
    'verified end': ((' || !verified_end)', ')'), ('end = (u64)verified_end', 'end = cur_boot_args.top_of_kernel_data')),
    'tree over payload': ('(tree < end && start < tree + ba->devtree_size)', '0'),
    'revision low': ('ba->revision < 1 || ', ''),
    'revision high': ('ba->revision > 3 || ', ''),
    'alignment': ('((base | size) & PAGE_MASK) ||', ''),
    'base low': ('base < DRAM_BASE || ', ''),
    'size limit': ('size > DRAM_BASE + DRAM_LIMIT - base', '0'),
    'top high': ('top > base + size || ', ''),
    'payload below RAM': ('start < base || ', ''),
    'payload above top': (' || end > top', ''),
    'tree size limit': ('ba->devtree_size > TREE_LIMIT || ', ''),
    'tree identity': ('tree != base + (virt - ba->virt_base) ||', ''),
    'tree in RAM': ('virt < ba->virt_base || virt - ba->virt_base > size - ba->devtree_size', '0'),
    'exact target': ('!target || len != sizeof("J314s") || memcmp(target, "J314s", sizeof("J314s"))', '0'),
    'target length': ('len != sizeof("J314s") || ', ''),
    'record list': ('if (pdsf_scan(payload, end - start, &set))', 'pdsf_scan(payload, end - start, &set);\n    if (0)'),
}


def passes(name, body):
    here = Path('mutants', name.replace(' ', '-')).resolve()
    (here / 'bin').mkdir(parents=True)
    (here / 'mutant.c').write_text(body)
    for policy, stage in ('audit', audit), ('enforce', enforce):
        subprocess.run(['cc', '-O2', '-w', '-c', '-ffreestanding', '-fno-pie', f'-I{stage}/src',
                        'mutant.c', '-o', 'mutant.o'], cwd=here, check=True)
        for stem in 'entry', 'diagnostic':
            exe = f'{stem}-{policy}'
            if stem == 'entry':
                for suffix in '', '.env':
                    (here / 'bin' / (exe + suffix)).symlink_to(Path('bin', exe + suffix).resolve())
            else:
                subprocess.run(['bash', link, exe, stage, fixture, harness, 'traps.txt', 'mutant.o'],
                               cwd=here, check=True)
    p = subprocess.run([sys.executable, '-B', tests, '-f'], capture_output=True, text=True,
                       env=os.environ | {'SF_BIN': str(here / 'bin')})
    return p.returncode == 0, p.stderr


MUTANTS = {n: m if isinstance(m[0], tuple) else (m,) for n, m in MUTANTS.items()}
bodies = {'unchanged': text}
for name, edits in MUTANTS.items():
    bodies[name] = text
    for old, new in edits:
        if text.count(old) != 1:
            sys.exit(f'{name}: {text.count(old)} matches')
        bodies[name] = bodies[name].replace(old, new)
with ThreadPoolExecutor(int(os.getenv('NIX_BUILD_CORES') or 1)) as pool:
    results = dict(zip(bodies, pool.map(passes, bodies, bodies.values())))
ok, log = results.pop('unchanged')
if not ok:
    sys.exit('the unchanged source fails when built this way\n' + log)
for name, (alive, log) in results.items():
    first = [x for x in log.splitlines() if x.startswith(('FAIL:', 'ERROR:'))][:1]
    print(f'{name}: ' + ('NOT noticed' if alive else f'noticed, {first}'))
sys.exit(1 if any(alive for alive, _ in results.values()) else 0)
