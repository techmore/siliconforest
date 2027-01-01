# SPDX-License-Identifier: MIT
"""Add the J314s transfer check to a build's private copy of pdsf_boot.c.

  python3 overlay.py PRIVATE_COPY

It runs on the finished tree and boot arguments, before any secondary CPU is started. Each anchor
must be unique, and the T8103 check and the firmware handoff must stay ahead of the call.
"""
from pathlib import Path
import sys

HEADER = '#include "handoff.h"\n'
GATE = '    if (chip_id != T8103)\n        fail("this stage boots T8103 only (chip 0x%x)\\n", chip_id);\n'
FINISH = '        const char *why = j314s_finish(&firmware, &lay, ba, cfg.display);\n'
CLEAN = '    dc_cvau_range((void *)lay.guest_base, lay.top - lay.guest_base);\n'
HOLD = '        if (j314s_hold_secondaries((u64)el2) != PDSF_J314S_CPUS - 1)\n'
CALL = '''    if (chip_id == T6000) {
        const char *why = j314s_transfer(ba, &in, &lay, (const u8 *)lay.adt, smp);
        if (why)
            fail("J314s transfer refused: %s\\n", why);
    }

'''


def overlay(text):
    if 'j314s_transfer(' in text:
        raise ValueError('the transfer check is already there')
    order = (HEADER, GATE, FINISH, CLEAN, HOLD)
    for anchor in order:
        if text.count(anchor) != 1:
            raise ValueError(f'expected one {anchor!r}')
    places = [text.index(anchor) for anchor in order]
    if places != sorted(places):
        raise ValueError('the T8103 check and the handoff must stay ahead of the transfer check')
    return text.replace(HEADER, HEADER + '#include "transfer.h"\n').replace(CLEAN, CALL + CLEAN)


if __name__ == '__main__':
    path = Path(sys.argv[1])
    try:
        path.write_text(overlay(path.read_text()))
    except ValueError as error:
        sys.exit(str(error))
