// SPDX-License-Identifier: MIT
// Linux user-mode test. The parser, loader, config and layout routines
// come from Aura's ARM64 loader.o, never a host rebuild of pdsf.c.
#include "pdsf.h"
#include <stdio.h>
#include <stdlib.h>

#define CHECK(x) do { if (!(x)) { fprintf(stderr, "failed: %s\n", #x); return 77; } } while (0)

int main(void)
{
    const size_t limit = 128u << 20;
    u8 *kc = malloc(limit);
    CHECK(kc);
    size_t n = fread(kc, 1, limit, stdin);
    CHECK(n > 4096 && n < limit && feof(stdin) && !ferror(stdin));
    const char *err = NULL;
    struct pdsf_macho m;
    CHECK(pdsf_macho_info(kc, 4096, &m, &err) < 0);
    CHECK(!pdsf_macho_info(kc, n, &m, &err));
    u64 size = m.vmax - m.vmin;
    CHECK(size <= limit && m.entry - m.vmin < size);
    u8 *image = malloc(size);
    CHECK(image && !pdsf_macho_load(kc, n, &m, image));

    const char config[] = "bootargs=-v rd=md0 cpus=10 sfcpuheld=1\n";
    struct pdsf_config cfg;
    int kind;
    CHECK(!pdsf_config_parse(config, sizeof(config)-1, &cfg, &err));
    CHECK(pdsf_root_check(cfg.bootargs, 0, "", &kind, &err) < 0);
    CHECK(!pdsf_root_check(cfg.bootargs, 1, "", &kind, &err) && kind == 1);
    CHECK(pdsf_cmdline_has(cfg.bootargs, "sfcpuheld=1"));
    CHECK(pdsf_cmdline_cpus(cfg.bootargs, PDSF_J314S_CPUS) == 10);
    CHECK(pdsf_cmdline_cpus(cfg.bootargs, PDSF_J293_CPUS) < 0);

    // Match the T6000 early-boot fixture. Reserve space only, no RAM root,
    // firmware, guest mappings or execution of the loaded bytes.
    const u64 base = 1ull << 40;
    struct pdsf_layout_in in = {
        .stage_top = base + 0xa123440, .reserve = (u64)cfg.reserve_mb << 20,
        .ram_end = base + (8ull << 30), .image_size = size,
        .devtree_size = 0x5c284, .adt_capacity = 0x60000, .sepfw_size = 0x5d8000,
        .preoslog_size = 0x40000, .tc_size = 0x58000, .ramdisk_size = 384ull << 20,
    };
    struct pdsf_layout l, reject;
    CHECK(!pdsf_layout(&in, &l));
    in.ram_end = l.top - 1;
    CHECK(pdsf_layout(&in, &reject) == -2);
    const u64 fields[] = { m.vmin, m.vmax, m.entry, m.segments,
        l.phys_base, l.virt_base, l.mem_size, l.guest_base, l.sepfw, l.preoslog,
        l.bootargs, l.adt, l.tc, l.ramdisk, l.top };
    CHECK(fwrite(fields, 1, sizeof fields, stdout) == sizeof fields);
    CHECK(fwrite(image, 1, size, stdout) == size && !fflush(stdout));
    return 0;
}
