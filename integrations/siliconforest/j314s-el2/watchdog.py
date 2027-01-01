# SPDX-License-Identifier: MIT
"""Keep the loader's own watchdog across Aura's hand-off, in a private copy of pdsf_boot.c.

  python3 watchdog.py PRIVATE_COPY

Apply after the j314s-hold and j314s-cpuargs overlays, which anchor on wdt_arm. Each anchor must be unique, and the
T8103 check must stay ahead of the new call.
"""
from pathlib import Path
import sys

GATE = '    if (chip_id != T8103)\n        fail("this stage boots T8103 only (chip 0x%x)\\n", chip_id);\n'
INCLUDE = '#include "xnuboot.h"\n'
OWN = '''static void wdt_arm(u64 base, u32 seconds)
{
    write32(base + WDT_CTL, 0);
    write32(base + WDT_COUNT, 0);
    write32(base + WDT_ALARM, seconds * WDT_HZ);
    write32(base + WDT_CTL, WDT_RESET_EN);
}

'''
CALL = '        wdt_arm(wdt_base, cfg.wdt);\n'
# Aura's function also reads the registers back, and takes the watchdog from wdt_disarm_boot.
NEW_CALL = '''        if (wdt_arm_seconds(cfg.wdt))
            fail("the watchdog was not armed\\n");
'''


def overlay(text):
    for anchor in (INCLUDE, OWN, GATE, CALL):
        if text.count(anchor) != 1:
            raise ValueError(f'expected one {anchor!r}')
    if not text.index(OWN) < text.index(GATE) < text.index(CALL):
        raise ValueError('the T8103 check must stay, ahead of the watchdog')
    return text.replace(INCLUDE, '#include "wdt.h"\n' + INCLUDE).replace(OWN, '').replace(CALL, NEW_CALL)


if __name__ == '__main__':
    path = Path(sys.argv[1])
    try:
        path.write_text(overlay(path.read_text()))
    except ValueError as error:
        sys.exit(str(error))
