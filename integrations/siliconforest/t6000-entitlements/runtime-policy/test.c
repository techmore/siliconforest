// SPDX-License-Identifier: MIT
// Host-only regression input. No digest or OpenSSL dependency enters XNU.
#include <assert.h>
#include <stdio.h>
#include <openssl/sha.h>
#include <stdint.h>
#include <string.h>
static void sf_hash_directory(const uint8_t *p, size_t n, uint8_t out[32])
{
    assert(SHA256(p, n, out));
}
#include "match.h"

int main(void)
{
    uint8_t buf[7668], pins[2][32] = {{0}}, digest[32];
    assert(!fseek(stdin, 963808, SEEK_SET));
    assert(fread(buf, 1, sizeof buf, stdin) == sizeof buf && fgetc(stdin) == EOF);
    const char *hex = "21306ab4e9d9bf7da8ee17cdd9b43208a9d14f6a1b94dc5ad447b912b32f85bc";
    for (int i = 0; i < 32; ++i)
        assert(sscanf(hex + i*2, "%2hhx", &pins[1][i]) == 1);
    sf_hash_directory(buf + 20, sizeof buf - 20, digest);
    struct sf_authenticated_list list = {pins, 2};
#define MATCH(L) sf_directory_matches(buf, sizeof buf, buf+20, digest, (L))
    assert(MATCH(&list));
    assert(!MATCH(NULL));
    list.count = 0;
    assert(!MATCH(&list));
    list.count = 257;
    assert(!MATCH(&list));
    list.count = 2;
    pins[1][31] ^= 1;
    assert(!MATCH(&list));
    pins[1][31] ^= 1;
    digest[0] ^= 1;
    assert(!MATCH(&list));
    digest[0] ^= 1;
    assert(!sf_directory_matches(buf, sizeof buf, buf+21, digest, &list));
    for (size_t i = 0; i < sizeof buf; ++i)
        assert(!sf_directory_matches(buf, i, buf+20, digest, &list));
    buf[sizeof buf-1] ^= 1;
    assert(!MATCH(&list));
    buf[sizeof buf-1] ^= 1;
    buf[35] |= 4; // even a matching pin cannot introduce unsupported flags
    sf_hash_directory(buf+20, sizeof buf-20, digest);
    memcpy(pins[1], digest, 32);
    assert(!MATCH(&list));
    puts("PASS launchd full CD pin, absent/oversize list, corrupt tail, wrong selection, truncation, flags");
}
