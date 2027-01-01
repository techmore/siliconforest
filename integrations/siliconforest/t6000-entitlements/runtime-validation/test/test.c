// SPDX-License-Identifier: MIT
// The real verifier, snapshot backend, policy and trust cache runtime on a fake
// vnode (fixture of ../runtime-snapshot/test). Types from amfi.h, the Mach-O and
// TrustCache headers and query_trust_cache itself come from the pinned XNU.
// Every pin and trust cache here is made by the test and proves no origin.
#pragma GCC diagnostic ignored "-Wreturn-type" // its main, renamed
#define SF_VALIDATE_DYLINKER 1
#define main snapshot_main
#include "../../runtime-snapshot/test/test.c"
#undef main
#pragma GCC diagnostic warning "-Wreturn-type"

#define SECURITY_READ_ONLY_LATE(t) t
static bool sf_tc_writable(void) { return true; }
static bool sf_tc_sha256(const uint8_t *p, size_t n, uint8_t out[32]) { return SHA256(p, n, out); }
#include "cache.inc"
static struct sf_module_pin module_pin;
static const struct sf_module_pins module_pins = { &module_pin, 1 };
const struct sf_module_pins *sf_trusted_module_pins(void) { return &module_pins; }

#define KERN_INVALID_ARGUMENT 4
#define KERN_NOT_FOUND 56
#include "xnu_types.h" // TrustCacheInterface_t, extracted
typedef struct { TrustCacheInterface_t TrustCache; } amfi_t;
static const amfi_t *amfi;
static TrustCacheRuntime_t runtime, *trust_cache_rt = &runtime;
static TrustCacheMutableRuntime_t mutable_runtime;
static TrustCache_t cache;
static int trust_cache_rt_lock;
static int queries;
#define lck_rw_lock_shared(l) ((*(l))++)
#define lck_rw_unlock_shared(l) ((*(l))--)
#define printf(...) ((void)queries)
#include "xnu_extract.h" // xnu_query_trust_cache and query_trust_cache
#undef printf

/* Runs as the verifier allocates its header buffer, after the full file check. */
static void (*before_header)(void);
static void *header_alloc(size_t n, int f)
{
    if (before_header) before_header();
    return kalloc_data(n, f);
}
#define kalloc_data header_alloc
#include "../sf_dylinker.inc"
#undef kalloc_data

static const amfi_t table = { { .version = 4, .loadModule = sf_tc_load_module, .query = sf_tc_query } };

/* A small dylinker. Offsets of its load commands: */
enum { TEXT = 32, DATA = TEXT + 72 + 80, LINKEDIT = DATA + 72, ID = LINKEDIT + 72, THREAD = ID + 32,
    SIG = THREAD + 288, UUID = SIG + 16, END = UUID + 24, PAGE = 0x4000,
    LIMIT = 2 * PAGE + 1234, CODE_PAGES = (LIMIT + 4095) / 4096,
    SIG_SIZE = 20 + 96 + CODE_PAGES * 32, SIZE = LIMIT + SIG_SIZE };
static uint8_t *F; // the file under construction
#define U32(off) (*(uint32_t *)(void *)(F + (off)))
#define U64(off) (*(uint64_t *)(void *)(F + (off)))
/* Field offsets in segment_command_64, as the pinned loader.h has them. */
#define SEG(off, field) (*(__typeof__(((struct segment_command_64 *)0)->field) *)(void *) \
    (F + (off) + offsetof(struct segment_command_64, field)))
#define HDR(field) (((struct mach_header_64 *)(void *)F)->field)
#define REG(n) U64(THREAD + 16 + 8 * (n))

static void segment(int off, int size, uint64_t addr, uint64_t vmsize, uint64_t fileoff,
    uint64_t filesize, int prot, uint32_t sections)
{
    struct segment_command_64 s = { .cmd = LC_SEGMENT_64, .cmdsize = (uint32_t)size, .vmaddr = addr,
        .vmsize = vmsize, .fileoff = fileoff, .filesize = filesize, .maxprot = prot,
        .initprot = prot, .nsects = sections };
    memcpy(F + off, &s, sizeof s);
}

