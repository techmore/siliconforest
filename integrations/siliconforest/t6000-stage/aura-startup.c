// SPDX-License-Identifier: MIT
// Lab-only stage 2 dispatcher. The authenticated extent and the incoming
// boot arguments independently bound every byte visible to pdsf_scan.
#include "pdsf.h"
#include "xnuboot.h"

int aura_pdsf_start(const u8 *payload, const u8 *verified_end)
{
    const u64 start = (u64)payload, end = (u64)verified_end;
    const u64 base = cur_boot_args.phys_base, size = cur_boot_args.mem_size;
    const u64 top = cur_boot_args.top_of_kernel_data;
    if (!payload)
        return 1;
    if (base + size < base || top > base + size || start < base || start > top)
        return -1;
    if (top - start < sizeof(u32))
        return 1;
    u32 magic;
    memcpy(&magic, payload, sizeof magic);
    if (magic != PDSF_MAGIC)
        return 1;
    if (end <= start || end > top || end - start < sizeof(struct pdsf_record))
        return -1;
    // Never fall through to the ordinary parser for a recognized record,
    // including a damaged list or a refusal at the production chip gate.
    return pdsf_boot_records(payload, end - start, 1) == 0 ? 0 : -1;
}
