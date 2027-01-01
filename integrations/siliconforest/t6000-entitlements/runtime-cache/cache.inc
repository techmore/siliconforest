// SPDX-License-Identifier: MIT
// Included by kernel.inc in XNU and by test.c on the host. The includer defines
// sf_tc_sha256, sf_tc_writable and SECURITY_READ_ONLY_LATE.
#include "cache.h"

struct sf_tc_module {
	const TrustCache_t *owner;
	TCType_t type;
	uint32_t size;
	uint32_t entries;
	uint8_t bytes[SF_TC_MODULE_MAX];
};

struct sf_tc_state {
	bool ready;
	bool second_static;
	bool engineering;
	uint32_t count;
	struct sf_tc_module modules[SF_TC_MAX_MODULES];
};

/* Written only before lockdown. Modules are private copies, so a later write
 * to the boot loader's region cannot change what was authenticated. */
static SECURITY_READ_ONLY_LATE(struct sf_tc_state) sf_tc_state;

static inline TCReturn_t
sf_tc_result(uint8_t error, enum sf_tc_reason reason)
{
	return (TCReturn_t){ SF_TC_COMPONENT, error, (uint32_t)reason };
}
#define SF_TC_FAIL(reason) sf_tc_result(kTCReturnError, (reason))
#define SF_TC_SUCCESS      sf_tc_result(kTCReturnSuccess, SF_TC_OK)

static inline uint32_t
sf_tc_le32(const uint8_t *p)
{
	return p[0] | (uint32_t)p[1] << 8 | (uint32_t)p[2] << 16 | (uint32_t)p[3] << 24;
}

static inline bool
sf_tc_runtime_ok(const TrustCacheRuntime_t *rt)
{
	return rt && sf_tc_state.ready && rt->tcr_private == &sf_tc_state;
}

bool
sf_trust_cache_runtime_init(TrustCacheRuntime_t *rt, TrustCacheMutableRuntime_t *mut,
    bool allow_second_static, bool allow_engineering)
{
	if (!rt || !mut || sf_tc_state.ready || rt->tcr_private ||
	    mut->tcmr_private || !sf_tc_writable()) {
		return false;
	}
	sf_tc_state.second_static = allow_second_static;
	sf_tc_state.engineering = allow_engineering;
	sf_tc_state.ready = true;
	rt->allowSecondStaticTC = allow_second_static;
	rt->allowEngineeringTC = allow_engineering;
	rt->tcr_private = &sf_tc_state;
	mut->tcmr_private = &sf_tc_state;
	return true;
}

/* Strict v1 profile. The bytes are the private copy. */
static bool
sf_tc_well_formed(const struct sf_tc_module *m)
{
	uint8_t uuid = 0;
	for (size_t i = 4; i < 20; i++) {
		uuid |= m->bytes[i];
	}
	if (!uuid) {
		return false;
	}
	const uint8_t *e = m->bytes + SF_TC_HEADER_SIZE;
	for (uint32_t i = 0; i < m->entries; i++, e += SF_TC_ENTRY_SIZE) {
		/* Ascending and unique. SHA-256 directories, no amfid flag. */
		if (e[20] != 2 || e[21] ||
		    (i && __builtin_memcmp(e - SF_TC_ENTRY_SIZE, e, kTCEntryHashSize) >= 0)) {
			return false;
		}
	}
	return true;
}

static enum sf_tc_reason
sf_tc_authenticate(const struct sf_tc_module *m)
{
	const struct sf_module_pins *list = sf_trusted_module_pins();
	uint8_t digest[32];
	if (!list || !list->pins || !list->count || list->count > SF_TC_MAX_MODULES) {
		return SF_TC_UNPINNED;
	}
	if (!sf_tc_sha256(m->bytes, m->size, digest)) {
		return SF_TC_DIGEST;
	}
	for (size_t i = 0; i < list->count; i++) {
		const struct sf_module_pin *p = &list->pins[i];
		if (p->type == m->type && p->size == m->size &&
		    !__builtin_memcmp(p->sha256, digest, sizeof digest)) {
			return SF_TC_OK;
		}
	}
	return SF_TC_UNPINNED;
}

