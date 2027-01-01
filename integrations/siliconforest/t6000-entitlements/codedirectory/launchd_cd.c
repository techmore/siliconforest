// SPDX-License-Identifier: MIT
#include "launchd_cd.h"
#include "../claims/claims.h"

static uint32_t be(const uint8_t *p)
{
    return (uint32_t)p[0] << 24 | (uint32_t)p[1] << 16 |
        (uint32_t)p[2] << 8 | p[3];
}

static uint32_t le(const uint8_t *p)
{
    return (uint32_t)p[3] << 24 | (uint32_t)p[2] << 16 |
        (uint32_t)p[1] << 8 | p[0];
}

static int equal(const uint8_t *a, const uint8_t *b, size_t n)
{
    for (size_t i = 0; i < n; ++i)
        if (a[i] != b[i]) return 0;
    return 1;
}

enum sf_cd_result sf_launchd_integrity(const uint8_t *f, size_t n,
    const uint8_t expected[32], sf_sha256_fn sha256)
{
    // Thin arm64 MH_EXECUTE only. No fat images or unbounded header walks.
    if (!f || !expected || !sha256 || n < 32 || n > 16 * 1024 * 1024 ||
        le(f) != 0xfeedfacf || le(f+4) != 0x0100000c || le(f+8) ||
        le(f+12) != 2 || le(f+16) > 256 || le(f+20) > n - 32)
        return SF_CD_INVALID;
    size_t off = 32, end = off + le(f+20), limit = 0;
    for (uint32_t i = 0; i < le(f+16); ++i) {
        if (end - off < 8) return SF_CD_INVALID;
        size_t size = le(f+off+4);
        if (size < 8 || size % 8 || size > end - off) return SF_CD_INVALID;
        if (le(f+off) == 0x1d) { // LC_CODE_SIGNATURE
            if (limit || size != 16) return SF_CD_INVALID;
            limit = le(f+off+8);
            if (limit < end || limit > n || n - limit != le(f+off+12))
                return SF_CD_INVALID;
        }
        off += size;
    }
    // Single primary directory. No trailing data, CMS, auxiliary or alternate slots.
    if (off != end || !limit || n-limit < 20+96) return SF_CD_INVALID;
    const uint8_t *s = f + limit, *cd = s + 20;
    if (sf_inspect_claims(s, n - limit, limit) != SF_CLAIMS_ABSENT)
        return SF_CD_INVALID;
    size_t pages = (limit+4095)/4096, bytes = n-limit-20;
    if (be(s) != 0xfade0cc0 || be(s+4) != n-limit || be(s+8) != 1 ||
        be(s+12) || be(s+16) != 20 || be(cd) != 0xfade0c02 ||
        be(cd+4) != bytes || bytes != 96 + pages*32 ||
        be(cd+8) != 0x20400 || be(cd+12) != 0x20002 ||
        be(cd+16) != 96 || be(cd+20) != 88 || be(cd+24) ||
        be(cd+28) != pages || be(cd+32) != limit ||
        be(cd+36) != 0x2002000c ||
        !equal(cd+88, (const uint8_t *)"launchd", 8))
        return SF_CD_INVALID;
    for (size_t i = 40; i < 88; ++i)
        if (cd[i]) return SF_CD_INVALID;

    uint8_t hash[32];
    if (sha256(cd, bytes, hash)) return SF_CD_HASH_ERROR;
    if (!equal(hash, expected, 32)) return SF_CD_DIGEST_MISMATCH;
    for (size_t i = 0; i < pages; ++i) {
        size_t remaining = limit - i*4096;
        if (sha256(f+i*4096, remaining < 4096 ? remaining : 4096, hash))
            return SF_CD_HASH_ERROR;
        if (!equal(hash, cd+96+i*32, 32)) return SF_CD_PAGE_MISMATCH;
    }
    return SF_CD_INTEGRITY_ONLY;
}
