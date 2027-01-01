// SPDX-License-Identifier: MIT
#pragma once
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <TrustCache/API.h>

/* Bounds are fixed, with no allocation. The lab root needs two entries. */
#define SF_TC_MAX_MODULES 4
#define SF_TC_MAX_ENTRIES 256
#define SF_TC_HEADER_SIZE 24
#define SF_TC_ENTRY_SIZE  22
#define SF_TC_MODULE_MAX  (SF_TC_HEADER_SIZE + SF_TC_MAX_ENTRIES * SF_TC_ENTRY_SIZE)

/* TCReturn_t.component for this implementation, not an Apple component. */
#define SF_TC_COMPONENT 0x5f

/* TCReturn_t.uniqueError */
enum sf_tc_reason {
	SF_TC_OK = 0,
	SF_TC_ARGUMENT,       /* NULL pointer, or a trust cache object already in use */
	SF_TC_RUNTIME,        /* runtime not initialised by sf_trust_cache_runtime_init */
	SF_TC_SEALED,         /* past lockdown */
	SF_TC_TYPE,           /* type not loadable here, or its slots are used */
	SF_TC_CAPACITY,
	SF_TC_FORMAT,         /* malformed or unsupported module */
	SF_TC_UNPINNED,       /* no matching pin, or no pins at all */
	SF_TC_DIGEST,         /* SHA-256 unavailable */
	SF_TC_TOKEN,          /* token does not name an entry of a loaded module */
	SF_TC_ABSENT,
	SF_TC_DUPLICATE,
};

/* SHA-256 covers the exact module, 24 + 22 * num_entries bytes. The type is
 * part of the pin, so an engineering module cannot be replayed as static. */
struct sf_module_pin {
	TCType_t type;
	uint32_t size;
	uint8_t sha256[32];
};
struct sf_module_pins {
	const struct sf_module_pin *pins;
	size_t count;         /* at most SF_TC_MAX_MODULES */
};

/* Trusted integration boundary, intentionally unresolved. The implementer must
 * authenticate the pins independently of the module bytes, device tree and
 * root image. Return NULL on any failure. Never derive a pin from the module
 * being loaded. Storage must be immutable during the call. */
const struct sf_module_pins *sf_trusted_module_pins(void);

/* Replaces the placeholder trustCacheInitializeRuntime. One successful call. */
bool sf_trust_cache_runtime_init(TrustCacheRuntime_t *, TrustCacheMutableRuntime_t *,
    bool allow_second_static, bool allow_engineering);

/* The caller provides XNU's locking: loads exclusive, queries shared. Modules
 * are never unloaded, so tokens stay valid after the lock is dropped. */
TCReturn_t sf_tc_load_module(TrustCacheRuntime_t *, const TCType_t, TrustCache_t *,
    const uintptr_t, const size_t);
TCReturn_t sf_tc_query(const TrustCacheRuntime_t *, TCQueryType_t,
    const uint8_t[kTCEntryHashSize], TrustCacheQueryToken_t *);
TCReturn_t sf_tc_check_uuid(const TrustCacheRuntime_t *, const uint8_t[kUUIDSize],
    const TrustCache_t **);
TCReturn_t sf_tc_get_capabilities(const TrustCache_t *, TCCapabilities_t *);
TCReturn_t sf_tc_token_type(const TrustCacheQueryToken_t *, TCType_t *);
TCReturn_t sf_tc_token_flags(const TrustCacheQueryToken_t *, uint64_t *);
TCReturn_t sf_tc_token_hash_type(const TrustCacheQueryToken_t *, uint8_t *);
/* Read-only views of authenticated v1 modules. Both module outputs required.
 * A returned view remains valid for the lifetime of this runtime. */
TCReturn_t sf_tc_get_module(const TrustCache_t *, const uint8_t **, size_t *);
TCReturn_t sf_tc_get_uuid(const TrustCache_t *, uint8_t[kUUIDSize]);
TCReturn_t sf_tc_token_uuid(const TrustCacheQueryToken_t *, uint8_t[kUUIDSize]);
TCReturn_t sf_tc_token_capabilities(const TrustCacheQueryToken_t *, TCCapabilities_t *);