static void construct(void)
{
    F = calloc(1, SIZE);
    for (uint32_t i = END; i < LIMIT; i++) F[i] = (uint8_t)(i * 31 + i / 4096);
    struct mach_header_64 h = { .magic = MH_MAGIC_64, .cputype = CPU_TYPE_ARM64,
        .filetype = MH_DYLINKER, .ncmds = 7, .sizeofcmds = END - 32 };
    memcpy(F, &h, sizeof h);
    segment(TEXT, 72 + 80, 0, PAGE, 0, PAGE, VM_PROT_READ | VM_PROT_EXECUTE, 1);
    segment(DATA, 72, PAGE, 2 * PAGE, PAGE, PAGE, VM_PROT_READ | VM_PROT_WRITE, 0);
    segment(LINKEDIT, 72, 3 * PAGE, PAGE, 2 * PAGE, SIZE - 2 * PAGE, VM_PROT_READ, 0);
    SEG(DATA, flags) = SG_READ_ONLY;
    U32(ID) = LC_ID_DYLINKER; U32(ID + 4) = 32; U32(ID + 8) = 12;
    strcpy((char *)F + ID + 12, "/usr/lib/dyld");
    U32(THREAD) = LC_UNIXTHREAD; U32(THREAD + 4) = 288; U32(THREAD + 8) = 6; U32(THREAD + 12) = 68;
    REG(32) = 0x1000;
    U32(SIG) = LC_CODE_SIGNATURE; U32(SIG + 4) = 16; U32(SIG + 8) = LIMIT; U32(SIG + 12) = SIG_SIZE;
    U32(UUID) = LC_UUID; U32(UUID + 4) = 24;
}

/* Loads the directory's cdhash as the given type through the real runtime. */
static void list_it(const struct image *m, TCType_t type)
{
    uint8_t module[46] = { 1 };
    memset(module + 4, 0x42, 16);
    module[20] = 1;
    memcpy(module + 24, m->blob.csb_cdhash, 20);
    module[44] = 2;
    memset(&sf_tc_state, 0, sizeof sf_tc_state);
    runtime = (TrustCacheRuntime_t){ 0 };
    mutable_runtime = (TrustCacheMutableRuntime_t){ 0 };
    cache = (TrustCache_t){ 0 };
    CHECK(sf_trust_cache_runtime_init(&runtime, &mutable_runtime, false, true));
    module_pin = (struct sf_module_pin){ .type = type, .size = sizeof module };
    SHA256(module, sizeof module, module_pin.sha256);
    CHECK(sf_tc_load_module(&runtime, type, &cache, (uintptr_t)module, sizeof module).error == 0);
    amfi = &table;
}

/* Signs, pins and lists whatever F holds, so that only the check under test
 * can refuse it. */
static void finish(struct image *m)
{
    uint8_t *s = F + LIMIT, *cd = s + 20;
    put(s, 0xfade0cc0); put(s+4, SIG_SIZE); put(s+8, 1); put(s+16, 20);
    put(cd, 0xfade0c02); put(cd+4, SIG_SIZE - 20); put(cd+8, 0x20400);
    put(cd+12, 0x20002); put(cd+16, 96); put(cd+20, 88);
    put(cd+28, CODE_PAGES); put(cd+32, LIMIT);
    cd[36] = 32; cd[37] = 2; cd[39] = 12;
    memcpy(cd+88, "dyld", 5);
    memset(cd+93, 'x', 2);
    cd[92] = 'x';
    for (uint32_t i = 0; i < CODE_PAGES; i++)
        SHA256(F + i*4096, MIN(LIMIT - i*4096, 4096), cd + 96 + i*32);
    wrap(m, F, LIMIT, SIZE);
    memset(pin_store, 0x11, sizeof pin_store);
    SHA256(m->signature + 20, SIG_SIZE - 20, pin_store[1]);
    sf_snapshot_pins = (struct sf_authenticated_list){ (const uint8_t (*)[32])pin_store, 3 };
    mac_proc_enforce = mac_vnode_enforce = 1;
    sys_enforce = proc_enforce = 1;
    fault = NO_FAULT;
    reads = 0;
    fault_blob = &m->blob;
    before_header = NULL;
    list_it(m, kTCTypeStatic);
}

static struct image im;
static void start(void)
{
    if (real_path) { fresh(&im); list_it(&im, kTCTypeStatic); F = im.vnode.data; before_header = NULL; }
    else { construct(); finish(&im); }
}

