// SPDX-License-Identifier: MIT
// Included in XNU bsd/kern/ubc_subr.c after sf_snapshot.inc, which supplies
// sf_enforcing, sf_vnode_frozen, sf_snapshot_verify, sf_read_exact and
// sf_hash_directory. The host test compiles these bytes too.
#include <libkern/amfi/amfi.h>
#include <mach-o/loader.h>
#include <mach/machine/thread_status.h>
#include <sys/trust_caches.h>
#include "sf_cache.h"
#include "sf_dylinker.h"

#define SF_DYLINKER_PATH "/usr/lib/dyld"      // DEFAULT_DYLD_PATH in mach_loader.c
#define SF_DYLINKER_MAX_HEADER (32U * 1024)   // Mach-O header and load commands
#define SF_DYLINKER_PAGE_MASK 0x3fffULL       // arm64 user pages are 16 KiB
#define SF_DYLINKER_PC 32                     // x0-x28, fp, lr, sp, pc, cpsr + pad
#define SF_DYLINKER_REGS 34

_Static_assert(TRUST_CACHE_INTERFACE_VERSION == 4, "audit TrustCache ABI");
_Static_assert(sizeof(struct mach_header_64) == 32 && sizeof(struct segment_command_64) == 72 &&
    sizeof(struct section_64) == 80 && sizeof(struct linkedit_data_command) == 16 &&
    sizeof(struct dylinker_command) == 12 && sizeof(struct thread_command) == 8, "audit Mach-O ABI");
_Static_assert(ARM_THREAD_STATE64 == 6 && ARM_THREAD_STATE64_COUNT == 2 * SF_DYLINKER_REGS,
    "audit thread state ABI");

/* buf holds exactly the header and load commands, already matched to the signed
 * page hashes. limit is the signed length and the signature fills the rest of
 * the file. Follows parse_machfile at depth 2, and is stricter where XNU ignores
 * or repairs something. A rejected image might load. An accepted one is the
 * system dylinker with all its code inside the signature. */
