/* SPDX-License-Identifier: MIT */
/*
 * Aura's unmodified wdt.c against one packed Apple device tree. Host process only.
 * Watchdog registers are ordinary memory at the translated J314s addresses.
 */
#include <errno.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include "wdt.c"

#define TREE_MAX (4u << 20)
#define MAP_SIZE 0x10000u
#define SECONDARY_LEFT 0xffffffffu

void *adt;
static const uint8_t *blob;
static size_t blob_len;

int debug_printf(const char *format, ...)
{
    (void)format;
    return 0;
}

void dc_cvac_range(void *addr, size_t length)
{
    (void)addr;
    (void)length;
}

static uint32_t u32le(const uint8_t *p)
{
    return (uint32_t)p[0] | (uint32_t)p[1] << 8 | (uint32_t)p[2] << 16 | (uint32_t)p[3] << 24;
}

static uint64_t u64le(const uint8_t *p)
{
    return (uint64_t)u32le(p) | (uint64_t)u32le(p + 4) << 32;
}

static size_t align4(size_t n)
{
    return (n + 3u) & ~3u;
}

static int node_span(int offset, int *nprops, int *nchildren, int *props_at)
{
    if (offset < 0 || (size_t)offset + 8 > blob_len)
        return -1;
    *nprops = (int)u32le(blob + offset);
    *nchildren = (int)u32le(blob + offset + 4);
    *props_at = offset + 8;
    return 0;
}

static int skip_props(int offset, int nprops, int *end)
{
    int i, at = offset;
    for (i = 0; i < nprops; i++) {
        uint32_t size;
        if ((size_t)at + 36 > blob_len)
            return -1;
        size = u32le(blob + at + 32) & 0x7fffffffu;
        at += 36 + (int)align4(size);
        if ((size_t)at > blob_len)
            return -1;
    }
    *end = at;
    return 0;
}

static int node_end(int offset, int *end);

static int child_offset(int parent, const char *name, int *found)
{
    int nprops, nchildren, at, i, end;
    if (node_span(parent, &nprops, &nchildren, &at) || skip_props(at, nprops, &at))
        return -1;
    *found = -1;
    for (i = 0; i < nchildren; i++) {
        int child = at, pn, cn, props, p;
        const char *got = NULL;
        if (node_span(child, &pn, &cn, &props) || skip_props(props, pn, &end) || node_end(child, &at))
            return -1;
        p = props;
        for (int k = 0; k < pn; k++) {
            uint32_t size = u32le(blob + p + 32) & 0x7fffffffu;
            if (!memcmp(blob + p, "name", 5) && size > 0)
                got = (const char *)(blob + p + 36);
            p += 36 + (int)align4(size);
        }
        if (got && !strcmp(got, name)) {
            if (*found >= 0)
                return -1;
            *found = child;
        }
    }
    return 0;
}

static int node_end(int offset, int *end)
{
    int nprops, nchildren, at, i;
    if (node_span(offset, &nprops, &nchildren, &at) || skip_props(at, nprops, &at))
        return -1;
    for (i = 0; i < nchildren; i++) {
        if (node_end(at, &at))
            return -1;
    }
    *end = at;
    return 0;
}

static const uint8_t *prop_bytes(int node, const char *name, uint32_t *len)
{
    int nprops, nchildren, at, i;
    if (node_span(node, &nprops, &nchildren, &at))
        return NULL;
    for (i = 0; i < nprops; i++) {
        uint32_t size;
        if ((size_t)at + 36 > blob_len)
            return NULL;
        size = u32le(blob + at + 32) & 0x7fffffffu;
        if (!strncmp((const char *)(blob + at), name, 32) &&
            strnlen((const char *)(blob + at), 32) == strlen(name)) {
            if (len)
                *len = size;
            return blob + at + 36;
        }
        at += 36 + (int)align4(size);
    }
    return NULL;
}

int adt_path_offset_trace(const void *tree, const char *path, int *offsets)
{
    int depth = 0, node = 0, i;
    (void)tree;
    if (!path || path[0] != '/' || !offsets)
        return -1;
    for (i = 0; i < 8; i++)
        offsets[i] = 0;
    path++;
    while (*path) {
        char name[32];
        size_t n = 0;
        int child;
        while (path[n] && path[n] != '/') {
            if (n + 1 >= sizeof(name))
                return -1;
            name[n] = path[n];
            n++;
        }
        name[n] = 0;
        if (child_offset(node, name, &child) || child <= 0 || depth >= 8)
            return -1;
        offsets[depth++] = child;
        node = child;
        path += n;
        if (*path == '/')
            path++;
    }
    return node;
}

