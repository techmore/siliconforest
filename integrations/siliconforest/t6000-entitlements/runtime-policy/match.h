// SPDX-License-Identifier: MIT
#pragma once
#include "trust.h"
#include "claims.h"

static inline bool
sf_directory_matches(const uint8_t *base, size_t n, const uint8_t *selected,
    const uint8_t *cdhash, const struct sf_authenticated_list *list)
{
    if (!base || n < 108 || n > 1024 * 1024 || selected != base + 20 ||
        !cdhash || !list || !list->digests || !list->count || list->count > 256)
        return false;
    const uint8_t *cd = selected;
    uint32_t limit = ((uint32_t)cd[32] << 24) | ((uint32_t)cd[33] << 16) |
        ((uint32_t)cd[34] << 8) | cd[35];
    // CS_ADHOC | CS_LINKER_SIGNED only, platform zero.
    if (cd[12] || cd[13] != 2 || cd[14] || cd[15] != 2 || cd[38] ||
        sf_inspect_claims(base, n, limit) != SF_CLAIMS_ABSENT)
        return false;
    uint8_t digest[32];
    sf_hash_directory(cd, n - 20, digest);
    // XNU's 20-byte cdhash is a consistency check, never the trust anchor.
    if (__builtin_memcmp(digest, cdhash, 20)) return false;
    for (size_t i = 0; i < list->count; i++)
        if (!__builtin_memcmp(digest, list->digests[i], 32)) return true;
    return false;
}