static void expect_at(enum sf_dylinker_reason want, int line)
{
    enum sf_dylinker_reason why = 99;
    struct cs_blob before = im.blob;
    bool ok = sf_dylinker_identity_verified(&im.blob, &why);
    if (why != want) { fprintf(stderr, "FAIL line %d: reason %d, want %d\n", line, why, want); exit(1); }
    CHECK(ok == (want == SF_DYLINKER_VERIFIED));
    CHECK(!memcmp(&before, &im.blob, sizeof before) && !live_allocs && !trust_cache_rt_lock);
}
#define EXPECT(why) expect_at(SF_DYLINKER_##why, __LINE__)
/* State changed after signing */
#define STATE(why, edit) do { start(); edit; EXPECT(why); drop(&im); } while (0)
/* A malformed image that is nevertheless signed, pinned and listed */
#define IMAGE(why, edit) do { construct(); edit; finish(&im); EXPECT(why); drop(&im); } while (0)
#define BAD(edit) IMAGE(MACHO, edit)

static void dylinker_accepts(void)
{
    if (!real_path) {
        IMAGE(VERIFIED, (U32(UUID + 4) = 8, HDR(sizeofcmds) -= 16));
    }
    start();
    EXPECT(VERIFIED);
    CHECK(sf_dylinker_identity_verified(&im.blob, NULL));
    drop(&im);
}

static void arguments(void)
{
    start();
    enum sf_dylinker_reason why = 99;
    CHECK(!sf_dylinker_identity_verified(NULL, &why) && why == SF_DYLINKER_ARGUMENT);
    CHECK(!sf_dylinker_identity_verified(NULL, NULL));
    drop(&im);
    STATE(ARGUMENT, im.blob.csb_vnode = NULL);
    STATE(ARGUMENT, im.blob.csb_mem_kaddr = NULL);
    STATE(ARGUMENT, im.blob.csb_cd = NULL);
    STATE(PROFILE, im.blob.csb_hashtype = NULL);
    STATE(PROFILE, im.blob.csb_cpu_type = -1);
    STATE(PROFILE, im.blob.csb_flags |= 0x04000000); // CS_PLATFORM_BINARY is not evidence
    STATE(PROFILE, im.blob.csb_flags &= ~CS_VALID);
    STATE(PROFILE, im.blob.csb_platform_binary = 1);
    STATE(PROFILE, im.blob.csb_platform_path = 1);
    STATE(PROFILE, im.blob.csb_teamid = "T");
    STATE(PROFILE, im.blob.csb_entitlements_blob = &im);
    STATE(PROFILE, im.blob.csb_der_entitlements_blob = &im);
    STATE(PROFILE, im.blob.csb_entitlements = &im);
    STATE(PROFILE, im.blob.csb_reconstituted = 1);
    STATE(PROFILE, im.blob.csb_base_offset = 4096);
    STATE(PROFILE, im.blob.csb_start_offset = 4096);
    STATE(PROFILE, im.blob.csb_hash_firstlevel_pageshift = 12);
    STATE(PROFILE, im.blob.csb_hash_pageshift = 14);
    STATE(ENFORCEMENT, mac_proc_enforce = 0);
    STATE(ENFORCEMENT, mac_vnode_enforce = 0);
    STATE(ENFORCEMENT, sys_enforce = 0);
    STATE(ENFORCEMENT, proc_enforce = 0);
}

/* What the placeholder AMFI extension does: agree with everything. */
static TCReturn_t yes_query(const TrustCacheRuntime_t *r, TCQueryType_t q,
    const uint8_t h[kTCEntryHashSize], TrustCacheQueryToken_t *t)
{
    (void)r; (void)q; (void)h;
    *t = (TrustCacheQueryToken_t){ &cache, sf_tc_state.modules[0].bytes + 24 };
    return (TCReturn_t){ 0 };
}
static TCReturn_t yes_load(TrustCacheRuntime_t *r, const TCType_t y, TrustCache_t *t,
    const uintptr_t a, const size_t n)
{
    (void)r; (void)y; (void)t; (void)a; (void)n;
    return (TCReturn_t){ 0 };
}