static bool
sf_dylinker_well_formed(const uint8_t *buf, uint32_t len, uint32_t limit, uint64_t file_size)
{
    struct mach_header_64 h;
    if (len < sizeof h) return false;
    memcpy(&h, buf, sizeof h);
    if (h.magic != MH_MAGIC_64 || h.cputype != CPU_TYPE_ARM64 || h.cpusubtype != 0 ||
        h.filetype != MH_DYLINKER || h.sizeofcmds != len - sizeof h)
        return false;

    unsigned ids = 0, threads = 0, signatures = 0, code = 0, read_only = 0;
    uint64_t pc = 0, code_start = 0, code_end = 0, vm_end = 0;
    uint32_t off = sizeof h;
    for (uint32_t i = 0; i < h.ncmds; i++) {
        struct load_command lc;
        if (len - off < sizeof lc) return false;
        memcpy(&lc, buf + off, sizeof lc);
        if (lc.cmdsize < sizeof lc || lc.cmdsize % 8 || lc.cmdsize > len - off) return false;
        const uint8_t *p = buf + off;
        off += lc.cmdsize;

        switch (lc.cmd) {
        case LC_SEGMENT_64: {
            struct segment_command_64 s;
            if (lc.cmdsize < sizeof s) return false;
            memcpy(&s, p, sizeof s);
            if (s.nsects > (lc.cmdsize - sizeof s) / sizeof(struct section_64) ||
                s.fileoff > file_size || s.filesize > file_size - s.fileoff ||
                !s.vmsize || s.vmsize > UINT64_MAX - SF_DYLINKER_PAGE_MASK - s.vmaddr ||
                s.filesize > s.vmsize ||
                ((s.fileoff | s.vmaddr) & SF_DYLINKER_PAGE_MASK))
                return false;
            // XNU maps at fixed addresses. Ascending order also rules out overlap.
            if (s.vmaddr < vm_end) return false;
            vm_end = (s.vmaddr + s.vmsize + SF_DYLINKER_PAGE_MASK) & ~SF_DYLINKER_PAGE_MASK;
            const vm_prot_t prot = s.initprot | s.maxprot;
            if ((prot & ~(VM_PROT_READ | VM_PROT_WRITE | VM_PROT_EXECUTE)) ||
                (s.initprot & ~s.maxprot) ||
                (prot & (VM_PROT_WRITE | VM_PROT_EXECUTE)) == (VM_PROT_WRITE | VM_PROT_EXECUTE))
                return false;
            /* The DSMOS pager decrypts for platform binaries only. Platform
             * evidence must not be what opens that path. */
            if (s.flags & SG_PROTECTED_VERSION_1) return false;
            if ((s.flags & SG_READ_ONLY) && read_only++) return false;
            // Only read-only data, __LINKEDIT, may reach into the signature.
            if ((prot & (VM_PROT_WRITE | VM_PROT_EXECUTE)) && s.fileoff + s.filesize > limit)
                return false;
            if (prot & VM_PROT_EXECUTE) {
                /* One code segment. It maps the header, and no zero fill or
                 * neighbouring file bytes, since XNU rounds to whole pages. */
                if (code++ || s.fileoff || s.filesize < len || s.filesize != s.vmsize ||
                    (s.filesize & SF_DYLINKER_PAGE_MASK) ||
                    s.initprot != (VM_PROT_READ | VM_PROT_EXECUTE))
                    return false;
                code_start = s.vmaddr;
                code_end = s.vmaddr + s.filesize;
            } else if (!s.fileoff && s.filesize) {
                return false; // XNU allows a single mapping of the header
            }
            break;
        }
        case LC_UNIXTHREAD: {
            uint32_t state[2];
            uint64_t regs[SF_DYLINKER_REGS];
            if (threads++ || lc.cmdsize != sizeof lc + sizeof state + sizeof regs) return false;
            memcpy(state, p + sizeof lc, sizeof state);
            memcpy(regs, p + sizeof lc + sizeof state, sizeof regs);
            if (state[0] != ARM_THREAD_STATE64 || state[1] != ARM_THREAD_STATE64_COUNT) return false;
            // XNU would load every register, including a stack of its choosing.
            for (unsigned r = 0; r < SF_DYLINKER_REGS; r++)
                if (r != SF_DYLINKER_PC && regs[r]) return false;
            pc = regs[SF_DYLINKER_PC];
            break;
        }
        case LC_ID_DYLINKER: {
            struct dylinker_command d;
            if (ids++ || lc.cmdsize < sizeof d) return false;
            memcpy(&d, p, sizeof d);
            if (d.name.offset < sizeof d || d.name.offset > lc.cmdsize ||
                lc.cmdsize - d.name.offset < sizeof SF_DYLINKER_PATH ||
                memcmp(p + d.name.offset, SF_DYLINKER_PATH, sizeof SF_DYLINKER_PATH))
                return false;
            break;
        }
        case LC_CODE_SIGNATURE: {
            struct linkedit_data_command d;
            if (signatures++ || lc.cmdsize != sizeof d) return false;
            memcpy(&d, p, sizeof d);
            if (d.dataoff != limit || d.datasize != file_size - limit) return false;
            break;
        }
        /* A dylinker cannot itself need one, have a main executable's entry
         * point, depend on other images, be encrypted or carry 32-bit segments. */
        case LC_SEGMENT:
        case LC_MAIN:
        case LC_LOAD_DYLINKER:
        case LC_LOAD_DYLIB:
        case LC_LOAD_WEAK_DYLIB:
        case LC_REEXPORT_DYLIB:
        case LC_LAZY_LOAD_DYLIB:
        case LC_LOAD_UPWARD_DYLIB:
        case LC_ENCRYPTION_INFO:
        case LC_ENCRYPTION_INFO_64:
            return false;
        default:
            break; // ignored by the kernel as well
        }
    }
    return off == len && ids == 1 && threads == 1 && signatures == 1 && code == 1 &&
        !(pc & 3) && pc >= code_start && pc < code_end;
}

