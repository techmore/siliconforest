// SPDX-License-Identifier: MIT
#pragma once
#include <stdint.h>
#include <stddef.h>

// These are inventory states, never authorization results. Neither signature
// validation nor policy decisions belong to this parser. No state grants a claim.
enum sf_claim_inventory {
    SF_CLAIMS_INVALID = 0,
    SF_CLAIMS_UNSUPPORTED = 1,
    SF_CLAIMS_ABSENT = 2
};

// Input is the exact bounded LC_CODE_SIGNATURE payload and its file offset.
enum sf_claim_inventory sf_inspect_claims(const uint8_t *blob, size_t length, uint64_t offset);
