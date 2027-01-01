# SPDX-License-Identifier: MIT
"""Cut the XNU code xnu_view.c runs out of the pinned source, unchanged but for includes.

  python3 cut.py XNU OUTPUT
"""
from pathlib import Path
import re
import sys

xnu, out = map(Path, sys.argv[1:])


def function(path, name):
    text = (xnu / path).read_text()
    found = re.findall(rf'^(?:\w[\w ]*\n){name}\(.*?^}}\n', text, re.M | re.S)
    if len(found) != 1:
        sys.exit(f'{path}: {len(found)} definitions of {name}')
    return found[0]


def whole(path):
    return re.sub(r'^#include .*\n', '', (xnu / path).read_text(), flags=re.M)


routines = 'osfmk/arm64/machine_routines.c'
text = (xnu / routines).read_text()
mpidr = re.findall(r'^#define MPIDR_(?:AFF[01]_\w+|C\w+_ID\(.*?) .*\n', (
    xnu / 'osfmk/arm64/proc_reg.h').read_text() + text, re.M)
board = (xnu / 'pexpert/pexpert/arm64/board_config.h').read_text()
board = board[board.index('#ifdef ARM64_BOARD_CONFIG_T6000'):]
files = {
    'device_tree_h': '#define __APPLE_API_PRIVATE\n' + whole('pexpert/pexpert/device_tree.h'),
    'device_tree': whole('pexpert/gen/device_tree.c'),
    'board': ''.join(re.findall(r'^#define MAX_CPU\w* .*\n', board[:board.index('#endif  /* ARM64_BOARD_CONFIG_T6000')], re.M)),
    'topology_h': whole('osfmk/arm/cpu_topology.h'),
    'topology': ''.join(mpidr) + '#define ML_READPROP_MANDATORY UINT64_MAX\n' + ''.join(
        function(routines, name) for name in ('ml_readprop', 'ml_read_reg_range', 'ml_is_boot_cpu',
                                              'ml_parse_cpu_topology')),
    'serial': function('pexpert/arm/pe_serial.c', 'get_serial_device_phandle'),
    'phystokv': function('osfmk/arm64/arm_vm_init.c', 'phystokv'),
}
for name, body in files.items():
    (out / f'xnu_{name}.inc').write_text(body)
