/* SPDX-License-Identifier: MIT */
/*
 * Last check of a J314s/T6000 handoff: the finished device tree and boot arguments, read the way
 * XNU reads them. It changes nothing and reads only the two buffers. NULL, or a fixed label
 * naming the check that refused.
 */
#ifndef J314S_TRANSFER_H
#define J314S_TRANSFER_H

#include "pdsf.h"
#include "xnuboot.h"

/* `adt`: the ba->devtree_size bytes the stage wrote at lay->adt. smp: every CPU node was kept. */
const char *j314s_transfer(const struct boot_args *ba, const struct pdsf_layout_in *in,
                           const struct pdsf_layout *lay, const u8 *adt, int smp);

#endif
