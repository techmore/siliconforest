# SPDX-License-Identifier: MIT
"""Bound the heap in a build's private Aura tree. Run in the tree after the handoff overlay and
t6000-stage/adapt_reader.py. Each anchor must be unique, and the T8103 check must stay ahead."""
from pathlib import Path

GATE = '    if (chip_id != T8103)\n        fail("this stage boots T8103 only (chip 0x%x)\\n", chip_id);\n'
SCRATCH = '        void *scratch = heapblock_alloc_aligned(set.item[PDSF_KERNEL].raw, PDSF_PAGE);\n'
COLLECTION = "    /* The collection, inflated into m1n1's own heap when it travelled compressed */\n"
EL2 = '    u8 *el2 = memalign(EL2_PAGE, EL2_PAGE);\n'


def edit(name, *changes):
    path = Path(name)
    text = path.read_text()
    for old, new in changes:
        if text.count(old) != 1:
            raise SystemExit(f'{name}: expected one {old!r}')
        text = text.replace(old, new)
    path.write_text(text)
    return text


text = edit(
    'src/pdsf_boot.c',
    ('#include "handoff.h"\n', '#include "handoff.h"\n#include "sf_heap.h"\n'),
    (COLLECTION, '    if (sf_heap_open())\n        return -1;\n' + COLLECTION),
    (SCRATCH, '''        if (!sf_heap_fits(set.item[PDSF_KERNEL].raw + PDSF_PAGE))
            fail("no heap for the inflated collection (%lu bytes)\\n", set.item[PDSF_KERNEL].raw);
''' + SCRATCH),
    (EL2, '    if (!sf_heap_fits(0))\n        fail("no heap for the EL2 page\\n");\n' + EL2))
if text.count(GATE) != 1 or text.index(GATE) > text.index('sf_heap_open('):
    raise SystemExit('the T8103 check must stay, ahead of the heap')
edit('src/pdsf_file.c',
     ('#include "secboot.h"\n', '#include "secboot.h"\n#include "sf_heap.h"\n'),
     ('    if (!nvme_init())\n', '    if (sf_heap_open())\n        return -1;\n    if (!nvme_init())\n'))
edit('rust/src/chainload.rs',
     ('    let mut buf = Vec::new();\n    buf.try_reserve_exact(size)',
      '''    // try_reserve_exact cannot fail here: dlmalloc panics at the heap's limit.
    extern "C" {
        fn sf_heap_fits(size: c_size_t) -> bool;
    }
    if !unsafe { sf_heap_fits(size) } {
        return Err(Error::OutOfMemory);
    }
    let mut buf = Vec::new();
    buf.try_reserve_exact(size)'''))
edit('Makefile', ('BUILD_OBJS :=', 'OBJECTS += sf_heap.o\nBUILD_OBJS :='))
