/* SPDX-License-Identifier: MIT */
/*
 * Aura's unmodified wdt.c and the loader's own arming block (arm.inc, cut from pdsf_boot.c) in
 * one Linux process. The registers are ordinary memory at the J314s addresses.
 */
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include "wdt.c"

void *adt = "tree";
static u32 version;
/* /arm-io/wdt reg, Aurora's t6000-j314s tree */
static const u64 regs[][2] = {{0x2922b0000, 0x4000}, {0x2922b8020, 4}, {0x2922b802c, 4}, {0x2922b8008, 4}};

int debug_printf(const char *format, ...) { (void)format; return 0; }
void dc_cvac_range(void *addr, size_t length) { (void)addr; (void)length; }
int adt_path_offset_trace(const void *tree, const char *path, int *offsets)
{
    (void)tree; (void)offsets;
    return strcmp(path, "/arm-io/wdt") ? -1 : 1;
}
int adt_get_reg(const void *tree, int *path, const char *prop, int idx, u64 *addr, u64 *size)
{
    (void)tree; (void)path; (void)prop;
    if (idx > 3)
        return -1;
    *addr = regs[idx][0];
    if (size)
        *size = regs[idx][1];
    return 0;
}
const void *adt_getprop(const void *tree, int node, const char *name, u32 *len)
{
    (void)tree; (void)node;
    if (strcmp(name, "wdt-version"))
        return NULL;
    if (len)
        *len = 4;
    return &version;
}
int adt_getprop_copy(const void *tree, int node, const char *name, void *out, size_t len)
{
    const void *p = adt_getprop(tree, node, name, NULL);
    if (!p || len != 4)
        return -1;
    memcpy(out, p, len);
    return 4;
}

#define fail(...) return -1
#include "arm.inc"

int main(int argc, char **argv)
{
    if (argc != 4 || mmap((void *)0x2922b0000, 0x10000, PROT_READ | PROT_WRITE,
                          MAP_PRIVATE | MAP_ANONYMOUS | MAP_FIXED_NOREPLACE, -1, 0) != (void *)0x2922b0000)
        return 4;
    version = atoi(argv[1]);
    bool trial = atoi(argv[3]);
    /* main.c watchdog_init, ESP stage 2 */
    wdt_disable();
    int boot = trial ? wdt_arm_trial() : wdt_arm_boot();
    int arm = loader_arm(atoi(argv[2]));
    u32 armed = read32(0x2922b001c);
    /* main.c hand-off. The page is called next. */
    if (!trial)
        wdt_disarm_boot();
    fprintf(stdout, "%d %d %x %x %u\n", boot, arm, armed, read32(0x2922b001c), read32(0x2922b0014) / 24000000);
    return 0;
}
