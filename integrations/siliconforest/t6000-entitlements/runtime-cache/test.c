// SPDX-License-Identifier: MIT
// Host-only. Pins here are test data and never enter XNU. OpenSSL supplies SHA-256.
#undef NDEBUG
#include <assert.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <openssl/sha.h>

#define SECURITY_READ_ONLY_LATE(t) t
static bool writable = true, have_sha = true;
static bool sf_tc_writable(void) { return writable; }
static bool sf_tc_sha256(const uint8_t *p, size_t n, uint8_t out[32])
{
	return have_sha && SHA256(p, n, out);
}
#include "cache.inc"

static struct sf_module_pin pins[SF_TC_MAX_MODULES + 1];
static struct sf_module_pins list = { pins, 0 };
static bool have_pins = true;
const struct sf_module_pins *sf_trusted_module_pins(void) { return have_pins ? &list : NULL; }

static TrustCacheRuntime_t rt;
static TrustCacheMutableRuntime_t mut;

static void reset(bool second, bool engineering)
{
	memset(&sf_tc_state, 0, sizeof sf_tc_state);
	memset(&rt, 0, sizeof rt);
	memset(&mut, 0, sizeof mut);
	list = (struct sf_module_pins){ pins, 0 };
	writable = have_sha = have_pins = true;
	assert(sf_trust_cache_runtime_init(&rt, &mut, second, engineering));
}

/* Exact-size heap copy, so ASan catches any read past the supplied length. */
static TCReturn_t load(TCType_t type, TrustCache_t *tc, const uint8_t *p, size_t n)
{
	uint8_t *copy = malloc(n ? n : 1);
	memcpy(copy, p, n);
	TCReturn_t r = sf_tc_load_module(&rt, type, tc, (uintptr_t)copy, n);
	memset(copy, 0xa5, n);      /* the source must not matter after the call */
	free(copy);
	return r;
}

static void pin(TCType_t type, const uint8_t *p, size_t n)
{
	struct sf_module_pin *q = &pins[list.count++];
	q->type = type;
	q->size = (uint32_t)n;
	SHA256(p, n, q->sha256);
}

static size_t module(uint8_t *out, uint8_t id, uint32_t n)
{
	memset(out, 0, 24 + n * 22);
	out[0] = 1;
	memset(out + 4, id, 16);
	out[20] = (uint8_t)n;
	out[21] = (uint8_t)(n >> 8);
	for (uint32_t i = 0; i < n; i++) {
		uint8_t *e = out + 24 + i * 22;
		e[0] = id;
		e[1] = (uint8_t)(i >> 8);
		e[2] = (uint8_t)i;
		e[20] = 2;
	}
	return 24 + n * 22;
}

static void check(TCReturn_t r, int error, int reason)
{
	if (r.error != error || r.uniqueError != (uint32_t)reason || r.component != SF_TC_COMPONENT) {
		fprintf(stderr, "got %u/%u, want %d/%d\n", r.error, r.uniqueError, error, reason);
		abort();
	}
}
#define OK(r) check((r), kTCReturnSuccess, SF_TC_OK)
#define BAD(r, why) check((r), kTCReturnError, (why))
#define MISS(r) check((r), kTCReturnNotFound, SF_TC_ABSENT)

static uint8_t a[SF_TC_MODULE_MAX + 22], b[SF_TC_MODULE_MAX + 22];

/* Even a correctly pinned module must fail for this reason, and leave no trace. */
static void refused(const uint8_t *p, size_t n, enum sf_tc_reason why)
{
	static const struct sf_tc_module zero;
	TrustCache_t tc = { 0 };
	reset(false, true);
	pin(kTCTypeStatic, p, n);
	BAD(load(kTCTypeStatic, &tc, p, n), why);
	assert(!sf_tc_state.count && !tc.tc_data && !tc.tc_length);
	assert(!memcmp(&sf_tc_state.modules[0], &zero, sizeof zero));
	MISS(sf_tc_query(&rt, kTCQueryTypeAll, p + 24, NULL));
}

