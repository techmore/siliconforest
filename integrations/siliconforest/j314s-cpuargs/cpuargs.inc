/* SPDX-License-Identifier: MIT */
/* Offline lab only: inserted into a private copy of pdsf_boot.c by overlay.py, behind the
 * T8103 check. The CPU count of a J314s command line, 1 to 10, or -1. The rules are those of
 * t6000-stage/aura-schema.c, and no spelling may reach XNU that is not counted here: XNU also
 * takes an argument without a value, and panics on cpus= together with cpumask=. */
static int j314s_cmdline_cpus(const char *cmdline)
{
    static const char *const names[3] = {"cpus", "sfcpuheld", "cpumask"};
    int seen[3] = {0}, cpus;

    for (const char *p = cmdline; *p;) {
        const char *start;
        size_t len;

        while (*p == ' ')
            p++;
        start = p;
        while (*p && *p != ' ' && *p != '=')
            p++;
        len = (size_t)(p - start);
        for (int i = 0; i < 3; i++)
            seen[i] += len == strlen(names[i]) && !memcmp(start, names[i], len);
        while (*p && *p != ' ')
            p++;
    }
    cpus = pdsf_cmdline_cpus(cmdline, PDSF_J314S_CPUS);
    if (cpus < 1 || seen[0] != 1 || seen[1] != (cpus > 1) || seen[2])
        return -1;
    if (cpus > 1 && !pdsf_cmdline_has(cmdline, "sfcpuheld=1"))
        return -1;
    return cpus;
}
