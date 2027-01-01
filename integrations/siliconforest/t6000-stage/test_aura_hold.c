// SPDX-License-Identifier: MIT
// Host model for the Aura adapter. No guest address is ever dereferenced.
#include <assert.h>
#include <stdio.h>
#include "pdsf.h"

enum { MAX_CPUS = 16, T8103 = 0x8103, T6000 = 0x6000 };
static int chip_id = T6000, boot_cpu_idx;
static struct { int valid; u64 impl_reg; } cpu_info[MAX_CPUS];
static struct spin_table { u64 mpidr, flag, target, args[4], retval; } calls[MAX_CPUS];
static struct spin_table *spin_table = calls;
static u64 address, word;
static int reads;
static u64 read64(u64 at)
{
    assert(at == address);
    reads++;
    return word;
}
#define sysop(op) ((void)0)
#include "aura-hold.inc"

// Set both the recorded dispatch and the arguments to the same values.
// Internally consistent but malformed metadata must fail before a read.
static void dispatch(int cpu, u64 base, u64 delta, int slot_cpu, int tag_cpu,
                     int stale, int success)
{
    u64 entry = base + delta, reg = 0x210050000ull + ((u64)cpu << 20);
    u64 slot = base + PDSF_ACK_BASE + slot_cpu * sizeof(u64);
    u64 magic = 0x50444e4200000000ull | tag_cpu;
    cpu_info[cpu].valid = 1;
    cpu_info[cpu].impl_reg = reg;
    calls[cpu] = (struct spin_table){.target = entry, .args = {reg, base, slot, magic}};
    address = slot;
    word = stale ? 0 : magic;
    reads = 0;
    assert(sf_finish_hold(cpu, entry, reg, base, slot, magic) == (success ? 0 : -1));
    assert(reads == (success || stale));
    assert(calls[cpu].target == (success ? 0 : entry));
    if (success) {
        assert(sf_finish_hold(cpu, entry, reg, base, slot, magic) == -1);
        assert(reads == 1);
    }
}

int main(void)
{
    const u64 page = 0x800040000ull;
    for (int cpu = 1; cpu < 10; ++cpu)
        dispatch(cpu, page, 8, cpu, cpu, 0, 1);
    dispatch(0, page, 8, 0, 0, 0, 0);
    dispatch(10, page, 8, 10, 10, 0, 0);
    dispatch(9, page, 8, 8, 9, 0, 0);
    dispatch(9, page, 8, 9, 8, 0, 0);
    dispatch(9, page, 0, 9, 9, 0, 0);
    dispatch(9, page + 0x1000, 8, 9, 9, 0, 0);
    dispatch(9, 0, 8, 9, 9, 0, 0);
    dispatch(9, 1ull << 44, 8, 9, 9, 0, 0);
    dispatch(9, page, 8, 9, 9, 1, 0);
    chip_id = T8103;
    dispatch(7, page, 8, 7, 7, 0, 1);
    dispatch(8, page, 8, 8, 8, 0, 0);
    chip_id = 0;
    dispatch(1, page, 8, 1, 1, 0, 0);
    puts("Aura hold geometry and retirement passed");
}
