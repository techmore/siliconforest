# SPDX-License-Identifier: MIT
"""Apply the handoff calls to the build's private copy of pdsf_boot.c. Each anchor must be unique."""
from pathlib import Path
import sys

path = Path(sys.argv[1])
text = path.read_text()
GATE = '    if (chip_id != T8103)\n        fail("this stage boots T8103 only (chip 0x%x)\\n", chip_id);\n'


def replace(old, new):
    global text
    if text.count(old) != 1:
        sys.exit(f'expected one {old!r}')
    text = text.replace(old, new)


replace('#include "pdsf.h"\n', '#include "pdsf.h"\n#include "handoff.h"\n')
replace('    ret = pdsf_layout(&in, &lay);\n', '''    static struct j314s_firmware firmware;
    if (chip_id == T6000) {
        const char *why = j314s_read(&cur_boot_args, adt, adt_size, &firmware);
        for (size_t i = 0; !why && i < mcc_carveout_count; i++)
            why = j314s_reserve(&firmware, mcc_carveouts[i].base, mcc_carveouts[i].size);
        if (!why)
            why = j314s_place(&firmware, &in, &lay);
        if (why)
            fail("J314s handoff refused: %s\\n", why);
        ret = 0;
    } else {
        ret = pdsf_layout(&in, &lay);
    }
''')
replace('    ba->video.display = cfg.display;\n', '''    ba->video.display = cfg.display;
    if (chip_id == T6000) {
        const char *why = j314s_finish(&firmware, &lay, ba, cfg.display);
        if (why)
            fail("J314s boot arguments refused: %s\\n", why);
    }
''')
if text.count(GATE) != 1 or text.index(GATE) > text.index('j314s_read('):
    sys.exit('the T8103 check must stay, ahead of the handoff')
path.write_text(text)
