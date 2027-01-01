/* SPDX-License-Identifier: MIT */
/* Linux process only, never part of a stage. stdin: struct input, the 0x480-byte boot_args as
 * firmware passed it, `extra` runtime ranges, then the Apple tree. Addresses are only numbers. */
#include "handoff.h"
#include <stdio.h>
#include <stdlib.h>

struct input {
    u64 stage_top, reserve, fixed_base, image_size, ramdisk_size, display, tamper, extra;
};

#define STEP(x) do { const char *why = (x); if (why) { printf("REFUSED %s\n", why); return 77; } } while (0)

int main(void)
{
    static struct j314s_firmware fw;
    static u8 bytes[(4u << 20) + 1];
    struct input in;
    struct boot_args ba, out;
    u64 extra[32];

    if (fread(&in, sizeof in, 1, stdin) != 1 || fread(&ba, sizeof ba, 1, stdin) != 1 ||
        in.extra > 16 || fread(extra, 16, in.extra, stdin) != in.extra)
        return 2;
    size_t n = fread(bytes, 1, sizeof bytes, stdin);
    if (ferror(stdin) || n == sizeof bytes)
        return 2;
    /* Exact allocation, so a sanitizer sees any read past the tree. */
    static u8 *adt;
    adt = malloc(n ? n : 1);
    if (!adt)
        return 2;
    memcpy(adt, bytes, n);

    STEP(j314s_read(&ba, adt, n, &fw));
    free(adt);
    for (u64 i = 0; i < in.extra; i++)
        STEP(j314s_reserve(&fw, extra[2 * i], extra[2 * i + 1]));
    struct pdsf_layout l;
    struct pdsf_layout_in li = {
        .stage_top = in.stage_top, .reserve = in.reserve, .fixed_base = in.fixed_base,
        .ram_end = fw.ram.end, .image_size = in.image_size, .devtree_size = n,
        .adt_capacity = (n + 1024 + PDSF_PAGE - 1) & ~(PDSF_PAGE - 1),
        .sepfw_size = fw.sepfw.end - fw.sepfw.base, .tc_size = fw.tc.end - fw.tc.base,
        .preoslog_size = fw.preoslog.end - fw.preoslog.base, .ramdisk_size = in.ramdisk_size,
    };
    STEP(j314s_place(&fw, &li, &l));

    /* The same assignments pdsf_boot_records makes */
    out = ba;
    out.phys_base = l.phys_base;
    out.virt_base = l.virt_base;
    out.mem_size = l.mem_size;
    out.top_of_kernel_data = l.top;
    out.devtree = (void *)(l.virt_base + l.adt - l.phys_base);
    out.devtree_size = n;
    out.video.display = in.display;
    /* 1..6: one Boot_Video word, 7..12: one layout field. The check has to notice. */
    u64 *video[] = {&out.video.base, &out.video.display, &out.video.stride,
                    &out.video.width, &out.video.height, &out.video.depth};
    if (in.tamper >= 1 && in.tamper <= 6)
        ++*video[in.tamper - 1];
    switch (in.tamper) {
        case 7: out.phys_base = ba.phys_base; break;
        case 8: out.mem_size = ba.mem_size; break;
        case 9: out.virt_base = ba.virt_base; break;
        case 10: out.top_of_kernel_data = ba.top_of_kernel_data; break;
        case 11: out.devtree = ba.devtree; break;
        case 12: out.devtree_size = l.tc - l.adt + 1; break;
    }
    STEP(j314s_finish(&fw, &l, &out, in.display));

    printf("OK %u %u\n", fw.count, fw.outside_dram);
    for (u32 i = 0; i < fw.count; i++)
        printf("%lx %lx\n", fw.range[i].base, fw.range[i].end);
    const u64 f[] = {l.phys_base, l.virt_base, l.mem_size, l.guest_base, l.sepfw, l.preoslog,
                     l.bootargs, l.adt, l.tc, l.ramdisk, l.top};
    for (u32 i = 0; i < sizeof f / sizeof *f; i++)
        printf("%lx%c", f[i], i == 10 ? '\n' : ' ');
    for (u32 i = 0; i < sizeof out; i++)
        printf("%02x", ((u8 *)&out)[i]);
    puts("");
    return 0;
}