/* Reads through the vnode and accepts only pages that match the directory. */
static bool
sf_dylinker_read(const struct cs_blob *b, uint32_t limit, uint8_t *buf, uint32_t from, uint32_t to)
{
    const uint8_t *cd = (const uint8_t *)b->csb_mem_kaddr + 20;
    const uint8_t *slot = cd + sf_cd_word(cd + 16);
    for (uint32_t off = from; off < to; off += SF_SNAPSHOT_PAGE) {
        uint32_t n = MIN(limit - off, SF_SNAPSHOT_PAGE);
        uint8_t hash[32];
        if (!sf_read_exact(b->csb_vnode, off, buf + off, n)) return false;
        sf_hash_directory(buf + off, n, hash);
        if (memcmp(hash, slot + off / SF_SNAPSHOT_PAGE * 32, 32)) return false;
    }
    return true;
}

static enum sf_dylinker_reason
sf_dylinker_macho(const struct cs_blob *b, uint32_t limit)
{
    struct mach_header_64 h;
    if (limit < sizeof h) return SF_DYLINKER_MACHO;
    uint8_t *buf = kalloc_data(SF_DYLINKER_MAX_HEADER, Z_WAITOK);
    if (!buf) return SF_DYLINKER_READ;
    enum sf_dylinker_reason why = SF_DYLINKER_READ;
    if (sf_dylinker_read(b, limit, buf, 0, 1)) {
        memcpy(&h, buf, sizeof h);
        const uint32_t max = MIN(limit, SF_DYLINKER_MAX_HEADER);
        why = SF_DYLINKER_MACHO;
        if (h.sizeofcmds <= max - sizeof h) {
            const uint32_t len = (uint32_t)sizeof h + h.sizeofcmds;
            if (!sf_dylinker_read(b, limit, buf, SF_SNAPSHOT_PAGE, len))
                why = SF_DYLINKER_READ;
            else if (sf_dylinker_well_formed(buf, len, limit, (uint64_t)limit + b->csb_mem_size))
                why = SF_DYLINKER_VERIFIED;
        }
    }
    kfree_data(buf, SF_DYLINKER_MAX_HEADER);
    return why;
}

/* query_trust_cache asks whichever provider is registered. Only our runtime
 * is known to answer from modules that matched an authenticated pin. */
static bool
sf_dylinker_runtime(void)
{
    return amfi && amfi->TrustCache.version == TRUST_CACHE_INTERFACE_VERSION &&
        amfi->TrustCache.loadModule == sf_tc_load_module &&
        amfi->TrustCache.query == sf_tc_query;
}

static bool
sf_dylinker_listed(const uint8_t *cdhash)
{
    TrustCacheQueryToken_t token = { 0 };
    TCType_t type = kTCTypeInvalid;
    uint64_t flags = 0;
    uint8_t hash_type = 0;
    return query_trust_cache(kTCQueryTypeStatic, cdhash, &token) == KERN_SUCCESS &&
        sf_tc_token_type(&token, &type).error == kTCReturnSuccess && type == kTCTypeStatic &&
        sf_tc_token_hash_type(&token, &hash_type).error == kTCReturnSuccess &&
        hash_type == CS_HASHTYPE_SHA256 &&
        sf_tc_token_flags(&token, &flags).error == kTCReturnSuccess && !flags;
}

/* The same blob profile as sf_verify_blob. That function is not called, since
 * sf_trusted_snapshot would use up the receipt of a MAC check in progress. */
