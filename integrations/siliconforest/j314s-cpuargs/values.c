/* SPDX-License-Identifier: MIT */
/* For each command line on stdin: what this check, the offline schema and XNU make of it.
 * xnu.inc holds XNU's own boot argument functions, cut from the pinned source by the test. */
#include <stdbool.h>
#include <stdio.h>
#include "aura-schema.h"
#include "cpuargs.inc"
typedef int boolean_t;
#define TRUE  1
#define FALSE 0
#define NUM   0
#define STR   1
struct i24 { int32_t i24 : 24; };
typedef boolean_t (*argsep_func_t)(char c);
#include "xnu.inc"

static int xnu(char *line, const char *name)
{
    int value = -1000;
    return PE_parse_boot_argn_internal(line, name, &value, sizeof value, FALSE) ? value : -2000;
}

int main(void)
{
    char line[2 * PDSF_CMDLINE_MAX];
    while (fgets(line, sizeof line, stdin)) {
        struct aura_cpu_plan plan = {0};
        line[strcspn(line, "\n")] = 0;
        aura_offline_cpus("J314s", 0x6000, 0x3ff, line, &plan);
        printf("%d %u %d %d %d\n", j314s_cmdline_cpus(line), plan.requested, xnu(line, "cpus"),
               xnu(line, "sfcpuheld"), xnu(line, "cpumask"));
    }
    return 0;
}
