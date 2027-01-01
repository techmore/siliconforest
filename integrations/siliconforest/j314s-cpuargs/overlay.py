# SPDX-License-Identifier: MIT
"""Give T6000 its ten-CPU argument check in a build's private copy of pdsf_boot.c.

  python3 overlay.py PRIVATE_COPY

Apply ../j314s-hold/overlay.py first. Each anchor must be unique, and the T8103 check must
stay ahead of the new code.
"""
from pathlib import Path
import sys

CPUARGS = Path(__file__).with_name('cpuargs.inc')
GATE = '    if (chip_id != T8103)\n        fail("this stage boots T8103 only (chip 0x%x)\\n", chip_id);\n'
ENTRY = 'int pdsf_boot_records('
NEXT = 'static void wdt_arm(u64 base, u32 seconds)\n'
LIMIT = '''    cpus = pdsf_cmdline_cpus(cfg.bootargs, PDSF_J293_CPUS);
    if (cpus < 0)
        fail("bootargs: cpus= is 1..8\\n");
'''
# The release routine cannot hold CPUs 8 and 9, so ten CPUs need the strict hold.
HOLD = '        if (j314s_hold_secondaries((u64)el2) != PDSF_J314S_CPUS - 1)\n'
NEW_LIMIT = '''    if (chip_id == T6000) {
        cpus = j314s_cmdline_cpus(cfg.bootargs);
        if (cpus < 0)
            fail("J314s bootargs: one cpus=1..10, one sfcpuheld=1 above one cpu, no cpumask\\n");
    } else {
        cpus = pdsf_cmdline_cpus(cfg.bootargs, PDSF_J293_CPUS);
        if (cpus < 0)
            fail("bootargs: cpus= is 1..8\\n");
    }
'''


def overlay(text, cpuargs):
    order = (NEXT, ENTRY, GATE, LIMIT, HOLD)
    for anchor in order:
        if text.count(anchor) != 1:
            raise ValueError(f'expected one {anchor!r}')
    places = [text.index(anchor) for anchor in order]
    if places != sorted(places):
        raise ValueError('the T8103 check must stay, ahead of the CPU arguments and the hold')
    return text.replace(NEXT, cpuargs + '\n' + NEXT).replace(LIMIT, NEW_LIMIT)


if __name__ == '__main__':
    path = Path(sys.argv[1])
    try:
        path.write_text(overlay(path.read_text(), CPUARGS.read_text()))
    except ValueError as error:
        sys.exit(str(error))
