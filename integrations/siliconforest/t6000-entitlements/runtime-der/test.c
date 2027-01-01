// SPDX-License-Identifier: MIT
// Host adapters for the two functions extracted from pinned ubc_subr.c.
#include <arpa/inet.h>
#include <assert.h>
#include <stdbool.h>
#include <stdio.h>
#include <string.h>
#include <openssl/sha.h>
#define CS_HASH_MAX_SIZE 64
#define CS_VALID 1
#define CSMAGIC_EMBEDDED_DER_ENTITLEMENTS 0xfade7172
#define CSSLOT_DER_ENTITLEMENTS 7
#define CS_HASHTYPE_SHA256 2
#define EBADEXEC 85
typedef struct { uint32_t magic, length; } CS_GenericBlob;
typedef struct {
    uint32_t magic, length, version, flags, hashOffset, identOffset, nSpecialSlots,
        nCodeSlots, codeLimit;
    uint8_t hashSize, hashType;
    uint8_t rest[512];
} CS_CodeDirectory;
union cs_hash_union { SHA256_CTX ctx; };
struct hash {
    unsigned cs_digest_size, cs_size;
    void (*cs_init)(union cs_hash_union *);
    void (*cs_update)(union cs_hash_union *, const void *, size_t);
    void (*cs_final)(uint8_t *, union cs_hash_union *);
};
struct cs_blob {
    const CS_CodeDirectory *csb_cd;
    const CS_GenericBlob *csb_der_entitlements_blob;
    unsigned csb_flags;
    const struct hash *csb_hashtype;
};
static void init(union cs_hash_union *u) { assert(SHA256_Init(&u->ctx)); }
static void update(union cs_hash_union *u, const void *p, size_t n)
{ assert(SHA256_Update(&u->ctx, p, n)); }
static void finish(uint8_t *out, union cs_hash_union *u) { assert(SHA256_Final(out, &u->ctx)); }
#include "xnu.inc"
#include "lookup.inc"

int main(void)
{
    CS_CodeDirectory cd;
    union { CS_GenericBlob header; uint8_t bytes[65536]; } der;
    assert(fread(&cd, 1, 320, stdin) == 320);
    size_t n = fread(der.bytes, 1, sizeof der.bytes, stdin);
    assert(n == ntohl(der.header.length) && n < sizeof der.bytes);
    assert(ntohl(cd.hashOffset) == 320 && ntohl(cd.nSpecialSlots) == 7);
    struct hash type = {32, 32, init, update, finish};
    struct cs_blob blob = {&cd, &der.header, CS_VALID, &type};
    struct sf_der_bytes out;
#define GET(k) sf_der_lookup(&blob, (struct sf_der_bytes){(const uint8_t *)(k), sizeof(k)-1}, &out)
    assert(GET("a") == SF_DER_TRUE);
    assert(GET("blocked") == SF_DER_FALSE);
    assert(GET("block") == SF_DER_MISSING);
    assert(GET("name") == SF_DER_STRING && out.length == 3 && !memcmp(out.data, "lab", 3));
    blob.csb_flags = 0;
    assert(GET("name") == SF_DER_INVALID && !out.data && !out.length);
    blob.csb_flags = CS_VALID;
    for (size_t i = 8; i < n; i++) {
        der.bytes[i] ^= 1;
        assert(GET("a") == SF_DER_INVALID);
        der.bytes[i] ^= 1;
    }
    uint8_t *slot = (uint8_t *)&cd + 320 - 7 * 32;
    // Recompute slot hashes for malformed inputs to reach the parser.
    for (size_t i = 8; i < n; i++) {
        der.header.length = htonl(i);
        assert(SHA256(der.bytes, i, slot));
        assert(GET("a") == SF_DER_INVALID);
    }
    der.header.length = htonl(n);
    const uint8_t bad[][2] = {{8, 0x31}, {9, 0x80}, {12, 2}, {13, 0x30},
        {22, 1}, {27, 'A'}, {43, 0}, {45, 0x04}, {49, 0}};
    for (size_t i = 0; i < sizeof bad / sizeof *bad; i++) {
        uint8_t *p = der.bytes + bad[i][0], original = *p;
        *p = bad[i][1];
        assert(SHA256(der.bytes, n, slot));
        assert(GET("a") == SF_DER_INVALID && !out.data);
        *p = original;
    }
    puts("PASS typed DER lookup, XNU slot verification, invalidation and malformed input");
}
