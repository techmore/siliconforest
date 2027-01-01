// SPDX-License-Identifier: MIT
#pragma once
#include "types.h"

// Included after Aura's own prototype in chainload.c as well as in the reader.
typedef int sf_load_image_fn(const char *, void **, size_t *, bool *, char *, size_t);
extern sf_load_image_fn rust_load_image;
_Static_assert(__builtin_types_compatible_p(__typeof__(&rust_load_image), sf_load_image_fn *),
               "Aura rust_load_image ABI changed");
extern void rust_free_image(void *, size_t);
extern const u8 *aura_pdsf_verified_end(void);

// Unlike appended RAM, the file has an exact length. Bound every read by
// secboot_check_payloads before it parses the 8-byte tag + u32 + signature.
static inline bool sf_file_envelope(const u8 *bytes, size_t n, bool proxy_request)
{
    if (proxy_request || !bytes || n < 12 + 104 || __builtin_memcmp(bytes, "aura_sig", 8))
        return false;
    u32 header;
    u64 covered;
    __builtin_memcpy(&header, bytes + 8, 4);
    __builtin_memcpy(&covered, bytes + 12 + 24, 8);
    return header >= 12 + 104 && header <= n && covered >= 32 &&
           covered <= 0x40000000ULL && covered == n - header;
}
