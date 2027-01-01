// SPDX-License-Identifier: MIT
#pragma once
#include <stdint.h>
struct cs_blob;
struct vnode;

enum sf_receipt_state {
    SF_RECEIPT_NONE = 0,  // zero initialised, not linked
    SF_RECEIPT_OPEN,      // MAC check about to start
    SF_RECEIPT_EVALUATED, // our hook ran and verified the snapshot
    SF_RECEIPT_COMPLETE,  // the whole MAC check then returned success
    SF_RECEIPT_DEAD       // refused, or already used once
};

/* Lives on the stack of ubc_cs_blob_add, for that one call. Only the owning
 * thread can find it. All pointers are borrowed and compared, not released. */
struct sf_mac_receipt {
    struct sf_mac_receipt *next;
    const void *thread;
    const struct cs_blob *blob;
    const void *vnode, *ro_blob, *signature, *directory;
    uint64_t signature_size;
    uint32_t vid;
    enum sf_receipt_state state;
    uint8_t digest[32];
};

/* Called only by receipt.patch, around mac_vnode_check_signature. None of
 * these reports success. Any disorder makes the later context query fail.
 * Kept out of line so that the object check can see the calls. */
__attribute__((noinline)) void sf_mac_receipt_begin(struct sf_mac_receipt *, struct vnode *, const struct cs_blob *);
__attribute__((noinline)) void sf_mac_receipt_complete(struct sf_mac_receipt *, int mac_error,
    unsigned int cs_flags, unsigned int signer_type);
__attribute__((noinline)) void sf_mac_receipt_end(struct sf_mac_receipt *);
