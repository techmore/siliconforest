/* SPDX-License-Identifier: MIT */
/*
 * Linux process only. Runs a stage's own ARM64 pdsf_boot_records() from the record list to the
 * point where the handoff is complete, on ordinary memory mapped at the J314s addresses.
 *
 *   harness OUTPUT < struct input, boot_args, Apple tree, records
 *
 * OUTPUT gets the bytes from the kernel's first page to top_of_kernel_data, as XNU would find
 * them. The object keeps its T8103 check: `flip` passes it as T8103 and changes chip_id after it.
 * Nothing after the first cache clean of the finished image runs, so no CPU is ever started.
 */
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include "adt.h"
#include "heapblock.h"
#include "mcc.h"
#include "memory.h"
#include "sep.h"
#include "soc.h"
#include "xnuboot.h"
#include "log_print.h"

struct input { u64 chip, flip, adt_at, adt_size, records_size; } in;
struct boot_args cur_boot_args;
struct mcc_carveout mcc_carveouts[1];
size_t mcc_carveout_count;
u32 chip_id;
int boot_cpu_idx;
void *adt;
struct vector_args next_stage;
extern int pdsf_boot_records(const u8 *, u64, int);
static const char *output;
static u64 heap;

/* A page with only the marker the loader looks for */
__asm__(".data\n.balign 16384\n.globl _pdsf_el2_start, _pdsf_el2_end\n_pdsf_el2_start:\n"
        ".space 0x3f00\n.ascii \"PDNB1\"\n.space 0xfb\n_pdsf_el2_end:\n.text\n");

int debug_printf(const char *format, ...)
{
    va_list args;
    char buffer[LOG_CAP];
    va_start(args, format);
    format = log_format(format, &args, buffer);
    if (in.flip && !strncmp(format, "PDSF: bootargs: ", 16))
        chip_id = in.flip;
    int ret = vprintf(format, args);
    va_end(args);
    return ret;
}

void unexpected(const char *name)
{
    printf("\n@unexpected %s\n", name);
    exit(3);
}

unsigned int tinf_crc32(const void *data, unsigned int length)
{
    const u8 *p = data;
    u32 crc = ~0u;
    while (length--) {
        crc ^= *p++;
        for (int i = 0; i < 8; i++)
            crc = crc >> 1 ^ (crc & 1 ? 0xedb88320u : 0);
    }
    return ~crc;
}

void *memalign(size_t align, size_t size)
{
    u64 at = (heap + align - 1) & -align;
    heap = at + size;
    return (void *)at;
}

uintptr_t heapblock_high_water(void) { return heap; }
void heapblock_set_limit(void *limit) { (void)limit; }
void ic_ivau_range(void *at, size_t size) { (void)at; (void)size; }

/* test_transfer.py SEED */
size_t sep_get_random(void *buffer, size_t size)
{
    for (size_t i = 0; i < size; i++)
        ((u8 *)buffer)[i] = i * 7 + 1;
    return size;
}

void dc_cvau_range(void *at, size_t size)
{
    static int calls;
    if (!calls++) /* the EL2 page */
        return;
    FILE *f = fopen(output, "wb");
    if (!f || fwrite(at, 1, size, f) != size || fclose(f))
        exit(4);
    puts("@handoff");
    exit(0);
}

static void take(void *to, size_t size)
{
    if (fread(to, 1, size, stdin) != size)
        exit(4);
}

int main(int argc, char **argv)
{
    if (argc != 2)
        return 4;
    output = argv[1];
    setvbuf(stdout, NULL, _IONBF, 0);
    take(&in, sizeof in);
    take(&cur_boot_args, sizeof cur_boot_args);
    void *ram = (void *)cur_boot_args.phys_base;
    if (mmap(ram, cur_boot_args.mem_size, PROT_READ | PROT_WRITE,
             MAP_PRIVATE | MAP_ANONYMOUS | MAP_NORESERVE | MAP_FIXED_NOREPLACE, -1, 0) != ram)
        return 4;
    adt = (void *)in.adt_at;
    take(adt, in.adt_size);
    /* The records end where the heap starts, as the loading stage leaves them. */
    heap = cur_boot_args.top_of_kernel_data;
    u8 *records = (u8 *)((heap - in.records_size) & ~15ull);
    take(records, in.records_size);
    chip_id = in.chip;
    printf("@return %d\n", pdsf_boot_records(records, in.records_size, 1));
    return 0;
}
