/* SPDX-License-Identifier: MIT */
/* Offline lab only. Bounds Aura's heap on a J314s before the payload file is read. */
#ifndef SF_HEAP_H
#define SF_HEAP_H
#include "types.h"

/* 0, or -1 after printing why. Nothing is allocated. Safe to call again. */
int sf_heap_open(void);
/* Whether `size` bytes fit, with SF_HEAP_WORK left for everything small. Always true when the
 * heap has no limit, which is Aura's own state on other chips. */
bool sf_heap_fits(size_t size);
#endif
