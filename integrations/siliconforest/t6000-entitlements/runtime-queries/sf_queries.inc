// SPDX-License-Identifier: MIT
// Included in XNU bsd/kern/ubc_subr.c after sf_snapshot.inc, which supplies
// sf_enforcing, sf_vnode_frozen and the pins. The host test compiles this too.
#include "sf_queries.h"
#include "context.h"
#include "claims.h"

#define SF_SAME_TYPE(f, t) _Static_assert( \
    __builtin_types_compatible_p(__typeof__(&f), t), #f " ABI mismatch")
SF_SAME_TYPE(sf_query_entitlement_boolean, OSEntitlements_queryEntitlementBooleanWithProc);
SF_SAME_TYPE(sf_query_entitlement_string, OSEntitlements_queryEntitlementStringWithProc);
SF_SAME_TYPE(sf_copy_entitlement, OSEntitlements_copyEntitlementAsOSObjectWithProc);
SF_SAME_TYPE(sf_entitlements_invalidate, amfi_OSEntitlements_invalidate);
SF_SAME_TYPE(sf_entitlements_as_dictionary, amfi_OSEntitlements_asDict);
SF_SAME_TYPE(sf_entitlements_get_transmuted, amfi_OSEntitlements_get_transmuted_blob);
SF_SAME_TYPE(sf_entitlements_get_xml, amfi_OSEntitlements_get_xml_blob);
#undef SF_SAME_TYPE

VFS_SMR_DECLARE;
extern uint32_t nc_smr_enabled; // set at boot, as declared in vfs_syscalls.c

/* The process's text vnode with a hold, so that its memory stays valid if the
 * process execs or exits meanwhile. Without SMR no such hold can be taken. */
static struct vnode *
sf_text_vnode_hold(const proc_t p)
{
    if (!nc_smr_enabled) return NULL;
    vfs_smr_enter();
    struct vnode *vp = p->p_textvp;
    if (vp && !vnode_hold_smr(vp)) vp = NULL;
    vfs_smr_leave();
    return vp;
}

/* Admission compared the full directory digest with these same constant pins.
 * The cdhash in the read-only blob then identifies which one it was. */
static bool
sf_cdhash_pinned(const uint8_t *cdhash)
{
    if (!sf_snapshot_pins.digests || sf_snapshot_pins.count > 256) return false;
    for (size_t i = 0; i < sf_snapshot_pins.count; i++)
        if (!memcmp(cdhash, sf_snapshot_pins.digests[i], CS_CDHASH_LEN)) return true;
    return false;
}

/* vp is locked, which keeps its ubc_info and blobs alive: reclaim and
 * ubc_cs_free_and_vnode_unlock both detach them under this lock before freeing. */
static bool
sf_blob_still_admitted(struct vnode *vp)
{
    const struct cs_blob *b = ubc_get_cs_blobs(vp); // NULL without a ubc_info
    const struct ubc_info *uip = vp->v_ubcinfo;
    /* Invalidation: a write to the file sets UI_CSBLOBINVALID and clears
     * CS_VALID. A failed revalidation or a signature cache reset changes the
     * generation. The profile covers a whole file, so there is only one blob. */
    if (!b || b->csb_next || (uip->ui_flags & UI_CSBLOBINVALID) ||
        uip->cs_add_gen != cs_blob_generation_count)
        return false;
    if (b->csb_ro_addr != b || b->csb_vnode != vp ||
        b->csb_cpu_type != CPU_TYPE_ARM64 ||
        b->csb_flags != (CS_VALID | CS_ADHOC | CS_LINKER_SIGNED) ||
        b->csb_platform_binary || b->csb_platform_path || b->csb_teamid ||
        b->csb_entitlements || b->csb_entitlements_blob ||
        b->csb_der_entitlements_blob || b->csb_reconstituted ||
        b->csb_base_offset || b->csb_start_offset)
        return false;
    const uint8_t *sig = b->csb_mem_kaddr;
    return sig && b->csb_mem_size >= 20 + 88 &&
        (const uint8_t *)b->csb_cd == sig + 20 &&
        sf_cdhash_pinned(b->csb_cdhash) &&
        sf_inspect_claims(sig, b->csb_mem_size, sf_cd_word(sig + 20 + 32)) == SF_CLAIMS_ABSENT &&
        sf_vnode_frozen(vp, vnode_vid(vp));
}

static kern_return_t
sf_find_claim(const proc_t p)
{
    /* ubc_cs_blob_add attaches a blob only after the registered callback
     * accepts it. Only if that callback is ours does an attached blob show that
     * the snapshot was verified. Nothing registers it yet. */
    if (!amfi || amfi->OSEntitlements.adjustContext != sf_adjust_no_claims ||
        !sf_enforcing())
        return KERN_DENIED;
    const uint32_t signed_valid = CS_SIGNED | CS_VALID;
    struct vnode *vp = sf_text_vnode_hold(p);
    if (!vp) return KERN_DENIED;

    vnode_lock_spin(vp);
    // Last, check that this is still the image the process is running.
    bool absent = sf_blob_still_admitted(vp) && p->p_textoff == 0 &&
        (proc_getcsflags(p) & signed_valid) == signed_valid &&
        p->p_textvp == vp;
    vnode_unlock(vp);
    vnode_drop(vp);
    return absent ? KERN_NOT_FOUND : KERN_DENIED;
}

kern_return_t
sf_query_entitlement_boolean(const proc_t p, const char *name)
{
    return p && name ? sf_find_claim(p) : KERN_INVALID_ARGUMENT;
}

kern_return_t
sf_query_entitlement_string(const proc_t p, const char *name, const char *value)
{
    return p && name && value ? sf_find_claim(p) : KERN_INVALID_ARGUMENT;
}

kern_return_t
sf_copy_entitlement(const proc_t p, const char *name, void **object)
{
    if (!object) return KERN_INVALID_ARGUMENT;
    *object = NULL;
    return p && name ? sf_find_claim(p) : KERN_INVALID_ARGUMENT;
}

void
sf_entitlements_invalidate(void *object)
{
    /* Nothing is cached here. Queries read the blob and vnode state, which
     * csblob_invalidate_flags has changed before this call. An object can only
     * come from another policy, and a blob carrying one is never admitted. */
    if (object) printf("sf: invalidating an entitlements object that was never admitted\n");
}

static void
sf_no_object(const void *object, const char *what)
{
    if (object) panic("sf: %s of unknown entitlements object %p", what, object);
}

void *
sf_entitlements_as_dictionary(void *object)
{
    sf_no_object(object, "dictionary");
    return NULL;
}

bool
sf_entitlements_get_transmuted(void *object, const CS_GenericBlob **blob)
{
    if (blob) *blob = NULL;
    sf_no_object(object, "DER");
    return false;
}

bool
sf_entitlements_get_xml(void *object, CS_GenericBlob **blob)
{
    if (blob) *blob = NULL;
    sf_no_object(object, "XML");
    return false;
}