static bool
sf_dylinker_profile(const struct cs_blob *b)
{
    return b->csb_hashtype && b->csb_cpu_type == CPU_TYPE_ARM64 &&
        b->csb_flags == (CS_VALID | CS_ADHOC | CS_LINKER_SIGNED) &&
        !b->csb_platform_binary && !b->csb_platform_path && !b->csb_teamid &&
        !b->csb_entitlements_blob && !b->csb_der_entitlements_blob &&
        !b->csb_entitlements && !b->csb_reconstituted &&
        !b->csb_base_offset && !b->csb_start_offset &&
        !b->csb_hash_firstlevel_pageshift && b->csb_hash_pageshift == 12;
}

static enum sf_dylinker_reason
sf_dylinker_check(const struct cs_blob *b)
{
    uint8_t digest[32], again[32];
    if (!b || !b->csb_vnode || !b->csb_mem_kaddr || !b->csb_cd) return SF_DYLINKER_ARGUMENT;
    if (!sf_dylinker_profile(b)) return SF_DYLINKER_PROFILE;
    if (!sf_enforcing()) return SF_DYLINKER_ENFORCEMENT;
    if (!sf_dylinker_runtime()) return SF_DYLINKER_RUNTIME;
    if (!sf_dylinker_listed(b->csb_cdhash)) return SF_DYLINKER_UNLISTED;

    const uint32_t vid = vnode_vid(b->csb_vnode);
    // Compares the full digest with the pins, then every byte of the file.
    if (!sf_snapshot_verify(b, digest)) return SF_DYLINKER_SNAPSHOT;
    const uint8_t *cd = (const uint8_t *)b->csb_mem_kaddr + 20;
    enum sf_dylinker_reason why = sf_dylinker_macho(b, sf_cd_word(cd + 32));
    if (why != SF_DYLINKER_VERIFIED) return why;

    // The reads can block. Everything they relied on must still hold.
    sf_hash_directory(cd, b->csb_mem_size - 20, again);
    if (memcmp(digest, again, 32) || !sf_vnode_frozen(b->csb_vnode, vid) || !sf_enforcing())
        return SF_DYLINKER_CHANGED;
    return SF_DYLINKER_VERIFIED;
}

bool
sf_dylinker_identity_verified(const struct cs_blob *b, enum sf_dylinker_reason *why)
{
    const enum sf_dylinker_reason result = sf_dylinker_check(b);
    if (why) *why = result;
    return result == SF_DYLINKER_VERIFIED;
}

/* Extra veto before evaluating or redeeming a MAC receipt. Dispatch only on
 * hash-checked bytes. The independent verifier uses the raw snapshot primitive,
 * so it can neither consume the receipt nor recurse into this policy. */
static bool
sf_policy_snapshot(const struct cs_blob *b, uint8_t digest[32])
{
    struct mach_header_64 h;
    const uint32_t vid = vnode_vid(b->csb_vnode);
    if (!sf_snapshot_verify(b, digest)) return false;
    const uint8_t *cd = (const uint8_t *)b->csb_cd;
    const uint32_t limit = sf_cd_word(cd + 32);
    if (limit < sizeof h) return false;
    uint8_t *page = kalloc_data(SF_SNAPSHOT_PAGE, Z_WAITOK);
    if (!page) return false;
    bool ok = sf_dylinker_read(b, limit, page, 0, 1);
    if (ok) memcpy(&h, page, sizeof h);
    kfree_data(page, SF_SNAPSHOT_PAGE);
    if (!ok || h.magic != MH_MAGIC_64 || h.cputype != CPU_TYPE_ARM64) return false;
    switch (h.filetype) {
    case MH_EXECUTE:
    case MH_DYLIB:
    case MH_BUNDLE:
        break;
    case MH_DYLINKER:
        if (!sf_dylinker_identity_verified(b, NULL)) return false;
        break;
    default:
        return false;
    }
    uint8_t current[32];
    sf_hash_directory(cd, b->csb_mem_size - 20, current);
    return !memcmp(current, digest, 32) && sf_vnode_frozen(b->csb_vnode, vid) && sf_enforcing();
}