TCReturn_t
sf_tc_load_module(TrustCacheRuntime_t *rt, const TCType_t type, TrustCache_t *tc,
    const uintptr_t addr, const size_t size)
{
	struct sf_tc_state *s = &sf_tc_state;
	if (!sf_tc_runtime_ok(rt)) {
		return SF_TC_FAIL(SF_TC_RUNTIME);
	}
	if (!sf_tc_writable()) {
		return SF_TC_FAIL(SF_TC_SEALED);
	}
	if (!tc || tc->tc_data || tc->tc_length || !addr || size > UINTPTR_MAX - addr) {
		return SF_TC_FAIL(SF_TC_ARGUMENT);
	}
	uint32_t same = 0;
	for (uint32_t i = 0; i < s->count; i++) {
		if (s->modules[i].owner == tc) {
			return SF_TC_FAIL(SF_TC_ARGUMENT);
		}
		same += s->modules[i].type == type;
	}
	/* Every other type needs an Image4 manifest, which is not handled here. */
	if (!(type == kTCTypeStatic && same < (s->second_static ? 2u : 1u)) &&
	    !(type == kTCTypeEngineering && s->engineering)) {
		return SF_TC_FAIL(SF_TC_TYPE);
	}
	if (s->count >= SF_TC_MAX_MODULES) {
		return SF_TC_FAIL(SF_TC_CAPACITY);
	}
	if (size < SF_TC_HEADER_SIZE) {
		return SF_TC_FAIL(SF_TC_FORMAT);
	}

	/* Copy first and use only the copy. XNU passes the rest of the segment as
	 * size, so bytes after the module may belong to the next one. */
	struct sf_tc_module *m = &s->modules[s->count];
	enum sf_tc_reason reason = SF_TC_FORMAT;
	__builtin_memcpy(m->bytes, (const void *)addr, SF_TC_HEADER_SIZE);
	const uint32_t n = sf_tc_le32(m->bytes + 20);
	if (sf_tc_le32(m->bytes) != 1 || !n || n > SF_TC_MAX_ENTRIES ||
	    n * SF_TC_ENTRY_SIZE > size - SF_TC_HEADER_SIZE) {
		goto fail;
	}
	__builtin_memcpy(m->bytes + SF_TC_HEADER_SIZE,
	    (const uint8_t *)addr + SF_TC_HEADER_SIZE, n * SF_TC_ENTRY_SIZE);
	m->entries = n;
	m->size = SF_TC_HEADER_SIZE + n * SF_TC_ENTRY_SIZE;
	m->type = type;
	if (!sf_tc_well_formed(m)) {
		goto fail;
	}
	reason = sf_tc_authenticate(m);
	if (reason != SF_TC_OK) {
		goto fail;
	}
	for (uint32_t i = 0; i < s->count; i++) {
		if (!__builtin_memcmp(s->modules[i].bytes + 4, m->bytes + 4, kUUIDSize)) {
			reason = SF_TC_DUPLICATE;
			goto fail;
		}
	}
	m->owner = tc;
	tc->tc_data = m->bytes;
	tc->tc_length = m->size;
	s->count++;     /* publishes the module */
	return SF_TC_SUCCESS;

fail:
	__builtin_memset(m, 0, sizeof *m);
	return sf_tc_result(reason == SF_TC_DUPLICATE ? kTCReturnDuplicate :
	    kTCReturnError, reason);
}

TCReturn_t
sf_tc_query(const TrustCacheRuntime_t *rt, TCQueryType_t query,
    const uint8_t cdhash[kTCEntryHashSize], TrustCacheQueryToken_t *token)
{
	if (token) {
		*token = (TrustCacheQueryToken_t){ 0 };
	}
	if (!sf_tc_runtime_ok(rt)) {
		return SF_TC_FAIL(SF_TC_RUNTIME);
	}
	if (!cdhash || query >= kTCQueryTypeTotal) {
		return SF_TC_FAIL(SF_TC_ARGUMENT);
	}
	for (uint32_t i = 0; i < sf_tc_state.count; i++) {
		const struct sf_tc_module *m = &sf_tc_state.modules[i];
		/* Engineering entries are visible only to kTCQueryTypeAll. Nothing
		 * loadable exists, so a loadable query always misses. */
		if (query != kTCQueryTypeAll &&
		    !(query == kTCQueryTypeStatic && m->type == kTCTypeStatic)) {
			continue;
		}
		uint32_t lo = 0, hi = m->entries;
		while (lo < hi) {
			const uint32_t mid = lo + (hi - lo) / 2;
			const uint8_t *e = m->bytes + SF_TC_HEADER_SIZE + mid * SF_TC_ENTRY_SIZE;
			const int order = __builtin_memcmp(cdhash, e, kTCEntryHashSize);
			if (!order) {
				/* XNU passes no token when it only wants membership. */
				if (token) {
					token->trustCache = m->owner;
					token->trustCacheEntry = e;
				}
				return SF_TC_SUCCESS;
			}
			if (order < 0) {
				hi = mid;
			} else {
				lo = mid + 1;
			}
		}
	}
	return sf_tc_result(kTCReturnNotFound, SF_TC_ABSENT);
}

TCReturn_t
sf_tc_check_uuid(const TrustCacheRuntime_t *rt, const uint8_t uuid[kUUIDSize],
    const TrustCache_t **found)
{
	if (found) {
		*found = NULL;
	}
	if (!sf_tc_runtime_ok(rt)) {
		return SF_TC_FAIL(SF_TC_RUNTIME);
	}
	if (!uuid) {
		return SF_TC_FAIL(SF_TC_ARGUMENT);
	}
	for (uint32_t i = 0; i < sf_tc_state.count; i++) {
		if (!__builtin_memcmp(sf_tc_state.modules[i].bytes + 4, uuid, kUUIDSize)) {
			if (found) {
				*found = sf_tc_state.modules[i].owner;
			}
			return SF_TC_SUCCESS;
		}
	}
	return sf_tc_result(kTCReturnNotFound, SF_TC_ABSENT);
}

