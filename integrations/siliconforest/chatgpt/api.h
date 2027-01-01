// SPDX-License-Identifier: MIT
// The public Chromium seatbelt.cc declarations describe these six imports.
#pragma once
#include <stddef.h>
#include <stdint.h>

struct sandbox_params {
    const char **pairs;
    size_t used, available;
};
struct sandbox_profile {
    char *builtin;
    const uint8_t *data;
    size_t size;
};
#define SF_API __attribute__((visibility("default")))
SF_API struct sandbox_params *sandbox_create_params(void);
SF_API int sandbox_set_param(struct sandbox_params *, const char *, const char *);
SF_API void sandbox_free_params(struct sandbox_params *);
SF_API struct sandbox_profile *sandbox_compile_string(const char *, struct sandbox_params *, char **);
SF_API int sandbox_apply(struct sandbox_profile *);
SF_API void sandbox_free_profile(struct sandbox_profile *);
