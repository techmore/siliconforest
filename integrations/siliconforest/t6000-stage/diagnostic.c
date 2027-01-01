/* Offline-only J314s layout check. Reuse the release stage's bounded ADT reader.
 * No reads from devices. No address in a reg property is ever dereferenced. */
#include "pdsf.c"

#define TREE_MAX (4u << 20)
#define BAD (~(u64)0)

struct tree { const u8 *p; u64 size; };
struct value { const u8 *p; u32 len; };

static struct value property(struct tree t, u64 node, const char *key)
{
    struct value out = {0};
    if (node == BAD)
        return out;
    u64 off = node + 8;
    for (u32 i = rd32(t.p + node); i; i--) {
        const char *name;
        const u8 *p;
        u32 len;
        if (prop_at(t.p, t.size, off, &name, &len, &p, &off))
            return (struct value){0};
        if (streq(name, key)) {
            if (out.p)
                return (struct value){0};
            out = (struct value){p, ADT_LEN(len)};
        }
    }
    return out;
}

static int matches(struct value v, const char *name)
{
    return v.len == strlen(name) + 1 && !memcmp(v.p, name, v.len);
}

static int is32(struct value v, u32 n)
{
    return v.len == 4 && rd32(v.p) == n;
}

static u64 child(struct tree t, u64 node, const char *key)
{
    if (node == BAD)
        return BAD;
    u64 off = node + 8, found = BAD;
    for (u32 i = rd32(t.p + node); i; i--) {
        const char *name;
        const u8 *p;
        u32 len;
        if (prop_at(t.p, t.size, off, &name, &len, &p, &off))
            return BAD;
    }
    for (u32 i = rd32(t.p + node + 4); i; i--) {
        struct value name = property(t, off, "name");
        if (!name.p)
            return BAD;
        if (matches(name, key)) {
            if (found != BAD)
                return BAD;
            found = off;
        }
        off = node_end(t.p, t.size, off, 0);
        if (!off)
            return BAD;
    }
    return found;
}

static int address(struct value ranges, struct value reg, u64 expected, u64 size)
{
    if (!ranges.len || ranges.len % 24 || !reg.len || reg.len % 16 || rd64(reg.p + 8) != size)
        return 0;
    u64 bus = rd64(reg.p);
    unsigned seen = 0;
    for (u32 off = 0; off < ranges.len; off += 24) {
        const u8 *r = ranges.p + off;
        u64 start = rd64(r), parent = rd64(r + 8), span = rd64(r + 16);
        if (!span || span > BAD - start || span > BAD - parent)
            return 0;
        if (bus < start || bus - start >= span)
            continue;
        if (size > span - (bus - start) || parent + (bus - start) != expected)
            return 0;
        seen++;
    }
    return seen == 1;
}

/* This stop-only diagnostic supports a bounded J314s DRAM aperture.
 * boot_args must come from trusted firmware. Check the translation before
 * accessing the tree and corroborate usable RAM with /chosen afterwards. */
#define J314_DRAM (1ULL << 40)
#define J314_LIMIT (32ULL << 30)
static u64 tree_address(u64 base, u64 mem, u64 virt, u64 dt, u64 size)
{
    if (base < J314_DRAM || base >= J314_DRAM + J314_LIMIT ||
        ((base | mem) & 0x3fff) || mem > J314_DRAM + J314_LIMIT - base ||
        !size || size > TREE_MAX || size > mem || dt < virt ||
        dt - virt > mem - size || size > BAD - dt)
        return BAD;
    return base + (dt - virt);
}

