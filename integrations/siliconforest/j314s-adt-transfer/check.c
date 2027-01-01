/* SPDX-License-Identifier: MIT */
/* Linux process only: transfer.c under the sanitizers. Each case on stdin is u32 tree size, u32
 * smp, pdsf_layout_in, pdsf_layout, boot_args, tree. One label per line, or OK. */
#include "transfer.h"
#include <stdio.h>
#include <stdlib.h>

int main(void)
{
    struct { u32 size, smp; struct pdsf_layout_in in; struct pdsf_layout lay; struct boot_args ba; } c;
    while (fread(&c, sizeof c, 1, stdin) == 1) {
        u8 *adt = malloc(c.size); /* exact, so that a read past the tree is seen */
        if (!adt || fread(adt, 1, c.size, stdin) != c.size)
            return 2;
        const char *why = j314s_transfer(&c.ba, &c.in, &c.lay, adt, c.smp);
        puts(why ? why : "OK");
        free(adt);
    }
    return 0;
}
