// SPDX-License-Identifier: MIT
// Included in XNU bsd/kern/ubc_subr.c after sf_policy.inc, which supplies
// sf_hash_directory. The same bytes are compiled by the host test.
#include "trust.h"
#include "match.h"
#include "sf_snapshot.h"
#include "sf_pins.h"

#define SF_SNAPSHOT_MAX_CODE (16U * 1024 * 1024)
#define SF_SNAPSHOT_PAGE 4096U

extern unsigned int mac_proc_enforce, mac_vnode_enforce;

static LCK_GRP_DECLARE(sf_receipt_grp, "sf-mac-receipt");
static LCK_MTX_DECLARE(sf_receipt_lock, &sf_receipt_grp);
static struct sf_mac_receipt *sf_receipts;

static uint32_t
sf_cd_word(const uint8_t *p)
{
    return ((uint32_t)p[0] << 24) | ((uint32_t)p[1] << 16) |
        ((uint32_t)p[2] << 8) | p[3];
}

static bool
sf_enforcing(void)
{
#if CONFIG_MACF
    /* Later page-ins are only held to the verified directory when code signing
     * is enforced for every process. Otherwise cs_invalid_page can allow them. */
    return mac_proc_enforce && mac_vnode_enforce &&
        cs_system_enforcement() && cs_process_global_enforcement();
#else
    return false;
#endif
}

static struct sf_mac_receipt *
sf_receipt_find(const struct cs_blob *b)
{
    struct sf_mac_receipt *r;
    lck_mtx_lock(&sf_receipt_lock);
    for (r = sf_receipts; r; r = r->next)
        if (r->thread == current_thread() && r->blob == b) break;
    lck_mtx_unlock(&sf_receipt_lock);
    return r; // on this thread's own stack, so it cannot go away under us
}

void
sf_mac_receipt_begin(struct sf_mac_receipt *r, struct vnode *vp,
    const struct cs_blob *b)
{
    *r = (struct sf_mac_receipt){
        .thread = current_thread(), .blob = b, .vnode = vp,
        .ro_blob = b->csb_ro_addr, .signature = b->csb_mem_kaddr,
        .directory = b->csb_cd, .signature_size = b->csb_mem_size,
        .vid = vnode_vid(vp), .state = SF_RECEIPT_OPEN,
    };
    lck_mtx_lock(&sf_receipt_lock);
    r->next = sf_receipts;
    sf_receipts = r;
    lck_mtx_unlock(&sf_receipt_lock);
}

static bool
sf_receipt_bound(const struct sf_mac_receipt *r, const struct cs_blob *b)
{
    return r->vnode == b->csb_vnode && r->vid == vnode_vid(b->csb_vnode) &&
        r->ro_blob == b->csb_ro_addr && r->signature == b->csb_mem_kaddr &&
        r->directory == b->csb_cd && r->signature_size == b->csb_mem_size;
}

void
sf_mac_receipt_complete(struct sf_mac_receipt *r, int mac_error,
    unsigned int cs_flags, unsigned int signer_type)
{
    const struct cs_blob *b = r->blob;
    /* A zero MAC result is not enough: with no policy registered, or with MAC
     * disabled, it is zero too. EVALUATED shows that our veto really ran. */
    if (r->state == SF_RECEIPT_EVALUATED && !mac_error && sf_enforcing() &&
        sf_receipt_bound(r, b) && cs_flags == b->csb_flags &&
        signer_type == b->csb_signer_type)
        r->state = SF_RECEIPT_COMPLETE;
    else
        r->state = SF_RECEIPT_DEAD;
}

void
sf_mac_receipt_end(struct sf_mac_receipt *r)
{
    if (r->state == SF_RECEIPT_NONE) return; // error before the MAC check
    lck_mtx_lock(&sf_receipt_lock);
    for (struct sf_mac_receipt **p = &sf_receipts; *p; p = &(*p)->next) {
        if (*p == r) {
            *p = r->next;
            break;
        }
    }
    lck_mtx_unlock(&sf_receipt_lock);
    r->state = SF_RECEIPT_NONE;
}

/* The read-only root mount itself. A read-only bind or union mount can sit on
 * storage that is still writable through another path. */
static bool
sf_vnode_frozen(struct vnode *vp, uint32_t vid)
{
    return vp->v_mount && vnode_isreg(vp) && vnode_vid(vp) == vid &&
        (vp->v_mount->mnt_flag & (MNT_RDONLY | MNT_ROOTFS | MNT_UNION)) ==
        (MNT_RDONLY | MNT_ROOTFS) && !vnode_writecount(vp);
}