static void trust_cache(void)
{
    amfi_t other = table;
    STATE(RUNTIME, amfi = NULL);
    other.TrustCache.version = 3;
    STATE(RUNTIME, amfi = &other);
    other = table;
    other.TrustCache.query = yes_query;
    STATE(RUNTIME, amfi = &other);
    other = table;
    other.TrustCache.loadModule = yes_load;
    STATE(RUNTIME, amfi = &other);
    STATE(UNLISTED, list_it(&im, kTCTypeEngineering));
    STATE(UNLISTED, sf_tc_state.count = 0);
    STATE(UNLISTED, runtime.tcr_private = NULL);
    // Entries the runtime refuses to load, put there by corruption
    STATE(UNLISTED, sf_tc_state.modules[0].bytes[44] = 1);
    STATE(UNLISTED, sf_tc_state.modules[0].bytes[45] = 1);
    start();                         // the cdhash of another image
    sf_tc_state.modules[0].bytes[24 + 19] ^= 1;
    EXPECT(UNLISTED);
    CHECK(reads == 0);               // no file I/O for an unlisted image
    drop(&im);
}

static void snapshot(void)
{
    STATE(SNAPSHOT, sf_snapshot_pins.count = 0);
    STATE(SNAPSHOT, pin_store[1][31] ^= 1); // the listed cdhash, another directory
    STATE(SNAPSHOT, im.mount.mnt_flag &= ~MNT_RDONLY);
    STATE(SNAPSHOT, im.vnode.writers = 1);
    STATE(SNAPSHOT, im.vnode.size -= 1);
    uint32_t step = real_path ? 99991 : 251;
    start();
    uint32_t size = im.size;
    drop(&im);
    for (uint32_t i = 0; i < size; i += step) STATE(SNAPSHOT, im.vnode.data[i] ^= 4);
}

static void edit_header(void) { im.vnode.data[40] ^= 1; }
static void edit_later(void) { im.vnode.data[4096 + 8] ^= 1; }
static void no_memory(void) { fault = NO_MEMORY; }
static void races(void)
{
    start();
    EXPECT(VERIFIED);
    int total = reads;
    drop(&im);
    // Every kind of trouble at every read. None may end in acceptance.
    for (int f = IO_ERROR; f <= MAC_OFF; f++)
        for (int at = 0; at < total; at += real_path && at < total - 2 ? 97 : 1) {
            start();
            fault = (enum fault)f;
            fault_at = at;
            if (at == total - 1)     // in the header read, after the full file check
                expect_at(f <= SHORT_READ ? SF_DYLINKER_READ : SF_DYLINKER_CHANGED, __LINE__);
            else
                CHECK(!sf_dylinker_identity_verified(&im.blob, NULL));
            drop(&im);
            if (at + 97 >= total && at < total - 1 && real_path) at = total - 2;
        }
    STATE(READ, before_header = edit_header);
    STATE(READ, before_header = no_memory);
}

/* Load commands that continue on the second 4 KiB page. */
static void long_commands(void)
{
#define LONG do { HDR(ncmds)++; HDR(sizeofcmds) = 9000 - 32; U32(END) = 0x7f; \
    U32(END + 4) = 9000 - END; } while (0)
    IMAGE(VERIFIED, LONG);
    CHECK(im.limit == LIMIT);
    construct(); LONG; finish(&im);
    before_header = edit_later;
    EXPECT(READ);
    drop(&im);
    BAD(HDR(sizeofcmds) = 32 * 1024 - 32);  // more than the code segment maps
    BAD(HDR(sizeofcmds) = 32 * 1024);       // more than the buffer
    BAD(HDR(sizeofcmds) = UINT32_MAX);
    BAD(HDR(sizeofcmds) = UINT32_MAX - 31);
}

