/* SPDX-License-Identifier: MIT */
/* Only the partition selected by Aura stage 1. No fallback to a different disk. */
static const char *sf_partition(char *const *items, size_t count)
{
    static const char key[] = "chosen.aurora,efi-system-partition=";
    const char *uuid = NULL;
    for (size_t i = 0; i < count; i++) {
        if (!items[i])
            return NULL;
        if (strncmp(items[i], key, sizeof(key) - 1))
            continue;
        if (uuid)
            return NULL;
        uuid = items[i] + sizeof(key) - 1;
        for (size_t j = 0; j < 36; j++) {
            char c = uuid[j];
            if (j == 8 || j == 13 || j == 18 || j == 23) {
                if (c != '-')
                    return NULL;
            } else if (!(('0' <= c && c <= '9') || ('a' <= c && c <= 'f') ||
                         ('A' <= c && c <= 'F'))) {
                return NULL;
            }
        }
        if (uuid[36] || !strcmp(uuid, "00000000-0000-0000-0000-000000000000"))
            return NULL;
    }
    return uuid;
}

static int sf_dispatch(void)
{
    extern int pdsf_boot_file(const char *);
    next_stage.entry = NULL;
    if (config_lost || chainload_spec || boot_spec || kernel || fdt)
        return -1;
#ifdef SPTM_VIRT_ESP
    if (macos_spec)
        return -1;
#endif
    const char *esp = sf_partition(chosen, chosen_cnt);
    if (!esp || pdsf_boot_file(esp) || !next_stage.entry) {
        next_stage.entry = NULL;
        return -1;
    }
    return 0;
}