static bool
sf_read_exact(struct vnode *vp, off_t off, uint8_t *buf, uint32_t n)
{
    int resid = -1;
    return !vn_rdwr(UIO_READ, vp, (caddr_t)buf, (int)n, off, UIO_SYSSPACE,
        IO_NOAUTH, vfs_context_ucred(vfs_context_kernel()), &resid,
        current_proc()) && !resid;
}

/* Every byte of the file is either a page hashed in the pinned directory or
 * part of the signature, compared with the kernel's own copy. */
static bool
sf_file_matches(const struct cs_blob *b, uint32_t limit)
{
    struct vnode *vp = b->csb_vnode;
    const uint8_t *sig = b->csb_mem_kaddr, *cd = sig + 20;
    const uint8_t *slot = cd + sf_cd_word(cd + 16);
    off_t size = 0;
    if (vnode_size(vp, &size, vfs_context_kernel()) ||
        size != (off_t)limit + (off_t)b->csb_mem_size)
        return false;

    uint8_t *page = kalloc_data(SF_SNAPSHOT_PAGE, Z_WAITOK);
    if (!page) return false;
    bool ok = true;
    for (uint32_t off = 0; ok && off < limit; off += SF_SNAPSHOT_PAGE) {
        uint32_t n = MIN(limit - off, SF_SNAPSHOT_PAGE);
        uint8_t hash[32];
        ok = sf_read_exact(vp, off, page, n);
        if (ok) {
            sf_hash_directory(page, n, hash);
            ok = !memcmp(hash, slot + off / SF_SNAPSHOT_PAGE * 32, 32);
        }
    }
    for (uint32_t off = 0; ok && off < b->csb_mem_size; off += SF_SNAPSHOT_PAGE) {
        uint32_t n = MIN((uint32_t)b->csb_mem_size - off, SF_SNAPSHOT_PAGE);
        ok = sf_read_exact(vp, (off_t)limit + off, page, n) &&
            !memcmp(page, sig + off, n);
    }
    kfree_data(page, SF_SNAPSHOT_PAGE);
    return ok;
}

static bool
sf_snapshot_verify(const struct cs_blob *b, uint8_t digest[32])
{
    struct vnode *vp = b->csb_vnode;
    const uint8_t *sig = b->csb_mem_kaddr;
    // Pin, structure and cdhash first. No I/O for an unpinned image.
    if (!sf_directory_matches(sig, b->csb_mem_size, (const uint8_t *)b->csb_cd,
        b->csb_cdhash, &sf_snapshot_pins))
        return false;
    uint32_t limit = sf_cd_word(sig + 20 + 32), vid = vnode_vid(vp);
    if (limit > SF_SNAPSHOT_MAX_CODE || b->csb_base_offset || b->csb_start_offset ||
        b->csb_end_offset != (off_t)((limit + 4095) & ~4095U))
        return false;
    sf_hash_directory(sig + 20, b->csb_mem_size - 20, digest);
    if (!sf_vnode_frozen(vp, vid) || !sf_file_matches(b, limit) ||
        !sf_vnode_frozen(vp, vid))
        return false;
    // The reads can block. The kernel's copy must still be the pinned one.
    uint8_t again[32];
    sf_hash_directory(sig + 20, b->csb_mem_size - 20, again);
    return !memcmp(digest, again, 32);
}

#ifdef SF_VALIDATE_DYLINKER
static bool sf_policy_snapshot(const struct cs_blob *, uint8_t digest[32]);
#else
#define sf_policy_snapshot sf_snapshot_verify
#endif

const struct sf_authenticated_list *
sf_trusted_snapshot(const struct cs_blob *b, bool require_enforced_check)
{
    uint8_t digest[32];
    if (!b || !b->csb_vnode || !b->csb_mem_kaddr || !b->csb_cd) return NULL;
    struct sf_mac_receipt *r = sf_receipt_find(b);
    enum sf_receipt_state state = r ? r->state : SF_RECEIPT_NONE;
    if (r) r->state = SF_RECEIPT_DEAD; // one attempt, whatever happens below
    if (!sf_enforcing() || (r && !sf_receipt_bound(r, b))) return NULL;

    if (require_enforced_check) {
        if (state != SF_RECEIPT_COMPLETE || !sf_policy_snapshot(b, digest) ||
            memcmp(digest, r->digest, 32) || !sf_enforcing())
            return NULL;
        return &sf_snapshot_pins;
    }
    /* Without a receipt this is a revalidation of an attached blob. It can be
     * checked, but it leaves nothing a context query could use. */
    if ((r && state != SF_RECEIPT_OPEN) || !sf_policy_snapshot(b, digest))
        return NULL;
    if (r) {
        memcpy(r->digest, digest, 32);
        r->state = SF_RECEIPT_EVALUATED;
    }
    return &sf_snapshot_pins;
}
