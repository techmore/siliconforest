/* SPDX-License-Identifier: MIT */
/* Linux user-mode stand-in for the Aura headers that contain Arm system code or come from
 * its C library. The driver sources and all their other headers are the pinned ones. */
#ifndef J314S_SHUTDOWN_HOST_H
#define J314S_SHUTDOWN_HOST_H
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "soc.h"
#include "types.h"

#define USEC_PER_SEC      1000000L
#define ARRAY_SIZE(s)     (sizeof(s) / sizeof((s)[0]))
#define min(a, b)         (((a) < (b)) ? (a) : (b))
#define max(a, b)         (((a) > (b)) ? (a) : (b))
#define ALIGN_UP(x, a)    (((x) + ((a) - 1)) & ~((u64)(a) - 1))
#define ALIGN_DOWN(x, a)  ((x) & ~((u64)(a) - 1))
#define printf(...)       fprintf(stderr, __VA_ARGS__)
#define debug_printf(...) fprintf(stderr, __VA_ARGS__)
#define dma_wmb()         __sync_synchronize()
#define dma_rmb()         __sync_synchronize()
#define dc_civac_range(p, n) ((void)(p), (void)(n))
#define dc_cvac_range(p, n)  ((void)(p), (void)(n))

/* Every buffer the driver shares with ANS. Freed ones are never reused. */
void *fake_memalign(size_t align, size_t size);
void fake_free(void *p);
#define memalign fake_memalign
#define free     fake_free

extern u32 chip_id;
extern u64 ram_base, mem_size_actual;

u32 read32(u64 a);
u64 read64(u64 a);
void write32(u64 a, u32 v);
void write64(u64 a, u64 v);
static inline void write64_lo_hi(u64 a, u64 v) { write32(a, v), write32(a + 4, v >> 32); }
static inline void mask32(u64 a, u32 c, u32 s) { write32(a, (read32(a) & ~c) | s); }
static inline void set32(u64 a, u32 v) { mask32(a, 0, v); }
static inline void clear32(u64 a, u32 v) { mask32(a, v, 0); }

u64 get_ticks(void);
void udelay(u32 us);
static inline u64 ticks_to_usecs(u64 t) { return t; }
static inline u64 ticks_to_msecs(u64 t) { return t / 1000; }
static inline u64 timeout_calculate(u32 us) { return get_ticks() + us; }
bool timeout_expired(u64 timeout);
static inline int poll32(u64 a, u32 mask, u32 want, u32 us)
{
    u64 timeout = timeout_calculate(us);
    do {
        if ((read32(a) & mask) == want)
            return 0;
    } while (!timeout_expired(timeout));
    return -1;
}
#endif
