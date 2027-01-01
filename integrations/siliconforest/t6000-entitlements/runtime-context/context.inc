// SPDX-License-Identifier: MIT
#include "context.h"
#include "claims.h"

_Static_assert(__builtin_types_compatible_p(__typeof__(&sf_adjust_no_claims),
    OSEntitlements_adjustContext), "AMFI callback ABI mismatch");

#include "policy.h"

kern_return_t
sf_adjust_no_claims(void *object, struct cs_blob *blob, const CEContext_t *monitor)
{
#if !CONFIG_MACF
    (void)object;
    (void)blob;
    (void)monitor;
    return KERN_FAILURE;
#else
    if (object || monitor || !blob || !blob->csb_vnode || !blob->csb_hashtype ||
        blob->csb_entitlements || blob->csb_entitlements_blob ||
        blob->csb_der_entitlements_blob || blob->csb_platform_binary ||
        blob->csb_platform_path || blob->csb_teamid || blob->csb_base_offset ||
        blob->csb_start_offset || blob->csb_reconstituted ||
        blob->csb_hash_firstlevel_pageshift || blob->csb_hash_pageshift != 12 ||
        blob->csb_flags != (CS_VALID | CS_ADHOC | CS_LINKER_SIGNED)) {
        return KERN_FAILURE;
    }
    const uint8_t *base = blob->csb_mem_kaddr;
    const CS_CodeDirectory *cd = blob->csb_cd;
    if (!base || !cd || blob->csb_mem_size < 20 + 88 ||
        (const uint8_t *)cd != base + 20 ||
        ntohl(cd->flags) != (CS_ADHOC | CS_LINKER_SIGNED) ||
        cd->hashType != CS_HASHTYPE_SHA256 || cd->platform != 0 ||
        sf_inspect_claims(base, blob->csb_mem_size, ntohl(cd->codeLimit)) != SF_CLAIMS_ABSENT) {
        return KERN_FAILURE;
    }
    if (!sf_context_identity_verified(blob)) {
        return KERN_FAILURE;
    }
    /* No claims to adjust. No OSEntitlements object is created or changed. */
    return KERN_SUCCESS;
#endif
}
