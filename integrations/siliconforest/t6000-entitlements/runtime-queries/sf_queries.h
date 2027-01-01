// SPDX-License-Identifier: MIT
#pragma once
#include <libkern/amfi/amfi.h>

/* Entitlement operations for processes running an image admitted by
 * sf_adjust_no_claims. Such an image has no entitlements and no OSEntitlements
 * object, so none of these can return KERN_SUCCESS:
 *   KERN_NOT_FOUND         the process runs an admitted image, which has no claims
 *   KERN_DENIED            that could not be established
 *   KERN_INVALID_ARGUMENT  missing argument
 * They take the text vnode's lock, as csproc_get_blob does. */
kern_return_t sf_query_entitlement_boolean(const proc_t, const char *name);
kern_return_t sf_query_entitlement_string(const proc_t, const char *name, const char *value);
kern_return_t sf_copy_entitlement(const proc_t, const char *name, void **object);

/* XNU calls these only with a non-NULL object, and we never issue one.
 * The readers panic on an object: their only other answer, "nothing", is
 * reported to user space as success. Invalidation must tolerate an object,
 * since cs_blob_cleanup passes one when sf_adjust_no_claims refuses it. */
void sf_entitlements_invalidate(void *object);
void *sf_entitlements_as_dictionary(void *object);
bool sf_entitlements_get_transmuted(void *object, const CS_GenericBlob **);
bool sf_entitlements_get_xml(void *object, CS_GenericBlob **);