static void header(void)
{
    BAD(HDR(magic) = 0xcffaedfe);
    BAD(HDR(magic) = 0xcafebabe);
    BAD(HDR(cputype) = 0x01000007);
    BAD(HDR(cpusubtype) = 2);
    BAD(HDR(filetype) = MH_EXECUTE);
    BAD(HDR(filetype) = MH_DYLIB);
    BAD(HDR(ncmds) = 0);
    BAD(HDR(ncmds) = 6);             // bytes that no command accounts for
    BAD(HDR(ncmds) = 8);
    BAD(HDR(ncmds) = UINT32_MAX);
    BAD(HDR(sizeofcmds) = 0);
    BAD(HDR(sizeofcmds) -= 8);
    BAD(HDR(sizeofcmds) += 8);
    BAD(U32(UUID + 4) = 0);
    BAD(U32(UUID + 4) = 4);
    BAD(U32(UUID + 4) = 32);
    BAD(U32(UUID + 4) = UINT32_MAX - 7);
    BAD((HDR(sizeofcmds) -= 4, U32(UUID + 4) = 20)); // unaligned size
    const uint32_t banned[] = { LC_SEGMENT, LC_MAIN, LC_LOAD_DYLINKER, LC_LOAD_DYLIB,
        LC_LOAD_WEAK_DYLIB, LC_REEXPORT_DYLIB, LC_LAZY_LOAD_DYLIB, LC_LOAD_UPWARD_DYLIB,
        LC_ENCRYPTION_INFO, LC_ENCRYPTION_INFO_64 };
    for (size_t i = 0; i < sizeof banned / sizeof *banned; i++) BAD(U32(UUID) = banned[i]);
}

static void segments(void)
{
    BAD((U32(UUID) = LC_SEGMENT_64));         // too short for one
    BAD(SEG(TEXT, nsects) = 2);
    BAD(SEG(TEXT, nsects) = UINT32_MAX);
    BAD(SEG(LINKEDIT, fileoff) = 1ULL << 40);
    BAD(SEG(LINKEDIT, filesize) += 1);
    BAD(SEG(LINKEDIT, filesize) = UINT64_MAX);
    BAD(SEG(LINKEDIT, filesize) = UINT64_MAX - 2 * PAGE + 1);
    BAD((SEG(LINKEDIT, vmsize) = 0, SEG(LINKEDIT, filesize) = 0));
    BAD(SEG(LINKEDIT, vmsize) = 64);          // less than it reads
    BAD(SEG(LINKEDIT, vmaddr) = UINT64_MAX - PAGE + 1);
    BAD(SEG(LINKEDIT, vmsize) = UINT64_MAX - 3 * PAGE);
    BAD(SEG(LINKEDIT, vmaddr) += 4096);
    BAD((SEG(LINKEDIT, fileoff) += 1, SEG(LINKEDIT, filesize) -= 1));
    BAD(SEG(DATA, vmaddr) = 0);               // over the code
    BAD(SEG(LINKEDIT, vmaddr) = 2 * PAGE);    // over the zero-filled part of data
    BAD(SEG(DATA, maxprot) |= VM_PROT_EXECUTE);
    BAD(SEG(TEXT, maxprot) |= VM_PROT_WRITE);
    BAD((SEG(TEXT, initprot) |= VM_PROT_WRITE, SEG(TEXT, maxprot) |= VM_PROT_WRITE));
    BAD(SEG(TEXT, maxprot) = VM_PROT_READ);
    BAD((SEG(LINKEDIT, initprot) |= 8, SEG(LINKEDIT, maxprot) |= 8));
    BAD(SEG(TEXT, initprot) = VM_PROT_READ);
    BAD((SEG(TEXT, initprot) = VM_PROT_EXECUTE, SEG(TEXT, maxprot) = VM_PROT_EXECUTE));
    BAD((SEG(TEXT, initprot) = VM_PROT_READ, SEG(TEXT, maxprot) = VM_PROT_READ)); // no code
    BAD(SEG(TEXT, flags) |= SG_PROTECTED_VERSION_1);
    BAD(SEG(LINKEDIT, flags) |= SG_PROTECTED_VERSION_1);
    BAD(SEG(LINKEDIT, flags) |= SG_READ_ONLY);
    BAD((SEG(LINKEDIT, initprot) |= VM_PROT_WRITE, SEG(LINKEDIT, maxprot) |= VM_PROT_WRITE));
    BAD((SEG(LINKEDIT, initprot) |= VM_PROT_EXECUTE, SEG(LINKEDIT, maxprot) |= VM_PROT_EXECUTE));
    BAD((SEG(DATA, initprot) = SEG(DATA, maxprot) = 5, SEG(DATA, vmsize) = PAGE)); // second code
    BAD((SEG(TEXT, fileoff) = PAGE));         // the header is not mapped
    BAD((SEG(TEXT, vmsize) = PAGE / 2, SEG(TEXT, filesize) = PAGE / 2)); // rounds up
    BAD((SEG(TEXT, vmsize) = SEG(TEXT, filesize) = 512));
    BAD((SEG(DATA, vmaddr) = 2 * PAGE, SEG(TEXT, vmsize) = 2 * PAGE, // zero-filled code
        SEG(LINKEDIT, vmaddr) = 4 * PAGE));
    BAD((SEG(DATA, fileoff) = 0));            // the header again, writable
    BAD((SEG(LINKEDIT, fileoff) = 0, SEG(LINKEDIT, filesize) = PAGE));
}

