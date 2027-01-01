/* SPDX-License-Identifier: MIT */
/*
 * Aura starts its heap at top_of_kernel_data and gives it no limit, and its allocators panic at a
 * limit instead of failing. So: move the heap above every firmware range the handoff knows, the
 * same floor j314s_place() uses for XNU, end it at the end of usable RAM, and let callers ask
 * before a large allocation.
 */
#include "sf_heap.h"
#include "adt.h"
#include "handoff.h"
#include "heapblock.h"
#include "mcc.h"
#include "soc.h"
#include "utils.h"
#include "xnuboot.h"

/* NVMe queues, the file reader's 2 MiB of buffers, ANS's RTKit buffers and the EL2 page */
#define SF_HEAP_WORK (8ul << 20)

bool sf_heap_fits(size_t size)
{
    return size <= SIZE_MAX - SF_HEAP_WORK && heapblock_malloc_fits(size + SF_HEAP_WORK);
}

static const char *plan(const struct j314s_firmware *fw, u64 *base, u64 *limit)
{
    /* Ranges are rounded to pages, so one may seem to reach into the heap's first page. */
    const u64 used = (heapblock_start() + PDSF_PAGE - 1) & ~(PDSF_PAGE - 1);
    const u64 high = heapblock_high_water();

    *base = high;
    *limit = fw->ram.end;
    if (fw->usable.end && fw->usable.end < *limit)
        *limit = fw->usable.end;
    for (u32 i = 0; i < fw->count; i++) {
        const struct j314s_range *r = &fw->range[i];

        if (r->base < high && r->end > used)
            return "HEAP_OVER_FIRMWARE"; /* Aura's startup already wrote there */
        if (r->base < *limit && r->end > *base)
            *base = r->end;
    }
    return *base < *limit ? NULL : "NO_HEAP";
}

int sf_heap_open(void)
{
    static struct j314s_firmware fw;
    static u64 limit; /* set once the heap has moved; the firmware's tree does not change */
    u64 base;

    if (chip_id != T6000)
        return 0;
    if (limit) {
        /* An earlier attempt left the heap's limit at the place it chose for XNU. */
        heapblock_set_limit((void *)limit);
        if (sf_heap_fits(0))
            return 0;
        printf("PDSF: J314s heap refused: NO_HEAP\n");
        return -1;
    }
    const char *why = j314s_read(&cur_boot_args, adt, cur_boot_args.devtree_size, &fw);
    for (size_t i = 0; !why && i < mcc_carveout_count; i++)
        why = j314s_reserve(&fw, mcc_carveouts[i].base, mcc_carveouts[i].size);
    if (!why)
        why = plan(&fw, &base, &limit);
    if (!why) {
        heapblock_set_limit((void *)limit);
        if (!heapblock_raise_base(base) || !sf_heap_fits(0))
            why = "NO_HEAP";
    }
    if (why) {
        limit = 0;
        printf("PDSF: J314s heap refused: %s\n", why);
        return -1;
    }
    return 0;
}
