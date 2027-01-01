// SPDX-License-Identifier: MIT
// Linux ARM64 userspace only. This file never goes into Aura's Makefile.
#include "xnuboot.h"
#include "aura-schema.h"
#include "tinf.h"
#include "log_print.h"
#include <stdio.h>
#include <stdlib.h>

struct boot_args cur_boot_args;
u32 chip_id = 0x6000;
extern int aura_pdsf_start(const u8 *, const u8 *);
static int gate;

int debug_printf(const char *format, ...)
{
    va_list args;
    va_start(args, format);
    char buffer[LOG_CAP];
    format = log_format(format, &args, buffer);
    gate += strstr(format, "this stage boots T8103 only") != NULL;
    int result = vfprintf(stderr, format, args);
    va_end(args);
    return result;
}

#define CHECK(test, reason) do { if (!(test)) { fprintf(stderr, "blocked: %s\n", reason); return 77; } } while (0)

#include "aura-md0.h"

int main(int argc, char **argv)
{
    int md0 = argc == 3 && !strcmp(argv[1], "--j314s-md0");
    CHECK(md0 || (argc == 2 && !strcmp(argv[1], "--j314s-lab")), "explicit lab mode required");
    static u8 incoming[0x5c284];
    if (md0)
        CHECK(fread(incoming, 1, sizeof incoming, stdin) == sizeof incoming, "missing ADT");
    const size_t limit = 128u << 20;
    u8 *records = malloc(limit);
    CHECK(records, "allocation");
    size_t n = fread(records, 1, limit, stdin);
    CHECK(n >= sizeof(struct pdsf_record) && n < limit && feof(stdin) && !ferror(stdin), "input size");

    // As in startup-test, supply a test extent at the post-verification
    // boundary. The real T8103-only rejection must execute before inspection.
    cur_boot_args.phys_base = (u64)records;
    cur_boot_args.mem_size = n;
    cur_boot_args.top_of_kernel_data = (u64)records + n;
    CHECK(aura_pdsf_start(records, records + n) < 0 && gate == 1, "startup gate");

    struct pdsf_set set;
    CHECK(!pdsf_scan(records, n, &set) && set.end == records + n, "record extent");
    const struct pdsf_item *config = &set.item[PDSF_CONFIG], *kc = &set.item[PDSF_KERNEL];
    const struct pdsf_item *rd = &set.item[PDSF_RAMDISK];
    CHECK(config->present && !config->flags && kc->present && kc->flags == PDSF_F_GZIP &&
          rd->present == md0 && (!md0 || rd->flags == PDSF_F_GZIP), "unexpected record set");
    for (int t = PDSF_CONFIG; t <= (md0 ? PDSF_RAMDISK : PDSF_KERNEL); t++) {
        const struct pdsf_item *item = &set.item[t];
        CHECK(item->raw <= (t == PDSF_RAMDISK ? 384u << 20 : limit) && item->stored <= limit, "record size");
        CHECK(tinf_crc32(item->data, item->stored) == item->crc32, "record CRC");
    }

    const char *err = NULL;
    struct pdsf_config cfg;
    CHECK(!pdsf_config_parse((const char *)config->data, config->stored, &cfg, &err), "config");
    struct aura_cpu_plan plan;
    CHECK(!aura_offline_cpus("J314s", chip_id, 0x3ff, cfg.bootargs, &plan) &&
          plan.requested == 10 && plan.hold_mask == 0x3fe, "J314s CPU plan");
    int kind;
    if (md0) {
        CHECK(!pdsf_root_check(cfg.bootargs, 1, "", &kind, &err) && kind == 1, "RAM root");
        CHECK(!cfg.have_seed && rd->raw % PDSF_PAGE == 0, "RAM root alignment or fixed seed");
    } else {
        CHECK(pdsf_root_check(cfg.bootargs, 0, "", &kind, &err) < 0 && !kind, "unexpected root");
        fprintf(stderr, "root unavailable: %s\n", err);
    }

    unsigned int raw = kc->raw, stored = kc->stored;
    u8 *kernel = malloc(raw);
    CHECK(kernel && tinf_gzip_uncompress(kernel, &raw, kc->data, &stored) == TINF_OK &&
          raw == kc->raw && stored == kc->stored, "gzip");
    struct pdsf_macho m;
    CHECK(!pdsf_macho_info(kernel, raw, &m, &err) && m.vmax - m.vmin <= limit &&
          m.entry - m.vmin < m.vmax - m.vmin, "Mach-O");
    // Firmware and trust cache are size reservations only. The md0 case
    // computes top from the real record as the physical loader would.
    const u64 base = 1ull << 40;
    struct pdsf_layout_in in = {
        .stage_top = base + 0xa123440, .reserve = (u64)cfg.reserve_mb << 20,
        .fixed_base = cfg.xnu_base, .ram_end = base + (8ull << 30), .image_size = m.vmax - m.vmin,
        .devtree_size = 0x5c284, .adt_capacity = 0x60000, .sepfw_size = 0x5d8000,
        .preoslog_size = 0x40000, .tc_size = 0x58000, .ramdisk_size = md0 ? rd->raw : 384ull << 20,
    };
    struct pdsf_layout l;
    CHECK(!pdsf_layout(&in, &l), "layout");
    const u64 fields[] = {m.vmin, m.vmax, m.entry, m.segments,
        l.phys_base, l.virt_base, l.mem_size, l.guest_base, l.sepfw, l.preoslog,
        l.bootargs, l.adt, l.tc, l.ramdisk, l.top};
    if (md0) {
        CHECK(check_md0(argv[2], rd, &cfg, &in, &l, incoming, kernel, raw, &m, fields, sizeof fields) == 0,
              "RAM handoff");
        free(kernel);
        free(records);
        return 0;
    }
    CHECK(fwrite(fields, 1, sizeof fields, stdout) == sizeof fields &&
          fwrite(kernel, 1, raw, stdout) == raw && !fflush(stdout), "output");
    free(kernel);
    free(records);
    return 0;
}
