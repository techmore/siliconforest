// SPDX-License-Identifier: MIT
#include "xnuboot.h"
#include <stdio.h>
#include <stdarg.h>
#include <stdlib.h>
#include "log_print.h"
#include <string.h>

static int rejected_chip, lab_stop;

struct boot_args cur_boot_args;
u32 chip_id;
extern int aura_pdsf_start(const u8 *, const u8 *);

int debug_printf(const char *format, ...)
{
    va_list args;
    va_start(args, format);
    char buffer[LOG_CAP];
    format = log_format(format, &args, buffer);
    rejected_chip += strstr(format, "this stage boots T8103 only") != NULL;
    lab_stop += strstr(format, "Aura startup lab: stop") != NULL;
    int result = vprintf(format, args);
    va_end(args);
    return result;
}

#define CHECK(expr) do { if (!(expr)) { fprintf(stderr, "failed: %s\n", #expr); return 1; } } while (0)
int main(int argc, char **argv)
{
    // Minimal PDSF_END for the built-in gate checks, or an actual packed
    // record list. This unit test starts at the post-verification boundary.
    u8 record[32] = {'P', 'D', 'S', 'F', 1};
    u8 *data = record;
    size_t n = sizeof record;
    if (argc == 2) {
        FILE *input = fopen(argv[1], "rb");
        CHECK(input && !fseek(input, 0, SEEK_END));
        long size = ftell(input);
        CHECK(size >= 32 && size <= 128 * 1024 * 1024 && !fseek(input, 0, SEEK_SET));
        n = size;
        data = malloc(n);
        CHECK(data && fread(data, 1, n, input) == n);
        fclose(input);
    }
    cur_boot_args.phys_base = (u64)data;
    cur_boot_args.mem_size = n;
    cur_boot_args.top_of_kernel_data = (u64)data + n;
    chip_id = 0x6000;
    CHECK(aura_pdsf_start(data, NULL) < 0);
    CHECK(aura_pdsf_start(data, data + n - 1) < 0);
    CHECK(!rejected_chip && !lab_stop);
    CHECK(aura_pdsf_start(data, data + n) < 0);
    CHECK(rejected_chip == 1 && !lab_stop);
    chip_id = 0x8103;
    CHECK(aura_pdsf_start(data, data + n) < 0);
    cur_boot_args.top_of_kernel_data--;
    CHECK(aura_pdsf_start(data, data + n) < 0);
    cur_boot_args.top_of_kernel_data++;
    data[0] = 0;
    CHECK(aura_pdsf_start(data, data + n) == 1);
    CHECK(rejected_chip == 1 && lab_stop == 1);
    if (data != record)
        free(data);
    return 0;
}
