/* SPDX-License-Identifier: MIT */
/* smp.c is the complete pinned file with the release stage patches applied.
 * hold.inc is hold_secondaries() from pdsf_boot.c, mcc.inc the T6000 part of
 * mcc.c. The Python side writes all three and fills in the inventory. */
#include <sys/mman.h>
#include "smp.c"
#include "pdsf_geometry.h"

#define EL2_PAGE        0x4000
#define EL2_HOLD_ENTRY  8
#define RVBAR_ADDR_MASK 0x00000ffffffff000ull
#define fail(...)                                                                                  \
    do {                                                                                           \
        printf("PDSF: " __VA_ARGS__);                                                              \
        return -1;                                                                                 \
    } while (0)
#include "hold.inc"
#include "mcc.inc"

struct host_cpu {
    u32 id, reg, running, dead, mute, pad;
    u64 impl;
};
struct host_result {
    int init, hold, pending, pad;
    u32 alive, writes;
    u64 start_base, rvbar[MAX_CPUS], ack[MAX_CPUS], target[MAX_CPUS];
    struct { u64 address, value; } write[2 * MAX_CPUS];
};

u64 host_MPIDR_EL1, host_TPIDR_EL1, host_TPIDR_EL2, host_TPIDR_EL3;
u64 host_SYS_IMP_APL_IPI_SR_EL1, host_SYS_IMP_APL_IPI_RR_GLOBAL_EL1;
int chip_id, board_id;
bool host_el3;
void *adt;
const char *pmgr_name = "/arm-io/pmgr";
/* features_m1 in the pinned chickens.c; the Python side checks that table */
static const struct features m1 = {.apple_sysregs_unlocked = true, .fast_ipi = true};
const struct features *cpu_features = &m1;
__typeof__(cur_boot_args) cur_boot_args;
/* smp.c declares these two as empty arrays */
__asm__(".pushsection .bss\n.balign 4096\n.globl _vectors_start, _stack_bot\n"
        "_vectors_start: .skip 4096\n_stack_bot: .skip 8\n.popsection");
u8 _smp_shared_start[1], _smp_shared_end[1];
u8 _base[1], _end[1];
char _rodata_end[1];
u64 relocated_from;

static struct host_cpu cpus[MAX_CPUS];
static int cpu_total;
static u64 pmgr_base, mcc_bases[16], ticks;
static u32 mcc_total;
static u64 rvbar[MAX_CPUS], stub;
static struct host_result *out;

static struct host_cpu *by_impl(u64 a)
{
    for (int i = 0; i < cpu_total; i++)
        if (cpus[i].impl == a)
            return &cpus[i];
    return NULL;
}
static bool in_page(u64 a) { return stub && a >= stub && a < stub + EL2_PAGE; }
u64 read64(u64 a)
{
    if (in_page(a))
        return *(volatile u64 *)a;
    struct host_cpu *c = by_impl(a);
    assert(c && "read64 outside the inventory");
    return rvbar[c->id];
}
void write64(u64 a, u64 v)
{
    struct host_cpu *c = by_impl(a);
    assert(c && "write64 outside the inventory");
    rvbar[c->id] = v;
}
u32 read32(u64 a)
{
    (void)a;
    assert(!"read32 is not expected on this path");
    return 0;
}
/* Power up whichever core the PMGR words name, not the one m1n1 meant. */
void write32(u64 a, u32 v)
{
    static u32 system_bits;
    u64 base = pmgr_base + out->start_base;
    assert(out->writes < 2 * MAX_CPUS);
    out->write[out->writes].address = a - pmgr_base;
    out->write[out->writes++].value = v;
    if (a == base + 4) {
        system_bits = v;
        return;
    }
    for (int i = 0; i < cpu_total; i++) {
        u32 cluster = (cpus[i].reg >> 8) & 7, core = cpus[i].reg & 0xff;
        if (a == base + 8 + 4 * cluster && v == BIT(core) &&
            system_bits == BIT(4 * cluster + core) && !cpus[i].dead &&
            (rvbar[cpus[i].id] & RVBAR_ADDR) == (u64)_vectors_start) {
            spin_table[cpus[i].id].mpidr = cpus[i].reg | (cluster ? 0x10000 : 0);
            spin_table[cpus[i].id].flag = 1;
        }
    }
}
/* A secondary that sees a call acknowledges it, then runs the resident page:
 * stub/el2_drop.S writes x3 to [x2] and never returns. */
void host_sysop(const char *op)
{
    if (strncmp(op, "dmb", 3))
        return;
    for (int i = 0; i < cpu_total; i++) {
        struct spin_table *t = &spin_table[cpus[i].id];
        if (!stub || t->target != stub + EL2_HOLD_ENTRY || t->flag != 1)
            continue;
        t->flag++;
        assert(t->args[0] == cpus[i].impl && t->args[1] == stub && in_page(t->args[2]));
        if (!cpus[i].mute)
            *(u64 *)t->args[2] = t->args[3];
    }
}
u64 get_ticks(void) { return ticks += 10; }

