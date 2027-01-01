// SPDX-License-Identifier: MIT
#pragma once
#include "pdsf.h"

// Offline inventory, not a board authorization or a CPU start request.
struct aura_cpu_plan {
    u32 capacity, requested, hold_mask;
    u32 offset[PDSF_J314S_CPUS];
};

int aura_offline_cpus(const char *board, u32 chip, u32 inventory, const char *args,
                      struct aura_cpu_plan *out);
