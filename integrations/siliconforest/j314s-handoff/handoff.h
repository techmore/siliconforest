/* SPDX-License-Identifier: MIT */
/*
 * J314s/T6000 handoff planning from what the firmware passed to this boot: its boot_args and
 * its Apple device tree. Nothing here reads a device or a physical address. Every function
 * returns NULL, or a fixed label naming the check that refused.
 */
#ifndef J314S_HANDOFF_H
#define J314S_HANDOFF_H

#include "pdsf.h"
#include "xnuboot.h"

#define J314S_MAX_RANGES 192

struct j314s_range {
    u64 base, end; /* end is exclusive */
};

struct j314s_firmware {
    struct boot_video video;
    struct j314s_range dram;   /* /chosen dram-base, dram-size */
    struct j314s_range ram;    /* boot_args phys_base, mem_size */
    struct j314s_range vram;   /* /vram reg[0] */
    struct j314s_range usable; /* carveout region-id-24, or empty when the tree has none */
    struct j314s_range sepfw, tc, preoslog;
    u64 data_top, adt_size;
    u32 count, outside_dram;
    struct j314s_range range[J314S_MAX_RANGES]; /* rounded outward to 16 KiB */
};

/* `adt` holds the `size` bytes ba->devtree points to */
const char *j314s_read(const struct boot_args *ba, const u8 *adt, u64 size,
                       struct j314s_firmware *fw);
/* A range known at run time only, e.g. a memory controller window */
const char *j314s_reserve(struct j314s_firmware *fw, u64 base, u64 size);
/* pdsf_layout, above every firmware range that lies in the memory XNU would be given */
const char *j314s_place(const struct j314s_firmware *fw, const struct pdsf_layout_in *in,
                        struct pdsf_layout *out);
/* The finished page: firmware's Boot_Video with only the display mode chosen by the stage */
const char *j314s_finish(const struct j314s_firmware *fw, const struct pdsf_layout *lay,
                         const struct boot_args *ba, u32 display);

#endif