static void entry_and_identity(void)
{
    BAD(REG(32) = PAGE);
    BAD(REG(32) = PAGE + 16);
    BAD(REG(32) = UINT64_MAX - 3);
    BAD(REG(32) = 0x1002);
    BAD(REG(0) = 1);
    BAD(REG(31) = 0x1000);           // its own stack
    BAD(REG(33) = 1);                // cpsr
    BAD(U32(THREAD + 8) = 1);
    BAD(U32(THREAD + 12) = 66);
    BAD(U32(THREAD + 12) = UINT32_MAX);
    BAD(U32(THREAD) = 0x7f);         // none
    BAD((U32(THREAD + 4) = 272, U32(THREAD + 272) = 0x7f, U32(THREAD + 276) = 16, HDR(ncmds)++));
    IMAGE(VERIFIED, REG(32) = PAGE - 4);
    BAD((SEG(TEXT, vmaddr) = PAGE, SEG(DATA, vmaddr) = 2 * PAGE, SEG(LINKEDIT, vmaddr) = 4 * PAGE));
    IMAGE(VERIFIED, (SEG(TEXT, vmaddr) = PAGE, SEG(DATA, vmaddr) = 2 * PAGE,
        SEG(LINKEDIT, vmaddr) = 4 * PAGE, REG(32) = PAGE));
    BAD(strcpy((char *)F + ID + 12, "/usr/lib/dyle"));
    BAD(strcpy((char *)F + ID + 12, "/usr/lib/dyld2"));
    BAD(U32(ID + 8) = 8);            // overlaps the command itself
    BAD(U32(ID + 8) = 19);           // no room for the path
    BAD(U32(ID + 8) = 33);
    BAD(U32(ID + 8) = UINT32_MAX);
    BAD(U32(ID) = 0x7f);
    BAD((U32(UUID) = LC_ID_DYLINKER));
    BAD(U32(SIG + 8) -= 16);
    BAD(U32(SIG + 12) -= 16);
    BAD(U32(SIG) = 0x7f);
    BAD((U32(UUID) = LC_CODE_SIGNATURE));
    // Grow a command into the optional UUID without invalidating later commands.
    BAD((U32(SIG + 4) += 24, HDR(ncmds)--));
    BAD((memmove(F + SIG + 24, F + SIG, 16), U32(THREAD + 4) += 24, HDR(ncmds)--));
    // Move the name just before the UUID. Its terminator spills into that command.
    BAD((memmove(F + ID, F + THREAD, 304), U32(SIG - 16) = LC_ID_DYLINKER,
         U32(SIG - 12) = 32, U32(SIG - 8) = 19, U32(UUID) = 0x100,
         memcpy(F + SIG + 3, "/usr/lib/dyld", 14)));
    // Exact duplicates of each command that must appear once
#define TWICE(at, size) BAD((memmove(F + END, F + (at), size), HDR(ncmds)++, HDR(sizeofcmds) += (size)))
    TWICE(ID, 32);
    TWICE(THREAD, 288);
    TWICE(SIG, 16);
    TWICE(TEXT, 152);
}

static void remove_provider(struct image *m)
{
    (void)m;
    amfi = NULL;
}