static void formats(void)
{
	size_t n = module(a, 7, 3);
	for (size_t i = 0; i < n; i++) refused(a, i, SF_TC_FORMAT);
#define EDIT(at, value) do { module(a, 7, 3); a[at] = (value); refused(a, n, SF_TC_FORMAT); } while (0)
	EDIT(0, 0); EDIT(0, 2); EDIT(3, 1);         /* version */
	EDIT(20, 0); EDIT(20, 4); EDIT(23, 0x80);   /* entry count */
	EDIT(24 + 20, 0); EDIT(24 + 20, 1); EDIT(24 + 44 + 20, 3);
	EDIT(24 + 21, 1); EDIT(24 + 44 + 21, 0x80);
	EDIT(24 + 2, 1); EDIT(24 + 2, 9);           /* duplicate, unordered */
	module(a, 7, 3); memset(a + 4, 0, 16); refused(a, n, SF_TC_FORMAT);
	n = module(a, 7, SF_TC_MAX_ENTRIES + 1); refused(a, n, SF_TC_FORMAT);
	module(a, 7, 3); memset(a + 20, 0xff, 4); refused(a, sizeof a, SF_TC_FORMAT);
}

static void authentication(void)
{
	TrustCache_t tc = { 0 };
	size_t n = module(a, 7, 2);
	reset(true, true);
	BAD(load(kTCTypeStatic, &tc, a, n), SF_TC_UNPINNED);        /* empty list */
	pin(kTCTypeEngineering, a, n);
	BAD(load(kTCTypeStatic, &tc, a, n), SF_TC_UNPINNED);        /* pin for other type */
	pins[0].type = kTCTypeStatic;
	have_pins = false;
	BAD(load(kTCTypeStatic, &tc, a, n), SF_TC_UNPINNED);
	have_pins = true;
	list.pins = NULL;
	BAD(load(kTCTypeStatic, &tc, a, n), SF_TC_UNPINNED);
	list.pins = pins;
	list.count = SF_TC_MAX_MODULES + 1;
	BAD(load(kTCTypeStatic, &tc, a, n), SF_TC_UNPINNED);
	list.count = 1;
	have_sha = false;
	BAD(load(kTCTypeStatic, &tc, a, n), SF_TC_DIGEST);
	have_sha = true;
	pins[0].size++;
	BAD(load(kTCTypeStatic, &tc, a, n), SF_TC_UNPINNED);
	pins[0].size--;
	for (int i = 0; i < 32; i++) {
		pins[0].sha256[i] ^= 1;
		BAD(load(kTCTypeStatic, &tc, a, n), SF_TC_UNPINNED);
		pins[0].sha256[i] ^= 1;
	}
	for (size_t i = 0; i < n * 8; i++) {                        /* every bit flip */
		a[i / 8] ^= (uint8_t)(1 << i % 8);
		assert(load(kTCTypeStatic, &tc, a, n).error == kTCReturnError);
		a[i / 8] ^= (uint8_t)(1 << i % 8);
	}
	assert(!sf_tc_state.count && !tc.tc_data);
	OK(load(kTCTypeStatic, &tc, a, n));
}

