// SPDX-License-Identifier: MIT
// Host-only. Loads modules named on the command line through the real runtime and
// the generated pins. Arguments: type, file, expected reason, repeated.
#undef NDEBUG
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <openssl/sha.h>

#define SECURITY_READ_ONLY_LATE(t) t
static bool sf_tc_writable(void) { return true; }
static bool sf_tc_sha256(const uint8_t *p, size_t n, uint8_t out[32])
{
	return SHA256(p, n, out) != NULL;
}
#include "cache.inc"
#include "module_pins.inc"
#ifdef ALLOW_TEST_LINK
const char sf_test_module_pins_must_not_link;
#endif

int main(int argc, char **argv)
{
	static TrustCacheRuntime_t rt;
	static TrustCacheMutableRuntime_t mut;
	static TrustCache_t caches[SF_TC_MAX_MODULES * 2];
	assert((argc - 1) % 3 == 0 && argc - 1 <= 3 * SF_TC_MAX_MODULES * 2);
	assert(sf_trust_cache_runtime_init(&rt, &mut, true, true));
	for (int i = 1; i < argc; i += 3) {
		uint8_t buf[SF_TC_MODULE_MAX];
		FILE *f = fopen(argv[i + 1], "rb");
		assert(f);
		size_t n = fread(buf, 1, sizeof buf, f);
		fclose(f);
		TCReturn_t r = sf_tc_load_module(&rt, (TCType_t)atoi(argv[i]), &caches[i / 3],
		    (uintptr_t)buf, n);
		if (r.uniqueError != (uint32_t)atoi(argv[i + 2])) {
			fprintf(stderr, "%s: reason %u\n", argv[i + 1], r.uniqueError);
			return 1;
		}
		TCReturn_t q = sf_tc_query(&rt, kTCQueryTypeAll, buf + SF_TC_HEADER_SIZE, NULL);
		assert((q.error == kTCReturnSuccess) == (r.uniqueError == SF_TC_OK));
	}
	puts("PASS");
	return 0;
}