const void *adt_getprop(const void *tree, int node, const char *name, u32 *len)
{
    (void)tree;
    return prop_bytes(node, name, len);
}

int adt_getprop_copy(const void *tree, int node, const char *name, void *out, size_t len)
{
    uint32_t got = 0;
    const void *p = adt_getprop(tree, node, name, &got);
    if (!p || got != len)
        return -1;
    memcpy(out, p, len);
    return (int)len;
}

static int translate(int parent, uint64_t bus, uint64_t size, uint64_t *phys)
{
    uint32_t len = 0;
    const uint8_t *ranges = prop_bytes(parent, "ranges", &len);
    int hits = 0;
    uint32_t i;
    if (!ranges || len % 24)
        return -1;
    for (i = 0; i < len; i += 24) {
        uint64_t child = u64le(ranges + i), host = u64le(ranges + i + 8), span = u64le(ranges + i + 16);
        if (bus >= child && bus + size <= child + span) {
            *phys = host + bus - child;
            hits++;
        }
    }
    return hits == 1 ? 0 : -1;
}

int adt_get_reg(const void *tree, int *path, const char *prop, int idx, u64 *addr, u64 *size)
{
    int last = 0, parent = 0, i;
    uint32_t len = 0;
    const uint8_t *regs;
    uint64_t bus, span, phys;
    (void)tree;
    if (!path || !prop || idx < 0)
        return -1;
    for (i = 0; i < 8 && path[i]; i++) {
        parent = last;
        last = path[i];
    }
    regs = prop_bytes(last, prop, &len);
    if (!regs || (uint32_t)idx >= len / 16 || len % 16)
        return -1;
    bus = u64le(regs + idx * 16);
    span = u64le(regs + idx * 16 + 8);
    if (parent != last && prop_bytes(parent, "ranges", NULL)) {
        if (translate(parent, bus, span, &phys))
            return -1;
    } else {
        phys = bus;
    }
    if (addr)
        *addr = phys;
    if (size)
        *size = span;
    return 0;
}

static int load_tree(const char *path)
{
    FILE *fp = fopen(path, "rb");
    uint8_t *data;
    long n;
    int end;
    if (!fp)
        return -1;
    if (fseek(fp, 0, SEEK_END) || (n = ftell(fp)) <= 0 || n > (long)TREE_MAX || fseek(fp, 0, SEEK_SET)) {
        fclose(fp);
        return -1;
    }
    data = malloc((size_t)n);
    if (!data || fread(data, 1, (size_t)n, fp) != (size_t)n) {
        free(data);
        fclose(fp);
        return -1;
    }
    fclose(fp);
    blob = data;
    blob_len = (size_t)n;
    adt = data;
    if (node_end(0, &end) || end > (int)blob_len)
        return -1;
    return 0;
}

int main(int argc, char **argv)
{
    int path[8];
    int node;
    u32 version = 0xffffffffu;
    u64 primary = 0, primary_size = 0, secondary = 0, secondary_size = 0;
    void *map;
    int arm;
    if (argc != 2 || load_tree(argv[1]))
        return 4;
    node = adt_path_offset_trace(adt, "/arm-io/wdt", path);
    if (node < 0 || adt_get_reg(adt, path, "reg", 0, &primary, &primary_size) ||
        adt_get_reg(adt, path, "reg", 2, &secondary, &secondary_size))
        return 5;
    ADT_GETPROP(adt, node, "wdt-version", &version);
    map = mmap((void *)(uintptr_t)(primary & ~(uint64_t)(MAP_SIZE - 1)), MAP_SIZE,
               PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS | MAP_FIXED_NOREPLACE, -1, 0);
    if (map == MAP_FAILED)
        return 6;
    write32(primary + WDT_CTL, 0xffffffffu);
    write32(secondary, SECONDARY_LEFT);
    wdt_disable();
    fprintf(stdout, "version %d\n", version == 0xffffffffu ? -1 : (int)version);
    fprintf(stdout, "primary 0x%llx\n", (unsigned long long)primary);
    fprintf(stdout, "secondary 0x%llx\n", (unsigned long long)secondary);
    fprintf(stdout, "disable_ctl 0x%x\n", read32(primary + WDT_CTL));
    fprintf(stdout, "disable_secondary 0x%x\n", read32(secondary));
    write32(secondary, 0);
    arm = wdt_arm_seconds(60);
    fprintf(stdout, "arm %d\n", arm);
    fprintf(stdout, "arm_ctl 0x%x\n", read32(primary + WDT_CTL));
    fprintf(stdout, "arm_alarm %u\n", read32(primary + WDT_ALARM) / 24000000u);
    return 0;
}
