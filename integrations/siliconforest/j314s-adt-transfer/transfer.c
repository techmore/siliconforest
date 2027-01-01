/* SPDX-License-Identifier: MIT */
/* See transfer.h. Names of XNU functions say which reader each rule stands for. */
#include "transfer.h"

#define NONE  (~(u64)0)
#define HEAD  36 /* name[32], u32 length */
#define DEPTH 12
#define UART  "uart-1,samsung"

struct prop {
    const char *name;
    const u8 *p;
    u32 len, count; /* count: properties of this name. XNU takes the first. */
};

static u32 get32(const u8 *p)
{
    u32 v;
    memcpy(&v, p, sizeof v);
    return v;
}

static u64 get64(const u8 *p)
{
    u64 v;
    memcpy(&v, p, sizeof v);
    return v;
}

/* Offset after the node, or NONE and a label. Everything below relies on this walk. */
static u64 walk(const u8 *t, u64 size, u64 off, int depth, const char **why)
{
    *why = "ADT_INVALID";
    if (depth > DEPTH || size - off < 8)
        return NONE;
    u32 props = get32(t + off), nodes = get32(t + off + 4);
    if (!props) /* skipProperties() cannot step over such a node */
        return NONE;
    for (off += 8; props; props--) {
        if (size - off < HEAD || !memchr(t + off, 0, 32))
            return NONE;
        u64 len = get32(t + off + 32);
        /* Bit 31 marks a template the firmware did not fill in. pdsf_adt_rebuild() masks it and
         * copies it on. XNU takes all 32 bits as the length and panics when it walks past. */
        if (len >> 31) {
            *why = "ADT_TEMPLATE";
            return NONE;
        }
        len = (len + 3) & ~3ull;
        if (len > size - off - HEAD)
            return NONE;
        off += HEAD + len;
    }
    for (; nodes; nodes--) {
        off = walk(t, size, off, depth + 1, why);
        if (off == NONE)
            return NONE;
    }
    return off;
}

static u64 next_prop(const u8 *t, u64 off, struct prop *out)
{
    u32 len = get32(t + off + 32);
    *out = (struct prop){(const char *)t + off, t + off + HEAD, len, 1};
    return off + HEAD + (((u64)len + 3) & ~3ull);
}

static u64 children(const u8 *t, u64 node)
{
    struct prop p;
    u64 off = node + 8;
    for (u32 i = get32(t + node); i; i--)
        off = next_prop(t, off, &p);
    return off;
}

static u64 node_after(const u8 *t, u64 node)
{
    u64 off = children(t, node);
    for (u32 i = get32(t + node + 4); i; i--)
        off = node_after(t, off);
    return off;
}

static struct prop find(const u8 *t, u64 node, const char *name)
{
    struct prop p, out = {0};
    if (node == NONE)
        return out;
    u64 off = node + 8;
    for (u32 i = get32(t + node); i; i--) {
        off = next_prop(t, off, &p);
        if (strcmp(p.name, name))
            continue;
        if (!out.count)
            out = p;
        else
            out.count++;
    }
    return out;
}

/* The value starts with this string and its NUL */
static int is(struct prop p, const char *value)
{
    u32 len = strlen(value) + 1;
    return p.count == 1 && p.len >= len && !memcmp(p.p, value, len);
}

static u64 child(const u8 *t, u64 node, const char *name)
{
    if (node == NONE)
        return NONE;
    u64 off = children(t, node);
    for (u32 i = get32(t + node + 4); i; i--, off = node_after(t, off))
        if (is(find(t, off, "name"), name))
            return off;
    return NONE;
}

static int pair(struct prop p, u64 base, u64 size)
{
    return p.count == 1 && p.len == 16 && get64(p.p) == base && get64(p.p + 8) == size;
}

/* SecureDTFindNodeWithPhandle(): the first node in tree order */
static u64 by_phandle(const u8 *t, u64 node, u32 phandle)
{
    struct prop p = find(t, node, "AAPL,phandle");
    if (p.count && p.len == 4 && get32(p.p) == phandle)
        return node;
    u64 off = children(t, node);
    for (u32 i = get32(t + node + 4); i; i--, off = node_after(t, off)) {
        u64 hit = by_phandle(t, off, phandle);
        if (hit != NONE)
            return hit;
    }
    return NONE;
}