/* Lookup by address. An unknown pointer is compared but never dereferenced. */
static const struct sf_tc_module *
sf_tc_module_for(const TrustCache_t *tc)
{
	for (uint32_t i = 0; tc && i < sf_tc_state.count; i++) {
		if (sf_tc_state.modules[i].owner == tc) {
			return &sf_tc_state.modules[i];
		}
	}
	return NULL;
}

static const uint8_t *
sf_tc_token_entry(const TrustCacheQueryToken_t *token, const struct sf_tc_module **module)
{
	const struct sf_tc_module *m = token ? sf_tc_module_for(token->trustCache) : NULL;
	if (!m) {
		return NULL;
	}
	const uintptr_t first = (uintptr_t)(m->bytes + SF_TC_HEADER_SIZE);
	const uintptr_t entry = (uintptr_t)token->trustCacheEntry;
	if (entry < first || entry - first >= m->entries * SF_TC_ENTRY_SIZE ||
	    (entry - first) % SF_TC_ENTRY_SIZE) {
		return NULL;
	}
	*module = m;
	return m->bytes + SF_TC_HEADER_SIZE + (entry - first);
}

/* The public header names only kTCCapabilityNone. Report that for a loaded v1
 * module rather than inventing bits, which understates hash type and flags. */
TCReturn_t
sf_tc_get_capabilities(const TrustCache_t *tc, TCCapabilities_t *out)
{
	if (out) {
		*out = kTCCapabilityNone;
	}
	return out && sf_tc_module_for(tc) ? SF_TC_SUCCESS : SF_TC_FAIL(SF_TC_ARGUMENT);
}

#define SF_TC_TOKEN_GETTER(name, out_type, invalid, value)                    \
TCReturn_t                                                                    \
name(const TrustCacheQueryToken_t *token, out_type *out)                      \
{                                                                             \
	const struct sf_tc_module *m = NULL;                                  \
	const uint8_t *e = sf_tc_token_entry(token, &m);                      \
	if (out) {                                                            \
		*out = (invalid);                                             \
	}                                                                     \
	if (!out || !e) {                                                     \
		return SF_TC_FAIL(out ? SF_TC_TOKEN : SF_TC_ARGUMENT);        \
	}                                                                     \
	*out = (value);                                                       \
	return SF_TC_SUCCESS;                                                 \
}
SF_TC_TOKEN_GETTER(sf_tc_token_type, TCType_t, kTCTypeInvalid, m->type)
SF_TC_TOKEN_GETTER(sf_tc_token_hash_type, uint8_t, 0, e[20])
SF_TC_TOKEN_GETTER(sf_tc_token_flags, uint64_t, 0, e[21])
SF_TC_TOKEN_GETTER(sf_tc_token_capabilities, TCCapabilities_t, kTCCapabilityNone, kTCCapabilityNone)

/* Never follow the caller's tc_data or trust its length. A segment can hold
 * several modules and the pin authenticates only the parsed module span. */
TCReturn_t
sf_tc_get_module(const TrustCache_t *tc, const uint8_t **data, size_t *size)
{
	const struct sf_tc_module *m = sf_tc_module_for(tc);
	if (data) {
		*data = NULL;
	}
	if (size) {
		*size = 0;
	}
	if (!m || !data || !size) {
		return SF_TC_FAIL(SF_TC_ARGUMENT);
	}
	*data = m->bytes;
	*size = m->size;
	return SF_TC_SUCCESS;
}

static TCReturn_t
sf_tc_copy_uuid(const struct sf_tc_module *m, uint8_t out[kUUIDSize], enum sf_tc_reason invalid)
{
	if (!out) {
		return SF_TC_FAIL(SF_TC_ARGUMENT);
	}
	if (!m) {
		__builtin_memset(out, 0, kUUIDSize);
		return SF_TC_FAIL(invalid);
	}
	__builtin_memcpy(out, m->bytes + 4, kUUIDSize);
	return SF_TC_SUCCESS;
}

TCReturn_t
sf_tc_get_uuid(const TrustCache_t *tc, uint8_t out[kUUIDSize])
{
	return sf_tc_copy_uuid(sf_tc_module_for(tc), out, SF_TC_ARGUMENT);
}

TCReturn_t
sf_tc_token_uuid(const TrustCacheQueryToken_t *token, uint8_t out[kUUIDSize])
{
	const struct sf_tc_module *m = NULL;
	(void)sf_tc_token_entry(token, &m);
	return sf_tc_copy_uuid(m, out, SF_TC_TOKEN);
}
