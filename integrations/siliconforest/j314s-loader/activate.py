# SPDX-License-Identifier: MIT
"""Select the T6000/J314s development platform in a private Aura tree only."""
from pathlib import Path

GATE = '    if (chip_id != T8103)\n        fail("this stage boots T8103 only (chip 0x%x)\\n", chip_id);\n'
CHECK = r'''#ifdef SF_J314S_DEVELOPMENT
    const char *platform_error = j314s_platform();
    if (platform_error)
        fail("J314s platform refused: %s\n", platform_error);
'''


def apply(path, anchor, replacement):
    source = path.read_text()
    header = '#include "pdsf.h"\n'
    for item in (header, anchor):
        if source.count(item) != 1 or 'j314s_platform(' in source:
            raise ValueError(f'{path}: unexpected loader source')
    text = source.replace(header, header + '#ifdef SF_J314S_DEVELOPMENT\n#include "sf_platform.h"\n#endif\n')
    path.write_text(text.replace(anchor, replacement))


if __name__ == '__main__':
    apply(Path('src/pdsf_boot.c'), GATE, CHECK + '#else\n' + GATE + '#endif\n')
    reader = Path('src/pdsf_file.c')
    if reader.exists():
        spec = '    snprintf(spec, sizeof(spec), "%s;" PDSF_KERNEL_FILE, partuuid);\n'
        apply(reader, spec, CHECK + '#endif\n' + spec)
