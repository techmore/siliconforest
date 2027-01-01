// SPDX-License-Identifier: MIT
#pragma once
#include <stddef.h>
#include <stdint.h>

struct cs_blob;
enum sf_der_result { SF_DER_INVALID, SF_DER_MISSING, SF_DER_FALSE, SF_DER_TRUE, SF_DER_STRING };
struct sf_der_bytes { const uint8_t *data; size_t length; };

/* Inventory only. Requires a live immutable, structurally validated XNU blob.
 * String storage is borrowed for the same lifetime. No result grants a claim. */
enum sf_der_result sf_der_lookup(struct cs_blob *, struct sf_der_bytes key,
    struct sf_der_bytes *string);
