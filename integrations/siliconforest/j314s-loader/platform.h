/* SPDX-License-Identifier: MIT */
#ifndef SF_J314S_PLATFORM_H
#define SF_J314S_PLATFORM_H

#include "adt.h"
#include "handoff.h"
#include "soc.h"

/* Both entry points must reject a different board before any loader allocation.
 * Use the same bounded ADT parser and exact board checks as final placement. */
static inline const char *j314s_platform(void)
{
    static struct j314s_firmware fw;
    if (chip_id != T6000)
        return "CHIP";
    return j314s_read(&cur_boot_args, adt, cur_boot_args.devtree_size, &fw);
}

#endif