static void lifecycle(void)
{
	TrustCache_t t[6] = { { 0 } };
	TrustCacheRuntime_t other = { 0 };
	TrustCacheMutableRuntime_t other_mut = { 0 };
	size_t n = module(a, 7, 2), k = module(b, 8, SF_TC_MAX_ENTRIES);
	memset(&sf_tc_state, 0, sizeof sf_tc_state);
	memset(&rt, 0, sizeof rt);
	BAD(load(kTCTypeStatic, t, a, n), SF_TC_RUNTIME);
	BAD(sf_tc_query(&rt, kTCQueryTypeAll, a + 24, NULL), SF_TC_RUNTIME);
	BAD(sf_tc_check_uuid(&rt, a + 4, NULL), SF_TC_RUNTIME);
	assert(!sf_trust_cache_runtime_init(NULL, &other_mut, true, true));
	assert(!sf_trust_cache_runtime_init(&other, NULL, true, true));
	writable = false;
	assert(!sf_trust_cache_runtime_init(&other, &other_mut, true, true));
	reset(false, false);
	assert(!sf_trust_cache_runtime_init(&other, &other_mut, true, true));
	BAD(sf_tc_query(&other, kTCQueryTypeAll, a + 24, NULL), SF_TC_RUNTIME);
	BAD(sf_tc_query(NULL, kTCQueryTypeAll, a + 24, NULL), SF_TC_RUNTIME);

	pin(kTCTypeStatic, a, n);
	pin(kTCTypeStatic, b, k);
	pin(kTCTypeEngineering, b, k);
	BAD(load(kTCTypeStatic, NULL, a, n), SF_TC_ARGUMENT);
	BAD(sf_tc_load_module(&rt, kTCTypeStatic, t, 0, n), SF_TC_ARGUMENT);
	BAD(sf_tc_load_module(&rt, kTCTypeStatic, t, UINTPTR_MAX - 8, n), SF_TC_ARGUMENT);
	BAD(load(kTCTypeEngineering, t, b, k), SF_TC_TYPE);         /* not allowed */
	for (TCType_t type = 0; type <= kTCTypeTotal; type++)
		if (type != kTCTypeStatic) BAD(load(type, t, a, n), SF_TC_TYPE);
	OK(load(kTCTypeStatic, t, a, n));
	BAD(load(kTCTypeStatic, t, b, k), SF_TC_ARGUMENT);          /* object reuse */
	t[0].tc_data = NULL; t[0].tc_length = 0;
	BAD(load(kTCTypeStatic, t, b, k), SF_TC_ARGUMENT);          /* even if cleared */
	BAD(load(kTCTypeStatic, t + 1, b, k), SF_TC_TYPE);          /* one static slot */
	writable = false;
	BAD(load(kTCTypeStatic, t + 1, b, k), SF_TC_SEALED);
	OK(sf_tc_query(&rt, kTCQueryTypeStatic, a + 24, NULL));     /* queries go on */

	reset(true, true);
	memset(t, 0, sizeof t);
	pin(kTCTypeStatic, a, n);
	pin(kTCTypeEngineering, a, n);
	OK(load(kTCTypeStatic, t, a, n));
	check(load(kTCTypeEngineering, t + 1, a, n), kTCReturnDuplicate, SF_TC_DUPLICATE);
	assert(!t[1].tc_data && sf_tc_state.count == 1);
	for (int i = 1; i < SF_TC_MAX_MODULES; i++) {
		k = module(b, (uint8_t)(20 + i), 1);
		list.count = 0;
		pin(i == 1 ? kTCTypeStatic : kTCTypeEngineering, b, k);
		OK(load(pins[0].type, t + i, b, k));
	}
	k = module(b, 99, 1);
	list.count = 0;
	pin(kTCTypeEngineering, b, k);
	BAD(load(kTCTypeEngineering, t + 4, b, k), SF_TC_CAPACITY);
}

