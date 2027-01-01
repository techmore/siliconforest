/* SPDX-License-Identifier: MIT */
/* Linux user-mode stand-in for the m1n1 headers nvme.c includes that contain
 * Arm system code. asc.h, rtkit.h, sart.h, pmgr.h, nvme.h and types.h are real. */
#ifndef J314S_NVME_HOST_H
#define J314S_NVME_HOST_H
#include <assert.h>
#include <malloc.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "types.h"

#define T8140        0x8140
#define USEC_PER_SEC 1000000L
#define printf(...)  fprintf(stderr, __VA_ARGS__)

extern u32 chip_id;
extern void *adt;
int adt_path_offset(const void *adt, const char *path);
int adt_path_offset_trace(const void *adt, const char *path, int *offsets);
const void *adt_getprop(const void *adt, int node, const char *name, u32 *len);
const void *adt_get_property(const void *adt, int node, const char *name);
int adt_getprop_copy(const void *adt, int node, const char *name, void *out, size_t len);
bool adt_is_compatible(const void *adt, int node, const char *name);
int adt_get_reg(const void *adt, int *path, const char *prop, int idx, u64 *addr, u64 *size);
#define ADT_GETPROP(adt, node, name, val) adt_getprop_copy(adt, node, name, val, sizeof(*(val)))

u32 read32(u64 address);
void write32(u64 address, u32 value);
static inline void write64_lo_hi(u64 a, u64 v) { write32(a, v), write32(a + 4, v >> 32); }
static inline void mask32(u64 a, u32 c, u32 s) { write32(a, (read32(a) & ~c) | s); }
static inline void set32(u64 a, u32 v) { mask32(a, 0, v); }
static inline void clear32(u64 a, u32 v) { mask32(a, v, 0); }
static inline int poll32(u64 a, u32 mask, u32 want, u32 us)
{
    (void)us;
    return (read32(a) & mask) == want ? 0 : -1;
}
u64 timeout_calculate(u32 us);
bool timeout_expired(u64 timeout);
#define dma_wmb() __sync_synchronize()
#define dma_rmb() __sync_synchronize()
#endif
