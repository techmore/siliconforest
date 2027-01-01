// SPDX-License-Identifier: MIT
#include "claims.h"

// XNU osfmk/kern/cs_blobs.h: embedded SuperBlob and CS_CodeDirectory.
// Use byte reads so unaligned caller buffers work on ARM64 as well.
static uint32_t be32(const uint8_t *p)
{
    return ((uint32_t)p[0] << 24) | ((uint32_t)p[1] << 16) |
           ((uint32_t)p[2] << 8) | p[3];
}

enum sf_claim_inventory sf_inspect_claims(const uint8_t *blob, size_t length, uint64_t offset)
{
    if (!blob || length < 12 || length > UINT32_MAX ||
        be32(blob) != 0xfade0cc0 || be32(blob + 4) != length)
        return SF_CLAIMS_INVALID;
    uint32_t count = be32(blob + 8);
    if (count == 0 || count > (length - 12) / 8)
        return SF_CLAIMS_INVALID;

    // Only the observed one-CodeDirectory profile can prove absence here.
    // XML, DER, CMS, alternates and duplicate slots all require other handling.
    if (count != 1 || be32(blob + 12) != 0)
        return SF_CLAIMS_UNSUPPORTED;
    if (be32(blob + 16) != 20 || length < 20 + 88)
        return SF_CLAIMS_INVALID;
    const uint8_t *cd = blob + 20;
    const size_t n = length - 20;
    if (be32(cd) != 0xfade0c02 || be32(cd + 4) != n)
        return SF_CLAIMS_INVALID;
    if (be32(cd + 8) != 0x20400 || be32(cd + 24) != 0 ||
        cd[36] != 32 || cd[37] != 2 || cd[39] != 12)
        return SF_CLAIMS_UNSUPPORTED;
    // No scatter list, team identifier, extended code size or execution
    // segment fields in this profile. Do not interpret optional formats.
    for (unsigned i = 40; i < 88; i++)
        if (cd[i]) return SF_CLAIMS_UNSUPPORTED;
    uint32_t hashes = be32(cd + 16), identifier = be32(cd + 20);
    uint32_t pages = be32(cd + 28);
    if (!offset || offset > UINT32_MAX || be32(cd + 32) != offset ||
        pages != (offset + 4095) / 4096 || identifier != 88 ||
        hashes <= identifier + 1 || hashes > n || hashes - identifier > 256 ||
        (uint64_t)pages * 32 != n - hashes)
        return SF_CLAIMS_INVALID;
    // Reject early NULs, hidden bytes and nonterminated identifiers.
    for (uint32_t i = identifier; i < hashes - 1; i++)
        if (!cd[i]) return SF_CLAIMS_INVALID;
    if (cd[hashes - 1] != 0) return SF_CLAIMS_INVALID;
    return SF_CLAIMS_ABSENT;
}