/* Returns a fixed diagnostic only, never strings or hardware IDs from the tree. */
const char *j314_check(const u8 *data, u64 size, u64 base, u64 mem)
{
    if (!data || size > TREE_MAX)
        return "ADT_SIZE";
    long end = pdsf_adt_size(data, size);
    if (end <= 0)
        return "ADT_INVALID";
    for (u64 i = (u64)end; i < size; i++)
        if (data[i])
            return "ADT_TRAILING";
    struct tree t = {data, (u64)end};
    if (!matches(property(t, 0, "target-type"), "J314s"))
        return "TARGET";
    if (mem) {
        u64 chosen = child(t, 0, "chosen");
        struct value start = property(t, chosen, "dram-base");
        struct value length = property(t, chosen, "dram-size");
        if (start.len != 8 || length.len != 8 || rd64(start.p) != J314_DRAM)
            return "DRAM";
        u64 total = rd64(length.p);
        if (total > J314_LIMIT || (total & 0x3fff) || mem > total ||
            base - J314_DRAM > total - mem)
            return "DRAM";
    }
    u64 arm = child(t, 0, "arm-io");
    if (!matches(property(t, arm, "compatible"), "arm-io,t6000"))
        return "SOC";
    struct value ranges = property(t, arm, "ranges");
    u64 aic = child(t, arm, "aic");
    struct value reg = property(t, aic, "reg"), event = property(t, aic, "aic-iack-offset");
    if (!matches(property(t, aic, "compatible"), "aic,2") || reg.len != 16 ||
        !address(ranges, reg, 0x28e100000, 0x50000) ||
        event.len != 8 || rd64(event.p) != 0xc000 ||
        !is32(property(t, aic, "#interrupt-cells"), 1))
        return "AIC";
    u64 uart = child(t, arm, "uart0");
    if (!address(ranges, property(t, uart, "reg"), 0x39b200000, 0x4000) ||
        !is32(property(t, uart, "interrupts"), 1097))
        return "UART";
    if (!address(ranges, property(t, child(t, arm, "wdt"), "reg"), 0x2922b0000, 0x4000))
        return "WDT";
    u64 cpus = child(t, 0, "cpus");
    if (cpus == BAD || rd32(t.p + cpus + 4) != 10)
        return "CPU_COUNT";
    for (u32 i = 0; i < 10; i++) {
        char name[] = "cpu0";
        name[3] += i;
        u64 cpu = child(t, cpus, name);
        unsigned cluster = i < 2 ? 0 : i < 6 ? 1 : 2;
        if (!is32(property(t, cpu, "cpu-id"), i) ||
            !is32(property(t, cpu, "cluster-id"), cluster))
            return "CPU_TOPOLOGY";
    }
    return "LAYOUT_MATCH";
}

#ifdef PDSF_HOST
#include <stdio.h>
int main(int argc, char **argv)
{
    static u8 bytes[TREE_MAX + 1];
    u64 args[4] = {0};
    if (argc != 1 && (argc != 2 || !streq(argv[1], "--boot") ||
        fread(args, 1, sizeof args, stdin) != sizeof args))
        return 1;
    size_t n = fread(bytes, 1, sizeof(bytes), stdin);
    if (ferror(stdin))
        return 1;
    const char *result = argc == 2 && tree_address(args[0], args[1], args[2], args[3], n) == BAD
        ? "BOOT_ARGS" : j314_check(bytes, n, args[0], args[1]);
    printf("J314S_DIAGNOSTIC %s SF_STOPPED\n", result);
    return streq(result, "LAYOUT_MATCH") ? 0 : 77;
}
#else
#include "xnuboot.h"

/* The diagnostic writes only this in-image log and its private stack. */
static volatile char j314_log[80] = "J314S_DIAGNOSTIC PENDING";
static unsigned append(unsigned i, const char *p)
{
    while (*p && i < sizeof(j314_log) - 1)
        j314_log[i++] = *p++;
    j314_log[i] = 0;
    return i;
}

__attribute__((noreturn)) void j314_stage(const struct boot_args *ba)
{
    const char *result = "BOOT_ARGS";
    if (ba && !((u64)ba & 7) && ba->revision >= 1 && ba->revision <= 3) {
        u64 addr = tree_address(ba->phys_base, ba->mem_size, ba->virt_base,
                                (u64)ba->devtree, ba->devtree_size);
        if (addr != BAD)
            result = j314_check((const u8 *)addr, ba->devtree_size, ba->phys_base, ba->mem_size);
    }
    unsigned i = append(0, "J314S_DIAGNOSTIC ");
    i = append(i, result);
    append(i, " SF_STOPPED");
    for (;;)
        __asm__ volatile("wfe" ::: "memory");
}
#endif
