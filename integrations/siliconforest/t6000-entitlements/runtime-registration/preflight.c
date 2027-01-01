// SPDX-License-Identifier: MIT
// Diagnostic only, for the pinned T6000 DEVELOPMENT headers.
#include <libkern/libkern.h>
#include <libkern/amfi/amfi.h>

_Static_assert(OSENTITLEMENTS_INTERFACE_VERSION == 2, "audit OSEntitlements ABI");
_Static_assert(TRUST_CACHE_INTERFACE_VERSION == 4, "audit TrustCache ABI");

const char *sf_registration_blocker(const amfi_t *, const CEKernelAPI_t *);

const char *
sf_registration_blocker(const amfi_t *candidate, const CEKernelAPI_t *ce)
{
	if (amfi || libCoreEntitlements) {
		return "registration already started";
	}
	if (!candidate || !ce) {
		return "missing AMFI or CoreEntitlements V2";
	}
	if (candidate->OSEntitlements.version != OSENTITLEMENTS_INTERFACE_VERSION ||
	    candidate->TrustCache.version != TRUST_CACHE_INTERFACE_VERSION) {
		return "unsupported interface version";
	}
// Require the modern context operation instead of entering the legacy fallback.
#define NEED(field) if (!candidate->field) { return "missing " #field; }
	NEED(OSEntitlements.adjustContext)
	NEED(OSEntitlements_invalidate)
	NEED(OSEntitlements_asdict)
	NEED(OSEntitlements_get_transmuted)
	NEED(OSEntitlements_get_xml)
	NEED(OSEntitlements.queryEntitlementBooleanWithProc)
	NEED(OSEntitlements.queryEntitlementStringWithProc)
	NEED(OSEntitlements.copyEntitlementAsOSObjectWithProc)
	NEED(TrustCache.loadModule)
	NEED(TrustCache.load)
	NEED(TrustCache.query)
	NEED(TrustCache.checkRuntimeForUUID)
	NEED(TrustCache.getCapabilities)
	NEED(TrustCache.queryGetTCType)
	NEED(TrustCache.queryGetFlags)
	NEED(TrustCache.queryGetHashType)
#undef NEED
	// The pinned CE V2 handle is opaque and TrustCache has no real runtime.
	// Do not infer readiness from a collection of non-null pointers.
	return "unverified CE V2 and placeholder TrustCache runtime";
}
