// SPDX-License-Identifier: MIT
#include "xnuboot.h"
#include "aura-file.h"
#include <stdio.h>
#include <stdarg.h>
#include <string.h>
#include "log_print.h"

struct boot_args cur_boot_args;
u32 chip_id = 0x6000;
extern int secboot_check_payloads(u8 *, u8 **);
extern int aura_pdsf_start(const u8 *, const u8 *);
static char verdict[64];
static int rejected_chip;

int debug_printf(const char *format, ...)
{
    va_list args;
    va_start(args, format);
    char buffer[LOG_CAP], text[320];
    format = log_format(format, &args, buffer);
    int r = vsnprintf(text, sizeof text, format, args);
    va_end(args);
    rejected_chip += strstr(text, "this stage boots T8103 only") != NULL;
    if (strstr(text, "policy enforce"))
        sscanf(text, "secboot: payloads: %63s", verdict);
    return r;
}

#define CHECK(expr) do { if (!(expr)) { fprintf(stderr, "%s: %s (%s)\n", name, #expr, verdict); return 1; } } while (0)

int main(void)
{
#ifdef SF_FULL_RECORDS
    static u8 blob[64 << 20];
    const char *name = "complete-lab-payload";
    size_t n = fread(blob, 1, sizeof blob, stdin);
    CHECK(n && feof(stdin) && !ferror(stdin));
    CHECK(sf_file_envelope(blob, n, false));
    u8 *payload = NULL;
    int result = secboot_check_payloads(blob, &payload);
    if (result) {
        CHECK(!aura_pdsf_verified_end() && !strcmp(verdict, "bad-signature"));
        return 2;
    }
    CHECK(!strcmp(verdict, "verified") && payload == blob + 4096 &&
          aura_pdsf_verified_end() == blob + n);
    cur_boot_args.phys_base = (u64)blob;
    cur_boot_args.mem_size = n;
    cur_boot_args.top_of_kernel_data = (u64)blob + n;
    CHECK(aura_pdsf_start(payload, blob + n) < 0 && rejected_chip == 1);
#else
    static u8 blob[65536];
    static const struct { const char *file, *expect; } tests[] = {
        {"lab-good", "verified"},
        {"lab-changed-payload", "bad-signature"},
        {"lab-changed-signature", "bad-signature"},
        {"lab-untrusted", "unknown-key"},
        {"lab-rollback", "rollback"},
        {"lab-wrong-form", "bad-format"},
        {"lab-truncated", NULL},
        {"lab-trailing", NULL},
        {"lab-unsigned", NULL},
        {"lab-good", "verified"},
    };
    for (size_t i = 0; i < sizeof tests / sizeof tests[0]; i++) {
        const char *name = tests[i].file;
        FILE *file = fopen(name, "rb");
        CHECK(file);
        size_t n = fread(blob, 1, sizeof blob, file);
        CHECK(n && feof(file) && !ferror(file));
        fclose(file);
        if (!sf_file_envelope(blob, n, false)) {
            CHECK(!tests[i].expect);
            printf("%s rejected before verification\n", name);
            continue;
        }
        u8 *payload;
        verdict[0] = 0;
        int result = secboot_check_payloads(blob, &payload);
        CHECK(tests[i].expect && !strcmp(verdict, tests[i].expect));
        if (!strcmp(verdict, "verified")) {
            CHECK(!result && payload == blob + 4096 && aura_pdsf_verified_end() == blob + n);
            cur_boot_args.phys_base = (u64)blob;
            cur_boot_args.mem_size = n;
            cur_boot_args.top_of_kernel_data = (u64)blob + n;
            rejected_chip = 0;
            CHECK(aura_pdsf_start(payload, blob + n) < 0 && rejected_chip == 1);
            printf("%s verified, T6000 stopped at chip guard\n", name);
        } else {
            CHECK(result && !aura_pdsf_verified_end());
            printf("%s %s\n", name, verdict);
        }
    }
#endif
    return 0;
}
