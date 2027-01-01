// SPDX-License-Identifier: MIT
// Private split compile/apply API for the SiliconForest sandbox compiler and kext.
#include "api.h"
#include "sbpl.h"
#include "sandbox_profile.h"
#include <errno.h>
#include <stdlib.h>
#include <string.h>

extern int __mac_syscall(const char *, int, void *);

struct sandbox_params *sandbox_create_params(void) {
    return calloc(1, sizeof(struct sandbox_params));
}

int sandbox_set_param(struct sandbox_params *p, const char *key, const char *value) {
    if (!p || !key || !*key || !value) {
        errno = EINVAL;
        return -1;
    }
    for (size_t i = 0; i < p->used; i += 2) {
        if (!strcmp(key, p->pairs[i])) {
            errno = EEXIST;
            return -1;
        }
    }
    if (p->used > SIZE_MAX / sizeof(*p->pairs) - 3) {
        errno = EOVERFLOW;
        return -1;
    }
    const char **next = realloc(p->pairs, (p->used + 3) * sizeof(*p->pairs));
    if (!next) return -1;
    p->pairs = next;
    p->pairs[p->used] = NULL;
    char *k = strdup(key), *v = strdup(value);
    if (!k || !v) {
        free(k);
        free(v);
        errno = ENOMEM;
        return -1;
    }
    p->pairs[p->used++] = k;
    p->pairs[p->used++] = v;
    p->pairs[p->used] = NULL;
    return 0;
}

void sandbox_free_params(struct sandbox_params *p) {
    if (!p) return;
    for (size_t i = 0; i < p->used; ++i) free((void *)p->pairs[i]);
    free(p->pairs);
    free(p);
}

struct sandbox_profile *sandbox_compile_string(const char *source, struct sandbox_params *params,
                                                char **error) {
    if (error) *error = NULL;
    if (!source || !*source) {
        errno = EINVAL;
        return NULL;
    }
    char *message = NULL;
    void *bytes = NULL;
    size_t size = 0;
    if (sbpl_compile(source, params ? params->pairs : NULL, NULL, &bytes, &size, &message)) {
        if (error) *error = message;
        else free(message);
        errno = EINVAL;
        return NULL;
    }
    struct sandbox_profile *out = calloc(1, sizeof(*out));
    if (!out) {
        free(bytes);
        return NULL;
    }
    out->data = bytes;
    out->size = size;
    return out;
}

int sandbox_apply(struct sandbox_profile *profile) {
    // The child receives the compiler's bytes, not the parent's pointers.
    // Validate the outer ABI here. The kernel validates the policy itself.
    if (!profile || profile->builtin || !profile->data ||
        profile->size < sizeof(struct sb_profile_header) || profile->size > SB_PROFILE_MAX_SIZE) {
        errno = EINVAL;
        return -1;
    }
    struct sb_set_profile_args args = {
        .profile = (uint64_t)(uintptr_t)profile->data,
        .size = profile->size
    };
    return __mac_syscall(SB_POLICY_NAME, SB_CALL_SET_PROFILE, &args);
}

void sandbox_free_profile(struct sandbox_profile *p) {
    if (!p) return;
    free((void *)p->data);
    free(p);
}
