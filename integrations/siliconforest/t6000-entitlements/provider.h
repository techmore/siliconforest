// SPDX-License-Identifier: MIT
#pragma once
#include <libkern/amfi/amfi.h>

/* Precondition only. Existing XNU signing and policy checks remain mandatory.
 * The opaque CEKernelAPI_t cannot be inspected through the public headers. */
static inline bool
sf_lab_entitlement_provider_present(void)
{
	if (amfi == NULL || libCoreEntitlements == NULL ||
	    amfi->OSEntitlements_invalidate == NULL) {
		return false;
	}
	if (amfi->OSEntitlements.adjustContext != NULL) {
		return true;
	}
#if CODE_SIGNING_MONITOR
	if (amfi->OSEntitlements.adjustContextWithMonitor == NULL) {
		return false;
	}
#endif
	return amfi->OSEntitlements.adjustContextWithoutMonitor != NULL;
}
