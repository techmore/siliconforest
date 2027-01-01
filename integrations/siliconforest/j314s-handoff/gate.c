/* SPDX-License-Identifier: MIT */
/* The patched loader object still refuses T6000 first. Everything past the chip check is left
 * unresolved at link time, so a build that got further would crash instead of passing. */
#include "xnuboot.h"
#include "log_print.h"
#include <stdio.h>
#include <string.h>

struct boot_args cur_boot_args;
u32 chip_id = 0x6000;
extern int pdsf_boot_records(const u8 *, u64, int);
static int refused;

int debug_printf(const char *format, ...)
{
    va_list args;
    char buffer[LOG_CAP];
    va_start(args, format);
    format = log_format(format, &args, buffer);
    refused += strstr(format, "this stage boots T8103 only") != NULL;
    int ret = vprintf(format, args);
    va_end(args);
    return ret;
}

int main(void)
{
    static const u8 end[32] __attribute__((aligned(16))) = {'P', 'D', 'S', 'F', 1};
    cur_boot_args.phys_base = (u64)end;
    cur_boot_args.mem_size = sizeof end;
    cur_boot_args.top_of_kernel_data = (u64)end + sizeof end;
    return !(pdsf_boot_records(end, sizeof end, 1) == -1 && refused == 1);
}
