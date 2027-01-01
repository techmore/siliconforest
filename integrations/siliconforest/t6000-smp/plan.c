// SPDX-License-Identifier: MIT
// Offline only. No CPU-start operations or register accesses.
#include "pdsf.h"

enum { COUNT = PDSF_J314S_CPUS, ALL = (1u << COUNT) - 1, PAGE = 0x4000 };
struct cpu {
    u32 id, cluster, reg, mpidr;
    u64 impl, span;
};
struct slot {
    u64 offset, magic;
};
_Static_assert(sizeof(struct cpu) == 32 && sizeof(struct slot) == 16, "harness ABI");
_Static_assert(PDSF_ACK_BASE >= 0x3f00 + 4 * sizeof(u64), "EL2 parameter overlap");
_Static_assert(PDSF_ACK_BASE % 8 == 0 && PDSF_ACK_BASE + COUNT * 8 <= PAGE,
               "EL2 acknowledgement geometry");

static int single_token(const char *args, const char *prefix)
{
    int found = 0;
    const size_t len = strlen(prefix);
    while (*args) {
        while (*args == ' ') args++;
        const char *begin = args;
        while (*args && *args != ' ') args++;
        if ((size_t)(args - begin) >= len && !memcmp(begin, prefix, len) && ++found > 1)
            return 0;
    }
    return found == 1;
}

// Rows come from the J314s inventory, never from a user's cpus= value.
// Require CPU 0 to be the boot processor because pdsf reserves slot zero.
int j314s_plan(const struct cpu *rows, u32 count, u32 running, u32 alive,
               const char *args, struct slot *out)
{
    struct slot slots[COUNT] = {0};
    u32 seen = 0;
    if (!rows || !args || !out || count != COUNT || running != 1 || alive != ALL)
        return -1;
    if (!single_token(args, "cpus=") || !single_token(args, "sfcpuheld=") ||
        pdsf_cmdline_cpus(args, COUNT) != COUNT || !pdsf_cmdline_has(args, "sfcpuheld=1"))
        return -2;
    for (u32 i = 0; i < count; i++) {
        const struct cpu *c = &rows[i];
        if (c->id >= COUNT || (seen & (1u << c->id))) return -3;
        seen |= 1u << c->id;
        u32 cluster = c->id < 2 ? 0 : c->id < 6 ? 1 : 2;
        u32 core = c->id - (cluster == 0 ? 0 : cluster == 1 ? 2 : 6);
        u32 reg = (cluster << 8) | core;
        // Apple reg encodes cluster and core. Linux MPIDR additionally
        // carries the performance-class bit on the two Firestorm clusters.
        if (c->cluster != cluster || c->reg != reg ||
            c->mpidr != (reg | (cluster ? 0x10000u : 0)) ||
            c->impl != 0x210050000ull + (cluster << 24) + (core << 20) ||
            c->span != 0x9008)
            return -4;
        if (c->id == 0) continue;
        int offset = pdsf_ack_offset(c->id, COUNT);
        if (offset != PDSF_ACK_BASE + (int)c->id * 8) return -5;
        slots[c->id].offset = offset;
        slots[c->id].magic = 0x50444e4200000000ull | c->id;
    }
    if (seen != ALL) return -6;
    memcpy(out, slots, sizeof(slots));
    return 0;
}

// Check a captured resident page without dereferencing guest addresses.
// A fresh page must have no old acknowledgements, including the boot slot.
int j314s_check_acks(const u8 *page, u64 size, u32 expected)
{
    if (!page || size != PAGE || (expected & ~0x3feu)) return -1;
    for (u32 id = 0; id < COUNT; id++) {
        u64 word;
        memcpy(&word, page + PDSF_ACK_BASE + id * sizeof(word), sizeof(word));
        u64 want = expected & (1u << id) ? 0x50444e4200000000ull | id : 0;
        if (word != want) return -2;
    }
    return 0;
}
