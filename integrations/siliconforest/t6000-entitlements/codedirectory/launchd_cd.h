// SPDX-License-Identifier: MIT
#pragma once
#include <stddef.h>
#include <stdint.h>

typedef int (*sf_sha256_fn)(const uint8_t *, size_t, uint8_t out[32]);
enum sf_cd_result {
    SF_CD_INVALID, SF_CD_HASH_ERROR, SF_CD_DIGEST_MISMATCH,
    SF_CD_PAGE_MISMATCH, SF_CD_INTEGRITY_ONLY
};

/* Immutable file snapshot. Digest must come from a separate trusted source.
 * No result constitutes authentication, authorization or an entitlement. */
enum sf_cd_result sf_launchd_integrity(const uint8_t *file, size_t length,
    const uint8_t expected_cd_sha256[32], sf_sha256_fn sha256);