static void metadata(void)
{
	TrustCache_t st = { 0 }, en = { 0 };
	TrustCacheQueryToken_t q;
	const TrustCache_t *owner;
	uint8_t uuid[kUUIDSize];
	const uint8_t zero[kUUIDSize] = { 0 };
	size_t n = module(a, 7, SF_TC_MAX_ENTRIES), k = module(b, 9, 3);
	reset(false, true);
	pin(kTCTypeStatic, a, n);
	pin(kTCTypeEngineering, b, k);
	OK(load(kTCTypeStatic, &st, a, n + 1));
	OK(load(kTCTypeEngineering, &en, b, k));
	writable = false;
	/* The original allocation was freed by load(). Only the authenticated
	 * private copy is authoritative, even if a handle points elsewhere. */
	TrustCache_t clone = st;
	st.tc_data = b;
	st.tc_length = SIZE_MAX;
	const uint8_t *view = a;
	size_t size = 99;
	BAD(sf_tc_get_module(&clone, &view, &size), SF_TC_ARGUMENT);
	assert(!view && !size);
	view = b;
	BAD(sf_tc_get_module(&st, &view, NULL), SF_TC_ARGUMENT);
	assert(!view);
	size = 99;
	BAD(sf_tc_get_module(&st, NULL, &size), SF_TC_ARGUMENT);
	assert(!size);
	BAD(sf_tc_get_module(NULL, &view, &size), SF_TC_ARGUMENT);
	BAD(sf_tc_get_module((const TrustCache_t *)1, &view, &size), SF_TC_ARGUMENT);
	OK(sf_tc_get_module(&st, &view, &size));
	assert(view == clone.tc_data && size == n && !memcmp(view, a, n));
	OK(sf_tc_get_module(&en, &view, &size));
	assert(view == en.tc_data && size == k && !memcmp(view, b, k));
	OK(sf_tc_get_uuid(&st, uuid));
	assert(!memcmp(uuid, a + 4, sizeof uuid));
	BAD(sf_tc_get_uuid(&clone, uuid), SF_TC_ARGUMENT);
	assert(!memcmp(uuid, zero, sizeof uuid));
	BAD(sf_tc_get_uuid(NULL, uuid), SF_TC_ARGUMENT);
	BAD(sf_tc_get_uuid(&st, NULL), SF_TC_ARGUMENT);
	for (uint32_t i = 0; i < SF_TC_MAX_ENTRIES; i++) {
		OK(sf_tc_query(&rt, kTCQueryTypeStatic, a + 24 + 22 * i, &q));
		OK(sf_tc_token_uuid(&q, uuid));
		assert(!memcmp(uuid, a + 4, sizeof uuid));
	}
	OK(sf_tc_query(&rt, kTCQueryTypeAll, b + 24, &q));
	OK(sf_tc_token_uuid(&q, uuid));
	assert(!memcmp(uuid, b + 4, sizeof uuid));
	OK(sf_tc_check_uuid(&rt, uuid, &owner));
	assert(owner == q.trustCache);
	TCCapabilities_t caps = 77;
	OK(sf_tc_token_capabilities(&q, &caps));
	assert(caps == kTCCapabilityNone);
	BAD(sf_tc_token_capabilities(&q, NULL), SF_TC_ARGUMENT);
	BAD(sf_tc_token_uuid(&q, NULL), SF_TC_ARGUMENT);
	BAD(sf_tc_token_uuid(NULL, uuid), SF_TC_TOKEN);
	BAD(sf_tc_token_capabilities(NULL, &caps), SF_TC_TOKEN);
}

