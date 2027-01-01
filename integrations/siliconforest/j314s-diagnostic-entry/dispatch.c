// SPDX-License-Identifier: MIT
/*
 * Lab only. Enter the stop-only J314s diagnostic from Aura's payload path.
 *
 * Aura calls this after its signature check and before the SiliconForest dispatcher. It either
 * returns, and the normal path continues to its own refusals, or ends in j314_stage, which
 * never returns. There is no result to mistake for a boot.
 */
#include "adt.h"
#include "pdsf.h"
#include "soc.h"
#include "utils.h"
#include "xnuboot.h"

#define J314S_BOARD 0x8
#define DRAM_BASE   (1ull << 40)
#define DRAM_LIMIT  (32ull << 30) /* as in diagnostic.c */
#define TREE_LIMIT  (4u << 20)
#define PAGE_MASK   0x3fffull

extern void j314_stage(const struct boot_args *ba) __attribute__((noreturn));

/* verified_end is NULL unless the last signature check was SECBOOT_VERIFIED. */
void j314s_diagnostic_entry(const u8 *payload, const u8 *verified_end)
{
    const struct boot_args *ba = &cur_boot_args;
    const u64 start = (u64)payload, end = (u64)verified_end;
    const u64 base = ba->phys_base, size = ba->mem_size, top = ba->top_of_kernel_data;
    const u64 virt = (u64)ba->devtree, tree = (u64)adt;
    struct pdsf_set set;

    if (chip_id != T6000 || board_id != J314S_BOARD || !payload || !verified_end)
        return;

    /* Usable RAM, then the payload and the tree inside it. Each step cannot wrap. */
    if (ba->revision < 1 || ba->revision > 3 || ((base | size) & PAGE_MASK) ||
        base < DRAM_BASE || base >= DRAM_BASE + DRAM_LIMIT ||
        size > DRAM_BASE + DRAM_LIMIT - base)
        return;
    if (top < base || top > base + size || start < base || end <= start || end > top)
        return;
    if (ba->devtree_size > TREE_LIMIT || ba->devtree_size > size ||
        virt < ba->virt_base || virt - ba->virt_base > size - ba->devtree_size)
        return;
    /* The tree Aura read the chip and board from must be the one the diagnostic will check. */
    if (tree != base + (virt - ba->virt_base) ||
        (tree < end && start < tree + ba->devtree_size))
        return;

    /* chip_id and board_id are exact 32-bit properties already. The model name must agree. */
    u32 len = 0;
    const char *target = adt_getprop(adt, 0, "target-type", &len);
    if (!target || len != sizeof("J314s") || memcmp(target, "J314s", sizeof("J314s")))
        return;

    /* A complete record list, all of it inside the verified bytes. Nothing in it is loaded. */
    if (pdsf_scan(payload, end - start, &set))
        return;

    printf("J314s lab: verified payload, entering the stop-only diagnostic\n");
    j314_stage(ba);
}
