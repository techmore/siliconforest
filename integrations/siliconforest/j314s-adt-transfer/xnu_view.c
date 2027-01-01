/* SPDX-License-Identifier: MIT */
/*
 * Linux process only: what XNU's own code makes of a finished handoff. test_transfer.py cuts the
 * device tree parser, the CPU topology parser, the serial lookup and phystokv() from the pinned
 * source into xnu_*.inc without changing them. This file supplies their environment and repeats,
 * in the kernel's order, the calls that use them. Every panic or assertion ends the process.
 *
 *   xnu_view < IMAGE, where IMAGE starts at the kernel; argv: image address, boot_args address
 */
#include <limits.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>

#define panic(...) do { printf("PANIC " __VA_ARGS__); puts(""); exit(78); } while (0)
/* The lab kernel is a DEVELOPMENT build: assertions are compiled in. */
#define assert(x) do { if (!(x)) panic("assertion failed: %s", #x); } while (0)
#define __assert_only
#define __unused __attribute__((unused))
#define __improbable(x) (x)
#define SECURITY_READ_ONLY_LATE(x) x
#define MAX(a, b) ((a) > (b) ? (a) : (b))
#define TRUE 1
#define FALSE 0
#define __BEGIN_DECLS
#define __END_DECLS
#define os_add3_overflow(a, b, c, r) ({ __typeof__(*(r)) t_; \
    bool first_ = __builtin_add_overflow(a, b, &t_); first_ | __builtin_add_overflow(t_, c, r); })
#define kalloc_type(type, flags) malloc(sizeof(type))
#define kfree_type(type, p) free(p)
typedef int boolean_t;
typedef uintptr_t vm_offset_t, vm_size_t;
typedef uint64_t pmap_paddr_t, vm_map_address_t, addr64_t;

#include "xnu_device_tree_h.inc"
#include "xnu_device_tree.inc"

/* osfmk/mach/machine.h and the T6000 block of board_config.h */
typedef enum { CLUSTER_TYPE_SMP, CLUSTER_TYPE_E, CLUSTER_TYPE_P, CLUSTER_TYPE_M, MAX_CPU_TYPES } cluster_type_t;
typedef int pset_id_t;
#define PSET_ID_INVALID (-1)
#define __AMP__ 1
#define HAS_CLUSTER 1
#define MACHDEP_TPIDR_CPUNUM_SHIFT 0
#define MACHDEP_TPIDR_CPUNUM_MASK 0xfffull
#define MACHDEP_TPIDR_CLUSTERID_SHIFT 12
#define MACHDEP_TPIDR_CLUSTERID_MASK 0xff000ull
#define __builtin_arm_wsr64(name, value) ((void)(value))
#include "xnu_board.inc"
#include "xnu_topology_h.inc"
static ml_topology_cpu_t cpus_[MAX_CPUS];
static ml_topology_cluster_t clusters_[MAX_CPU_CLUSTERS];
static ml_topology_info_t topology_info = {.cpus = cpus_, .clusters = clusters_};
static int64_t cluster_offsets[MAX_CPU_CLUSTER_PHY_ID + 1];
static boolean_t cpu_config_correct = true, cpu_config_modified;
static const char *cmdline;

/* Only the decimal arguments the cases use. The real parser is tested in j314s-cpuargs. */
static boolean_t PE_parse_boot_argn(const char *name, void *out, int size)
{
    size_t n = strlen(name);
    for (const char *p = cmdline; (p = strstr(p, name)); p += n)
        if ((p == cmdline || p[-1] == ' ') && p[n] == '=') {
            uint64_t v = strtoull(p + n + 1, NULL, 0);
            memcpy(out, &v, size);
            return true;
        }
    return false;
}
#define PE_parse_boot_arg_str(name, out, size) false
static void ml_read_chip_revision(unsigned int *rev) { *rev = 0; }
static void ml_cluster_power_override(unsigned int *flag) { *flag = 0; }
#include "xnu_topology.inc"
#include "xnu_serial.inc"

#define PTOV_TABLE_SIZE 1
static struct { pmap_paddr_t pa; vm_map_address_t va; size_t len; } ptov_table[PTOV_TABLE_SIZE];
static uint64_t gPhysBase, gVirtBase, real_phys_size;
#include "xnu_phystokv.inc"

static uint64_t at64(const uint8_t *p)
{
    uint64_t v;
    memcpy(&v, p, 8);
    return v;
}

