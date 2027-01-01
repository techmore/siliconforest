/* SPDX-License-Identifier: MIT */
/* What Aura's nvme.c needs on Linux beyond the stand-in for the pinned m1n1. */
#ifndef J314S_TRANSPORT_HOST_H
#define J314S_TRANSPORT_HOST_H
#include "nvme-host.h"

#define T8132 0x8132
#define T8142 0x8142
#define T8152 0x8152
#define T6040 0x6040
#define T6041 0x6041
#define T6050 0x6050
#define ARRAY_SIZE(s) (sizeof(s) / sizeof((s)[0]))
#define min(a, b)     (((a) < (b)) ? (a) : (b))
#define max(a, b)     (((a) > (b)) ? (a) : (b))

u64 get_ticks(void);
static inline u64 ticks_to_usecs(u64 t) { return t; }
static inline u64 ticks_to_msecs(u64 t) { return t / 1000; }
#endif