static const char *check_map(const u8 *t, u64 map, const struct pdsf_layout_in *in,
                             const struct pdsf_layout *lay)
{
    struct prop p;
    if (map == NONE || !pair(find(t, map, "SEPFW"), lay->sepfw, in->sepfw_size) ||
        !pair(find(t, map, "TrustCache"), lay->tc, in->tc_size) ||
        !pair(find(t, map, "DeviceTree"), lay->adt, in->adt_capacity) ||
        !pair(find(t, map, "BootArgs"), lay->bootargs, PDSF_PAGE))
        return "MAP_ENTRY";
    p = find(t, map, "preoslog");
    if (p.count && !pair(p, lay->preoslog, in->preoslog_size))
        return "MAP_ENTRY";
    p = find(t, map, "RAMDisk");
    if (in->ramdisk_size) {
        /* mdevadd() counts 4 KiB pages and would drop a partial last one */
        if (!pair(p, lay->ramdisk, in->ramdisk_size) || in->ramdisk_size % 4096)
            return "RAMDISK";
    } else if (p.count) {
        return "MAP_STALE";
    }
    /* What iBoot loaded for its own kernel lies below this one's memory, where phystokv()
     * panics. The entries above are moved. XNU follows these too, and nothing moves them. */
    u64 off = map + 8;
    for (u32 i = get32(t + map); i; i--) {
        off = next_prop(t, off, &p);
        int aux = !strcmp(p.name, "AuxKC") || !strcmp(p.name, "AuxKC-mach_header");
        if (aux && p.len == 16 && !get64(p.p)) /* arm_vm_init() skips it */
            continue;
        if (aux || !strncmp(p.name, "Driver-", 7) || !strcmp(p.name, "BootCLUT") ||
            !strcmp(p.name, "Pict-FailedBoot"))
            return "MAP_STALE";
    }
    return NULL;
}

/* ml_parse_cpu_topology() */
static const char *check_cpus(const u8 *t, u64 cpus, u32 want)
{
    u32 reg[PDSF_J314S_CPUS], running = 0;
    if (cpus == NONE || get32(t + cpus + 4) != want)
        return "CPU_COUNT";
    u64 off = children(t, cpus);
    for (u32 i = 0; i < want; i++, off = node_after(t, off)) {
        struct prop state = find(t, off, "state"), id = find(t, off, "reg");
        /* An empty state compares equal to "running" in ml_is_boot_cpu() */
        if (state.count != 1 || !state.len)
            return "CPU_STATE";
        /* The hold code requires boot_cpu_idx == 0. Do not let a prefix
         * or another core tell XNU to start with a different boot CPU. */
        if (!strncmp((const char *)state.p, "running", state.len)) {
            struct prop cpu = find(t, off, "cpu-id");
            if (!is(state, "running") || cpu.count != 1 || cpu.len != 4 || get32(cpu.p))
                return "CPU_STATE";
            running++;
        }
        if (id.count != 1 || id.len != 4)
            return "CPU_REG";
        reg[i] = get32(id.p);
        for (u32 j = 0; j < i; j++)
            if (reg[j] == reg[i])
                return "CPU_REG";
    }
    return running == 1 ? NULL : "CPU_STATE";
}

static const char *check_serial(const u8 *t)
{
    u64 defaults = child(t, 0, "defaults");
    if (defaults == NONE)
        return "SERIAL";
    struct prop p = find(t, defaults, "serial-device");
    if (!p.count) /* serial_init() goes on without a console */
        return NULL;
    u64 uart = p.count == 1 && p.len == 4 ? by_phandle(t, 0, get32(p.p)) : NONE;
    if (!is(find(t, uart, "compatible"), UART) || find(t, uart, "reg").len < 16)
        return "SERIAL";
    return NULL;
}

const char *j314s_transfer(const struct boot_args *ba, const struct pdsf_layout_in *in,
                           const struct pdsf_layout *lay, const u8 *adt, int smp)
{
    const u64 size = ba->devtree_size;
    const char *why;
    struct prop p;

    if (size > in->adt_capacity)
        return "ADT_INVALID";
    u64 end = walk(adt, size, 0, 0, &why);
    if (end == NONE)
        return why;
    if (end != size)
        return "ADT_INVALID";

    u64 chosen = child(adt, 0, "chosen");
    p = find(adt, chosen, "random-seed");
    u8 any = 0;
    for (u32 i = 0; p.count == 1 && i < p.len; i++)
        any |= p.p[i];
    if (p.len != PDSF_SEED_BYTES || !any)
        return "RANDOM_SEED";
    /* XNU reads memSizeActual at its one fixed offset, whatever revision the page has */
    p = find(adt, chosen, "dram-size");
    u64 actual = ba->rv3.mem_size_actual;
    if (p.count != 1 || p.len != 8 ||
        (actual && (actual < ba->mem_size || actual > get64(p.p))))
        return "MEMORY_SIZE";
    /* pe_arm_get_soc_base_phys() copies this string without checking that it is there */
    p = find(adt, child(adt, 0, "arm-io"), "device_type");
    if (p.count != 1 || !memchr(p.p, 0, p.len))
        return "ARM_IO";
    if ((why = check_map(adt, child(adt, chosen, "memory-map"), in, lay)) ||
        (why = check_cpus(adt, child(adt, 0, "cpus"), smp ? PDSF_J314S_CPUS : 1)))
        return why;
    return check_serial(adt);
}