static void queries(void)
{
	TrustCache_t st = { 0 }, en = { 0 };
	const TrustCache_t *found;
	TrustCacheQueryToken_t q;
	TCType_t type;
	TCCapabilities_t caps = 99;
	uint64_t flags;
	uint8_t hash, key[20];
	size_t n = module(a, 7, SF_TC_MAX_ENTRIES), k = module(b, 9, 3);
	reset(false, true);
	pin(kTCTypeStatic, a, n);
	pin(kTCTypeEngineering, b, k);
	a[n] = 0x5a;
	OK(load(kTCTypeStatic, &st, a, n + 1));     /* segment tail is not module data */
	OK(load(kTCTypeEngineering, &en, b, k));
	assert(st.tc_length == n && !memcmp(st.tc_data, a, n));
	for (uint32_t i = 0; i < SF_TC_MAX_ENTRIES; i++) {
		memcpy(key, a + 24 + i * 22, 20);
		OK(sf_tc_query(&rt, kTCQueryTypeStatic, key, &q));
		assert(q.trustCache == &st && !memcmp(q.trustCacheEntry, key, 20));
		MISS(sf_tc_query(&rt, kTCQueryTypeLoadable, key, NULL));
		key[19] ^= 1;
		MISS(sf_tc_query(&rt, kTCQueryTypeAll, key, &q));
		assert(!q.trustCache && !q.trustCacheEntry);
	}
	memset(key, 0, 20); MISS(sf_tc_query(&rt, kTCQueryTypeAll, key, NULL));
	memset(key, 255, 20); MISS(sf_tc_query(&rt, kTCQueryTypeAll, key, NULL));
	BAD(sf_tc_query(&rt, kTCQueryTypeTotal, key, &q), SF_TC_ARGUMENT);
	BAD(sf_tc_query(&rt, kTCQueryTypeAll, NULL, &q), SF_TC_ARGUMENT);
	MISS(sf_tc_query(&rt, kTCQueryTypeStatic, b + 24, &q));     /* engineering */
	OK(sf_tc_query(&rt, kTCQueryTypeAll, b + 24, &q));
	OK(sf_tc_token_type(&q, &type));
	OK(sf_tc_token_flags(&q, &flags));
	OK(sf_tc_token_hash_type(&q, &hash));
	assert(type == kTCTypeEngineering && flags == 0 && hash == 2);

	TrustCacheQueryToken_t forged[] = {
		{ 0 }, { &en, NULL }, { NULL, q.trustCacheEntry },
		{ (const TrustCache_t *)1, q.trustCacheEntry }, { &st, q.trustCacheEntry },
		{ &en, (const uint8_t *)q.trustCacheEntry + 1 },
		{ &en, (const uint8_t *)q.trustCacheEntry + 3 * 22 },
		{ &en, (const uint8_t *)q.trustCacheEntry - 22 },
	};
	for (size_t i = 0; i < sizeof forged / sizeof *forged; i++) {
		type = 77; flags = 77; hash = 77;
		uint8_t uuid[kUUIDSize], zero[kUUIDSize] = { 0 };
		memset(uuid, 77, sizeof uuid);
		caps = 77;
		BAD(sf_tc_token_uuid(&forged[i], uuid), SF_TC_TOKEN);
		BAD(sf_tc_token_capabilities(&forged[i], &caps), SF_TC_TOKEN);
		assert(!memcmp(uuid, zero, sizeof uuid) && caps == kTCCapabilityNone);
		BAD(sf_tc_token_type(&forged[i], &type), SF_TC_TOKEN);
		BAD(sf_tc_token_flags(&forged[i], &flags), SF_TC_TOKEN);
		BAD(sf_tc_token_hash_type(&forged[i], &hash), SF_TC_TOKEN);
		assert(type == kTCTypeInvalid && !flags && !hash);
	}
	BAD(sf_tc_token_type(NULL, &type), SF_TC_TOKEN);
	BAD(sf_tc_token_type(&q, NULL), SF_TC_ARGUMENT);

	OK(sf_tc_check_uuid(&rt, b + 4, NULL));
	OK(sf_tc_check_uuid(&rt, b + 4, &found));
	assert(found == &en);
	MISS(sf_tc_check_uuid(&rt, key, &found));
	assert(!found);
	BAD(sf_tc_check_uuid(&rt, NULL, &found), SF_TC_ARGUMENT);
	OK(sf_tc_get_capabilities(&st, &caps));
	assert(caps == kTCCapabilityNone);
	TrustCache_t unknown = { 0 };
	BAD(sf_tc_get_capabilities(&unknown, &caps), SF_TC_ARGUMENT);
	BAD(sf_tc_get_capabilities(NULL, &caps), SF_TC_ARGUMENT);
	BAD(sf_tc_get_capabilities(&st, NULL), SF_TC_ARGUMENT);
}

/* stdin: one module. Arguments: its expected SHA-256, then CDHashes to find. */
static void fixture(int argc, char **argv)
{
	TrustCache_t tc = { 0 };
	size_t n = fread(a, 1, sizeof a, stdin);
	reset(false, false);
	pins[0] = (struct sf_module_pin){ .type = kTCTypeStatic, .size = (uint32_t)n };
	list.count = 1;
	for (int i = 0; i < 32; i++) assert(sscanf(argv[1] + i * 2, "%2hhx", &pins[0].sha256[i]) == 1);
	OK(load(kTCTypeStatic, &tc, a, n));
	for (int j = 2; j < argc; j++) {
		uint8_t key[20];
		for (int i = 0; i < 20; i++) assert(sscanf(argv[j] + i * 2, "%2hhx", &key[i]) == 1);
		OK(sf_tc_query(&rt, kTCQueryTypeStatic, key, NULL));
		key[0] ^= 1;
		MISS(sf_tc_query(&rt, kTCQueryTypeAll, key, NULL));
	}
}

int main(int argc, char **argv)
{
	if (argc > 1) {
		fixture(argc, argv);
	} else {
		formats();
		authentication();
		lifecycle();
		queries();
		metadata();
	}
	puts("PASS");
}