static void policy(void)
{
    start();
    struct cs_blob original = im.blob;
    CHECK(add_blob(&im, HOOK) == 0);
    CHECK(!memcmp(&original, &im.blob, sizeof original));
    CHECK(add_blob(&im, HOOK | OTHER_DENIES) == EACCES);
    CHECK(add_blob(&im, 0) == EPERM);
    between = remove_provider;
    CHECK(add_blob(&im, HOOK) == EPERM);
    between = NULL;
    CHECK(add_blob(&im, HOOK) == EPERM);
    list_it(&im, kTCTypeEngineering);
    CHECK(add_blob(&im, HOOK) == EPERM);
    drop(&im);
    if (real_path) return;

    construct();
    REG(32) = PAGE;
    finish(&im);
    CHECK(add_blob(&im, HOOK) == EPERM);
    drop(&im);

    construct();
    HDR(filetype) = MH_OBJECT;
    finish(&im);
    CHECK(add_blob(&im, HOOK) == EPERM);
    drop(&im);

    construct();
    HDR(filetype) = MH_EXECUTE;
    finish(&im);
    amfi = NULL; // no dylinker check for ordinary executables
    CHECK(add_blob(&im, HOOK) == 0);
    pin_store[1][31] ^= 1;
    CHECK(add_blob(&im, HOOK) == EPERM);
    drop(&im);
}

static void receipts(void)
{
    // Inside an open MAC check the receipt must survive untouched.
    start();
    struct sf_mac_receipt r = {0};
    unsigned flags = im.blob.csb_flags, signer = im.blob.csb_signer_type;
    sf_mac_receipt_begin(&r, &im.vnode, &im.blob);
    EXPECT(VERIFIED);
    CHECK(r.state == SF_RECEIPT_OPEN);
    CHECK(hook(&im, &flags, &signer) == 0);
    EXPECT(VERIFIED);
    CHECK(r.state == SF_RECEIPT_EVALUATED);
    sf_mac_receipt_complete(&r, 0, flags, signer);
    EXPECT(VERIFIED);
    CHECK(r.state == SF_RECEIPT_COMPLETE && sf_context_identity_verified(&im.blob));
    sf_mac_receipt_end(&r);
    // And success must not stand in for a MAC check.
    EXPECT(VERIFIED);
    CHECK(!sf_context_identity_verified(&im.blob));
    drop(&im);
}

/* Parser alone, on exact-size heap copies so that ASan sees any overread. */
static void fuzz(void)
{
    construct();
    uint8_t *good = F;
    for (uint32_t n = 0; n <= END; n++) {
        uint8_t *p = malloc(n + !n);
        memcpy(p, good, n);
        CHECK(sf_dylinker_well_formed(p, n, LIMIT, SIZE) == (n == END));
        free(p);
    }
    const uint32_t odd[] = { 0, 1, 4, 7, 8, 12, 16, 72, 0x3fff, PAGE, LIMIT, SIZE, 0x7fffffff,
        0x80000000, UINT32_MAX - 7, UINT32_MAX };
    uint32_t x = 1, accepted = 0;
    for (int i = 0; i < 300000; i++) {
        F = malloc(END);
        memcpy(F, good, END);
        for (int k = 0; k <= (i & 3); k++) {
            x = x * 1664525 + 1013904223;
            uint32_t at = (x >> 8) % (END / 4) * 4;
            x = x * 1664525 + 1013904223;
            U32(at) = x >> 31 ? odd[x >> 8 & 15] : U32(at) ^ 1U << (x >> 8 & 31);
        }
        if (sf_dylinker_well_formed(F, END, LIMIT, SIZE)) {
            accepted++;
            CHECK(HDR(filetype) == MH_DYLINKER);
            CHECK(SEG(TEXT, filesize) == PAGE);
            CHECK(SEG(TEXT, initprot) == 5);
            // A mutated command tag can turn the data segment into an ignored command.
            if (U32(DATA) == LC_SEGMENT_64) CHECK(!(SEG(DATA, maxprot) & 4));
            CHECK(!REG(31));
            CHECK(REG(32) - SEG(TEXT, vmaddr) < PAGE);
            CHECK(U32(SIG + 8) == LIMIT);
            CHECK(!memcmp(F + ID + U32(ID + 8), "/usr/lib/dyld", 14));
        }
        free(F);
    }
    CHECK(accepted > 1000 && accepted < 200000); // the UUID, section and names are free
    free(good);
}

int main(int argc, char **argv)
{
    if (argc > 1) real_path = argv[1];
    dylinker_accepts();
    arguments();
    trust_cache();
    snapshot();
    races();
    receipts();
    policy();
    if (!real_path) {
        long_commands();
        header();
        segments();
        entry_and_identity();
        fuzz();
    }
    printf("PASS %d checks on %s\n", checks, real_path ? real_path : "a synthetic dylinker");
}
