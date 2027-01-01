# SPDX-License-Identifier: MIT
"""Add the strict J314s hold to a build's private copy of pdsf_boot.c.

  python3 overlay.py PRIVATE_COPY

Each anchor must be unique, and the T8103 check must stay ahead of the call.
"""
from pathlib import Path
import sys

STRICT = Path(__file__).with_name('strict.inc')
GATE = '    if (chip_id != T8103)\n        fail("this stage boots T8103 only (chip 0x%x)\\n", chip_id);\n'
ENTRY = 'int pdsf_boot_records('
NEXT = 'static void wdt_arm(u64 base, u32 seconds)\n'
CALL = '    if (smp && hold_secondaries((u64)el2) < 0)\n        return -1;\n'
STRICT_CALL = '''    if (smp && chip_id == T6000) {
        if (j314s_hold_secondaries((u64)el2) != PDSF_J314S_CPUS - 1)
            return -1;
    } else if (smp && hold_secondaries((u64)el2) < 0)
        return -1;
'''


def overlay(text, strict):
    for anchor in (GATE, ENTRY, NEXT, CALL):
        if text.count(anchor) != 1:
            raise ValueError(f'expected one {anchor!r}')
    if not text.index(NEXT) < text.index(ENTRY) < text.index(GATE) < text.index(CALL):
        raise ValueError('the T8103 check must stay, ahead of the hold')
    return text.replace(NEXT, strict + '\n' + NEXT).replace(CALL, STRICT_CALL)


if __name__ == '__main__':
    path = Path(sys.argv[1])
    try:
        path.write_text(overlay(path.read_text(), STRICT.read_text()))
    except ValueError as error:
        sys.exit(str(error))
