// SPDX-License-Identifier: MIT
#include "aura-schema.h"
#include "soc.h"

// pdsf_cmdline_cpus uses the last cpus= token. For a handoff rehearsal,
// reject ambiguous CPU or hold directives before either consumer sees them.
static int directive_count(const char *args, const char *key)
{
    size_t n = strlen(key);
    int count = 0;
    while (*args) {
        while (*args == ' ') args++;
        const char *start = args;
        while (*args && *args != ' ') args++;
        if ((size_t)(args - start) >= n && !memcmp(start, key, n))
            count++;
    }
    return count;
}

int aura_offline_cpus(const char *board, u32 chip, u32 inventory, const char *args,
                      struct aura_cpu_plan *out)
{
    struct aura_cpu_plan plan = {0};
    if (!board || !args || !out)
        return -1;
    if (!strcmp(board, "J314s") && chip == T6000)
        plan.capacity = PDSF_J314S_CPUS;
    else if (!strcmp(board, "J293") && chip == T8103)
        plan.capacity = PDSF_J293_CPUS;
    else
        return -1;
    if (inventory != (1u << plan.capacity) - 1)
        return -2;
    int requested = pdsf_cmdline_cpus(args, plan.capacity);
    if (requested <= 0 || directive_count(args, "cpus=") != 1 ||
        directive_count(args, "sfcpuheld=") != (requested > 1) ||
        (requested > 1 && !pdsf_cmdline_has(args, "sfcpuheld=1")))
        return -3;
    plan.requested = requested;
    // hold_secondaries parks every available secondary, even with cpus=N
    // smaller than the inventory. A single-CPU boot skips that call entirely.
    if (requested > 1) {
        plan.hold_mask = inventory & ~1u;
        for (u32 cpu = 1; cpu < plan.capacity; ++cpu) {
            int offset = pdsf_ack_offset(cpu, plan.capacity);
            if (offset < 0 || (u64)offset + sizeof(u64) > PDSF_PAGE)
                return -4;
            plan.offset[cpu] = offset;
        }
    }
    *out = plan;
    return 0;
}
