/* SPDX-License-Identifier: MIT */
/* Included by ../j314s-m1n1/harness.c as hold.inc, in the same unit as smp.c. HOLD_FAULT names
 * one fault to inject around the real calls. strict.inc itself comes from the overlaid source. */
#include <stdlib.h>
#include "finish.inc"

static bool fault(const char *name)
{
    const char *value = getenv("HOLD_FAULT");
    return value && !strcmp(value, name);
}
static u64 *slot9(u64 page) { return (u64 *)(page + PDSF_ACK_BASE + 9 * sizeof(u64)); }

static int host_start(void)
{
    int ret = smp_start_secondaries();
    if (fault("lost-core")) /* startup reports success, the core is gone */
        spin_table[6].flag = 0;
    return ret;
}
static int host_call(int cpu, void *f, u64 a, u64 b, u64 c, u64 d)
{
    int ret = smp_call4(cpu, f, a, b, c, d);
    if (cpu == 9 && fault("wrong-ack"))
        *slot9(b) = d - 1;
    if (cpu == 9 && fault("redirected"))
        spin_table[9].args[2] -= sizeof(u64);
    return ret;
}
static int host_finish(int cpu, u64 entry, u64 reg, u64 base, u64 slot, u64 magic)
{
    if (cpu == 9 && fault("ack-lost"))
        *(u64 *)slot = 0;
    if (cpu == 9 && fault("unretired"))
        return 0;
    return sf_finish_hold(cpu, entry, reg, base, slot, magic);
}
#define smp_start_secondaries host_start
#define smp_call4             host_call
#define sf_finish_hold        host_finish
#include "strict.inc"
#undef smp_start_secondaries
#undef smp_call4
#undef sf_finish_hold

static int hold_secondaries(u64 page)
{
    if (fault("stale-ack"))
        *slot9(page) = 0x50444e4200000009ull;
    if (fault("busy"))
        spin_table[3].target = 1;
    if (fault("bad-page"))
        return j314s_hold_secondaries(page + 0x1000);
    int ret = j314s_hold_secondaries(page);
    if (fault("twice"))
        return ret == PDSF_J314S_CPUS - 1 ? j314s_hold_secondaries(page) : -99;
    return ret;
}
