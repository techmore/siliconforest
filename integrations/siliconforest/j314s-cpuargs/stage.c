/* SPDX-License-Identifier: MIT */
/* Run a stage's own ARM64 pdsf_boot_records() on record lists from stdin, up to the kernel
 * record, which is never valid here. Anything past that is unresolved at link time and would
 * crash. The object keeps its T8103 check: "flip" passes it as T8103 and only then changes
 * chip_id, to reach the T6000 code of an otherwise refused stage. */
#include "xnuboot.h"
#include "log_print.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

struct boot_args cur_boot_args;
u32 chip_id;
extern int pdsf_boot_records(const u8 *, u64, int);
static u32 flip;

int debug_printf(const char *format, ...)
{
    va_list args;
    char buffer[LOG_CAP];
    va_start(args, format);
    format = log_format(format, &args, buffer);
    /* The first message after the check that is also before the CPU arguments. */
    if (flip && !strncmp(format, "PDSF: bootargs: ", 16))
        chip_id = flip;
    int ret = vprintf(format, args);
    va_end(args);
    return ret;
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

int main(void)
{
    static u8 payload[0x4000] __attribute__((aligned(16)));
    u32 head[3]; /* chip, chip after the check or 0, size */

    while (fread(head, sizeof head, 1, stdin) == 1) {
        if (head[2] > sizeof payload || fread(payload, 1, head[2], stdin) != head[2])
            return 2;
        chip_id = head[0];
        flip = head[1];
        cur_boot_args.phys_base = (u64)payload;
        cur_boot_args.mem_size = head[2];
        cur_boot_args.top_of_kernel_data = (u64)payload + head[2];
        printf("RETURN %d\n", pdsf_boot_records(payload, head[2], 1));
    }
    return 0;
}