/* A memory-map entry XNU turns into a pointer: 1 if it is there */
static int follow(DTEntry map, const char *name, uint64_t out[2])
{
    void const *p;
    unsigned int size;
    if (SecureDTGetProperty(map, name, &p, &size) != kSuccess)
        return 0;
    assert(size == 16);
    memcpy(out, p, 16);
    printf("%s %#lx %#lx\n", name, out[0], out[1]);
    if (strncmp(name, "AuxKC", 5) || out[0])
        phystokv(out[0]);
    return 1;
}

/* IODeviceTreeAlloc() and MakeReferenceTable() visit every node and property. */
static void registry(DTEntry top, unsigned *nodes, unsigned *props)
{
    OpaqueDTEntryIterator it;
    OpaqueDTPropertyIterator pit;
    DTEntry next;
    char const *name;
    void const *value;
    unsigned int size;
    ++*nodes;
    SecureDTInitPropertyIterator(top, &pit);
    while (SecureDTIterateProperties(&pit, &name) == kSuccess) {
        assert(SecureDTGetProperty(top, name, &value, &size) == kSuccess);
        ++*props;
    }
    SecureDTInitEntryIterator(top, &it);
    while (SecureDTIterateEntries(&it, &next) == kSuccess)
        registry(next, nodes, props);
}

int main(int argc, char **argv)
{
    if (argc != 3)
        return 2;
    setvbuf(stdout, NULL, _IONBF, 0);
    uint64_t base = strtoull(argv[1], NULL, 0), page = strtoull(argv[2], NULL, 0);
    size_t room = 256u << 20;
    uint8_t *image = mmap(NULL, room, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    if (image == MAP_FAILED || fread(image, 1, room, stdin) == room)
        return 2;
    const uint8_t *ba = image + (page - base);
    gVirtBase = at64(ba + 8);
    gPhysBase = at64(ba + 16);
    real_phys_size = at64(ba + 24);
    cmdline = (const char *)ba + 0x6c;
    uint32_t length;
    memcpy(&length, ba + 0x68, 4);
    uint64_t adt = at64(ba + 0x60) - gVirtBase + gPhysBase;

    SecureDTInit(image + (adt - base), length);
    DTEntry chosen, map, node;
    void const *p;
    unsigned int size;
    uint64_t r[2];
    /* arm_init, arm_vm_init */
    if (SecureDTLookupEntry(NULL, "/chosen", &chosen) != kSuccess ||
        SecureDTGetProperty(chosen, "dram-base", &p, &size) != kSuccess ||
        SecureDTGetProperty(chosen, "dram-size", &p, &size) != kSuccess)
        panic("Unable to find dram-base or dram-size");
    ml_parse_cpu_topology();
    for (unsigned i = 0; i < topology_info.num_cpus; i++) {
        ml_topology_cpu_t *c = &topology_info.cpus[i];
        printf("cpu %u reg %#x cluster %u type %d%s\n", c->cpu_id, c->phys_id, c->cluster_id,
               c->cluster_type, c == topology_info.boot_cpu ? " boot" : "");
    }
    assert(SecureDTLookupEntry(NULL, "chosen/memory-map", &map) == kSuccess);
    follow(map, "TrustCache", r);
    follow(map, "AuxKC", r);
    /* pe_arm_get_soc_base_phys: strlcpy() of an unset pointer faults */
    if (SecureDTFindEntry("name", "arm-io", &node) == kSuccess &&
        SecureDTGetProperty(node, "device_type", &p, &size) != kSuccess)
        panic("strlcpy from a null device_type");
    /* serial_init */
    uint32_t phandle;
    const DeviceTreeNode *uart;
    if (get_serial_device_phandle(&phandle)) {
        if (SecureDTFindNodeWithPhandle(phandle, &uart) != kSuccess)
            panic("Unable to find a devicetree node with phandle %x", phandle);
        if (SecureDTGetProperty(uart, "compatible", &p, &size) != kSuccess || strcmp(p, "uart-1,samsung"))
            panic("Unable to find serial device driver");
        puts("serial uart-1,samsung");
    }
    follow(map, "BootCLUT", r);
    follow(map, "Pict-FailedBoot", r);
    if (SecureDTGetProperty(chosen, "random-seed", &p, &size) != kSuccess || !size)
        panic("no random seed");
    printf("seed %u\n", size);
    unsigned nodes = 0, props = 0;
    registry(DTRootNode, &nodes, &props);
    printf("registry %u nodes %u properties\n", nodes, props);
    follow(map, "Driver-synthetic", r);
    follow(map, "RAMDisk", r);
    puts("DONE");
    return 0;
}
