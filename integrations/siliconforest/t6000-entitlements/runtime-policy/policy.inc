// SPDX-License-Identifier: MIT
// Object probe in XNU bsd/kern/ubc_subr.c, with sf_inspect_claims compiled once.
#include "policy.h"
#include "mac.h"
#include "trust.h"
#include <libkern/crypto/sha2.h>

static inline void
sf_hash_directory(const uint8_t *cd, size_t n, uint8_t out[32])
{
    SHA256_CTX state;
    SHA256_Init(&state);
    SHA256_Update(&state, cd, n);
    SHA256_Final(out, &state);
}
#include "match.h"

static bool
sf_verify_blob(const struct cs_blob *b, bool require_enforced_check)
{
    if (!b || !b->csb_vnode || !b->csb_hashtype ||
        b->csb_cpu_type != CPU_TYPE_ARM64 ||
        b->csb_flags != (CS_VALID | CS_ADHOC | CS_LINKER_SIGNED) ||
        b->csb_platform_binary || b->csb_platform_path || b->csb_teamid ||
        b->csb_entitlements_blob || b->csb_der_entitlements_blob ||
        b->csb_entitlements || b->csb_reconstituted ||
        b->csb_base_offset || b->csb_start_offset ||
        b->csb_hash_firstlevel_pageshift || b->csb_hash_pageshift != 12)
        return false;
    return sf_directory_matches(b->csb_mem_kaddr, b->csb_mem_size,
        (const uint8_t *)b->csb_cd, b->csb_cdhash,
        sf_trusted_snapshot(b, require_enforced_check));
}

bool
sf_context_identity_verified(const struct cs_blob *b)
{
    return sf_verify_blob(b, true);
}

int
sf_check_signature(struct vnode *vp, struct label *label, cpu_type_t cpu,
    struct cs_blob *b, unsigned int *cs_flags, unsigned int *signer_type,
    int flags, unsigned int platform, char **fatal_desc, size_t *fatal_len)
{
    (void)label; (void)platform; (void)fatal_desc; (void)fatal_len;
    if (!vp || !b || b->csb_vnode != vp || !cs_flags || !signer_type ||
        *cs_flags != b->csb_flags || *signer_type != b->csb_signer_type ||
        cpu != CPU_TYPE_ARM64 || flags || !sf_verify_blob(b, false))
        return EPERM;
    // This policy only abstains from vetoing. No changes to MACF outputs.
    return 0;
}