int host_child(int i) { return i < cpu_total ? NODE_CPU + i : 0; }
int adt_path_offset(const void *t, const char *path)
{
    (void)t;
    return !strcmp(path, "/cpus") ? NODE_CPUS : !strcmp(path, "/arm-io") ? NODE_ARM_IO : -1;
}
int adt_path_offset_trace(const void *t, const char *path, int *trace)
{
    (void)t, (void)path, (void)trace;
    return -1;
}
int pmgr_adt_path_offset_trace(const void *t, int *trace)
{
    (void)t;
    return trace[0] = NODE_PMGR;
}
int adt_get_reg(const void *t, int *path, const char *prop, int i, u64 *base, u64 *size)
{
    (void)t;
    assert(!strcmp(prop, "reg") && !size);
    if (path[0] == NODE_PMGR && !i)
        *base = pmgr_base;
    else if (path[0] == NODE_MCC && (u32)i < mcc_total)
        *base = mcc_bases[i];
    else
        return -1;
    return 0;
}
const void *adt_getprop(const void *t, int node, const char *name, u32 *len)
{
    (void)t;
    if (node == NODE_MCC && !strcmp(name, "reg")) {
        *len = mcc_total * 16;
        return mcc_bases;
    }
    assert(node >= NODE_CPU && !strcmp(name, "state"));
    return cpus[node - NODE_CPU].running ? "running" : "waiting";
}
int adt_getprop_copy(const void *t, int node, const char *name, void *dst, size_t len)
{
    (void)t;
    const struct host_cpu *c = &cpus[node - NODE_CPU];
    u64 impl[2] = {c->impl, 0x9008};
    const void *src = !strcmp(name, "cpu-id") ? (const void *)&c->id :
                      !strcmp(name, "reg")    ? (const void *)&c->reg :
                                                (const void *)impl;
    assert(node >= NODE_CPU && (src != impl || (!strcmp(name, "cpu-impl-reg") && len == 16)));
    memcpy(dst, src, len);
    return (int)len;
}
bool adt_is_compatible(const void *t, int node, const char *name)
{
    (void)t, (void)node, (void)name;
    return false;
}

/* Each case needs a fresh process: smp.c keeps its state in static storage. */
int run_hold(int chip, int el3, u64 pmgr, u64 start_base, const struct host_cpu *rows, int count,
             struct host_result *result)
{
    setvbuf(stdout, NULL, _IONBF, 0);
    chip_id = chip;
    host_el3 = el3;
    pmgr_base = pmgr;
    cpu_total = count;
    memcpy(cpus, rows, count * sizeof(*rows));
    out = result;
    out->start_base = start_base;
    /* iBoot leaves a vector of its own. The lock bit is set on every core. */
    for (int i = 0; i < count; i++)
        rvbar[cpus[i].id] = 0x800000000ull | RVBAR_LOCK;
    /* A page whose address fits the reset vector field */
    void *page = mmap((void *)0x900000000ull, EL2_PAGE, PROT_READ | PROT_WRITE,
                      MAP_PRIVATE | MAP_ANONYMOUS | MAP_FIXED_NOREPLACE, -1, 0);
    assert(page == (void *)0x900000000ull);

    out->init = smp_init();
    if (out->init)
        return 0;
    spin_table[boot_cpu_idx].flag = 1;
    stub = (u64)page;
    out->hold = hold_secondaries(stub);
    for (int i = 0; i < count; i++) {
        u32 id = cpus[i].id;
        out->alive |= smp_is_alive(id) ? BIT(id) : 0;
        out->rvbar[id] = rvbar[id];
        out->target[id] = spin_table[id].target;
        out->ack[id] = *(u64 *)(stub + PDSF_ACK_BASE + 8 * id);
    }
    out->pending = smp_has_pending_calls();
    return 0;
}

int run_mcc(const u64 *bases, u32 count, u64 *words)
{
    int path[8] = {NODE_MCC};
    memcpy(mcc_bases, bases, count * sizeof(*bases));
    mcc_total = count;
    if (mcc_init_t6000(NODE_MCC, path, false))
        return -1;
    for (int i = 0; i < mcc_count; i++) {
        const struct mcc_regs *m = &mcc_regs[i];
        const u64 row[] = {m->plane_base, m->plane_stride, m->plane_count, m->global_base,
                           m->dcs_base,   m->dcs_stride,   m->dcs_count,   m->tz->start};
        memcpy(words + 8 * i, row, sizeof(row));
    }
    return mcc_count;
}
