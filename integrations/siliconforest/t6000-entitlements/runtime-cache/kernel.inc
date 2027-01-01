// SPDX-License-Identifier: MIT
// Appended to the lab copy of XNU bsd/kern/kern_trustcache.c by default.nix.
#if CONFIG_SPTM || PMAP_CS_PPL_MONITOR
#error "the monitor owns the trust cache runtime in this configuration"
#endif
#include <kern/startup.h>
#include <libkern/crypto/crypto_internal.h>
#include <libkern/crypto/sha2.h>
#include "sf_cache.h"

_Static_assert(TRUST_CACHE_INTERFACE_VERSION == 4, "audit TrustCache ABI");
#define SF_TC_ABI(fn, type) _Static_assert( \
	__builtin_types_compatible_p(__typeof__(&fn), type), #type " ABI mismatch")
SF_TC_ABI(sf_tc_load_module, loadModule_t);
SF_TC_ABI(sf_tc_query, query_t);
SF_TC_ABI(sf_tc_check_uuid, checkRuntimeForUUID_t);
SF_TC_ABI(sf_tc_get_capabilities, getCapabilities_t);
SF_TC_ABI(sf_tc_get_module, getModule_t);
SF_TC_ABI(sf_tc_get_uuid, getUUID_t);
SF_TC_ABI(sf_tc_token_uuid, queryGetUUID_t);
SF_TC_ABI(sf_tc_token_capabilities, queryGetCapabilities_t);
SF_TC_ABI(sf_tc_token_type, queryGetTCType_t);
SF_TC_ABI(sf_tc_token_flags, queryGetFlags_t);
SF_TC_ABI(sf_tc_token_hash_type, queryGetHashType_t);

static bool
sf_tc_writable(void)
{
	return startup_phase < STARTUP_SUB_LOCKDOWN;
}

/* SHA256_Init dereferences g_crypto_funcs, which is NULL until the
 * corecrypto kext registers. Refuse instead of faulting during boot. */
static bool
sf_tc_sha256(const uint8_t *data, size_t size, uint8_t out[32])
{
	if (!g_crypto_funcs || !g_crypto_funcs->ccsha256_di) {
		return false;
	}
	SHA256_CTX ctx;
	SHA256_Init(&ctx);
	SHA256_Update(&ctx, data, size);
	SHA256_Final(out, &ctx);
	return true;
}
#include "sf_cache.inc"
