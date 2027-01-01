/* SPDX-License-Identifier: MIT */
/* Linux user-mode stand-in for the m1n1 headers smp.c includes. Registers are
 * numbers looked up in a table. Nothing here is a model of Apple timing. */
#ifndef J314S_M1N1_HOST_H
#define J314S_M1N1_HOST_H
#include <assert.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include "types.h"

#define ALIGN_DOWN(x, a) ((x) & ~((u64)(a) - 1))
#define ALIGNED(x)       __attribute__((aligned(x)))
#define min(a, b)        ((a) < (b) ? (a) : (b))
#define PMGR_DIE_OFFSET  0x2000000000ull

/* System registers are plain variables, operations are callbacks */
extern u64 host_MPIDR_EL1, host_TPIDR_EL1, host_TPIDR_EL2, host_TPIDR_EL3;
extern u64 host_SYS_IMP_APL_IPI_SR_EL1, host_SYS_IMP_APL_IPI_RR_GLOBAL_EL1;
#define mrs(r)    (host_##r)
#define msr(r, v) ((void)(host_##r = (v)))
void host_sysop(const char *op);
#define sysop(op) host_sysop(op)

u32 read32(u64 a);
u64 read64(u64 a);
void write32(u64 a, u32 v);
void write64(u64 a, u64 v);
static inline void set32(u64 a, u32 v) { write32(a, read32(a) | v); }

extern int chip_id, board_id;
extern bool host_el3;
static inline bool in_el2(void) { return true; }
static inline bool in_el3(void) { return false; }
static inline bool has_el3(void) { return host_el3; }
struct features {
    bool apple_sysregs_unlocked, unsafe_wfi, fast_ipi;
};
extern const struct features *cpu_features;
u64 get_ticks(void);
static inline u64 ticks_to_msecs(u64 t) { return t; }
static inline void udelay(u32 us) { (void)us; }
static inline u64 timeout_calculate(u32 us) { return get_ticks() + us / 1000; }
static inline bool timeout_expired(u64 t) { return get_ticks() > t; }

/* Cache, MMU and interrupt controller calls are not modelled */
extern u8 _base[], _end[];
extern char _rodata_end[];
extern struct { u64 phys_base, mem_size, top_of_kernel_data; } cur_boot_args;
enum { MAIR_IDX_NORMAL, PERM_RW, PERM_RX, PERM_RWX, PERM_RX_EL0 };
enum { AIC_IPI_MASK_SET, AIC_IPI_MASK_CLR, AIC_IPI_ACK, AIC_IPI_SEND, AIC_IPI_SELF, AIC_IPI_OTHER };
#define AIC_IPI_SEND_CPU(cpu) (cpu)
static inline void aic_write(u32 r, u32 v) { (void)r, (void)v; }
static inline u32 aic_ack(void) { return 0; }
static inline void dc_cvac_range(void *p, size_t n) { (void)p, (void)n; }
static inline void dc_civac_range(void *p, size_t n) { (void)p, (void)n; }
static inline void ic_ivau_range(void *p, size_t n) { (void)p, (void)n; }
static inline bool mmu_active(void) { return false; }
static inline void mmu_add_mapping(u64 a, u64 b, u64 c, int d, int e)
{
    (void)a, (void)b, (void)c, (void)d, (void)e;
    assert(!"M1 Pro must not take the vector relay path");
}
static inline int memory_fw_ro_range(u64 *a, u64 *b) { (void)a, (void)b; return 0; }
static inline u64 get_page_size(void) { return 0x4000; }
static inline void mmu_publish_secondary(void) {}
static inline void mmu_init_secondary_local(void) {}
static inline void deep_wfi(void) {}
static inline void cpu_sleep(bool deep) { (void)deep; }

/* Device tree: node numbers, one arm-io range already applied to registers */
enum { NODE_ARM_IO = 1, NODE_PMGR, NODE_CPUS, NODE_MCC, NODE_CPU = 16 };
extern void *adt;
extern const char *pmgr_name;
int adt_path_offset(const void *t, const char *path);
int adt_path_offset_trace(const void *t, const char *path, int *trace);
int pmgr_adt_path_offset_trace(const void *t, int *trace);
int adt_get_reg(const void *t, int *path, const char *prop, int i, u64 *base, u64 *size);
const void *adt_getprop(const void *t, int node, const char *name, u32 *len);
int adt_getprop_copy(const void *t, int node, const char *name, void *out, size_t len);
bool adt_is_compatible(const void *t, int node, const char *name);
int host_child(int i);
#define ADT_GETPROP(t, n, name, v)       adt_getprop_copy(t, n, name, v, sizeof(*(v)))
#define ADT_GETPROP_ARRAY(t, n, name, v) adt_getprop_copy(t, n, name, v, sizeof(v))
#define ADT_FOREACH_CHILD(t, node) for (int _i = 0; (node = host_child(_i)) > 0; _i++)
#endif
