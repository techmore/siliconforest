// SPDX-License-Identifier: MIT
// Admits an image through the real policy, context callback and snapshot
// backend (fixture of ../runtime-snapshot/test), attaches it, then queries it.
// xnu_extract.h holds functions copied from the pinned XNU by test_host.py.
#pragma GCC diagnostic ignored "-Wreturn-type" // its main, renamed
#define main snapshot_main
#include "../../runtime-snapshot/test/test.c"
#undef main
#pragma GCC diagnostic warning "-Wreturn-type"
#include <setjmp.h>

#define CS_CDHASH_LEN 20
#define CS_SIGNED 0x20000000
#define UI_CSBLOBINVALID 0x100
#define KERN_INVALID_ARGUMENT 4
#define KERN_DENIED 53
#define KERN_NOT_FOUND 56
typedef struct { uint32_t magic, length; } CS_GenericBlob;
typedef void *CEQueryContext_t;
typedef struct proc {
    struct vnode *p_textvp;
    off_t p_textoff;
    uint32_t flags;
} *proc_t;
static uint32_t proc_getcsflags(proc_t p) { return p->flags; }

/* Holds and the vnode lock are counted. on_lock runs as the lock is taken. */
static int holds, locks, in_smr, dying;
static void (*on_lock)(void);
#define VFS_SMR_DECLARE extern int vfs_smr_unused
#define vfs_smr_enter() (in_smr++)
#define vfs_smr_leave() (in_smr--)
static bool vnode_hold_smr(struct vnode *vp)
{
    CHECK(vp && in_smr == 1 && !locks);
    if (dying) return false;
    holds++;
    return true;
}
static void vnode_drop(struct vnode *vp) { CHECK(vp && holds == 1 && !locks); holds--; }
static void vnode_lock(struct vnode *vp)
{
    CHECK(vp && !locks && !in_smr);
    locks++;
    if (on_lock) on_lock();
}
#define vnode_lock_spin(vp) do { CHECK(holds == 1); vnode_lock(vp); } while (0)
static void vnode_unlock(struct vnode *vp) { CHECK(vp && locks == 1); locks--; }
static struct cs_blob *ubc_get_cs_blobs(struct vnode *vp)
{
    return vp->v_ubcinfo ? vp->v_ubcinfo->cs_blobs : NULL;
}
static uint32_t cs_blob_generation_count = 1;
uint32_t nc_smr_enabled = 1;

static jmp_buf panicked;
#define panic(...) (snprintf(NULL, 0, __VA_ARGS__), longjmp(panicked, 1))
static int notices;
#define printf(...) (notices++)
#include "xnu_types.h"
typedef struct {
    amfi_OSEntitlements_invalidate OSEntitlements_invalidate;
    amfi_OSEntitlements_asDict OSEntitlements_asdict;
    amfi_OSEntitlements_get_transmuted_blob OSEntitlements_get_transmuted;
    amfi_OSEntitlements_get_xml_blob OSEntitlements_get_xml;
    OSEntitlementsInterface_t OSEntitlements;
} amfi_t;
static const amfi_t *amfi;
#include "../sf_queries.inc"

/* Shims for the extracted XNU functions. */
#define ZONE_ID_CS_BLOB 0
#define zalloc_ro_update_field(z, o, f, v) ((o)->f = *(v))
static int released;
static void osobject_release(void *o) { CHECK(o); released++; }
static void ubc_cs_blob_deallocate(uintptr_t a, size_t n) { CHECK(a && n); }
typedef uintptr_t vm_offset_t;
typedef struct task *task_t;
typedef int boolean_t;
typedef void OSObject;
static char kernel_task_store, user_task_store, os_false;
#define kernel_task ((task_t)&kernel_task_store)
#define current_task() ((task_t)&user_task_store)
#define kOSBooleanFalse ((void *)&os_false)
#define OSSafeReleaseNULL(o) osobject_release(o)
#undef assert
#define assert(x) CHECK(x)
static struct proc self;
static void *get_bsdtask_info(task_t t) { CHECK(t == current_task()); return &self; }
#include "xnu_extract.h"
#undef printf

/* Host only. No kernel source contains a table with these callbacks. */
static const amfi_t table = {
    sf_entitlements_invalidate, sf_entitlements_as_dictionary,
    sf_entitlements_get_transmuted, sf_entitlements_get_xml,
    { .adjustContext = sf_adjust_no_claims,
      .queryEntitlementBooleanWithProc = sf_query_entitlement_boolean,
      .queryEntitlementStringWithProc = sf_query_entitlement_string,
      .copyEntitlementAsOSObjectWithProc = sf_copy_entitlement },
};
static kern_return_t other_adjust(void *o, struct cs_blob *b, const CEContext_t *c)
{
    (void)o; (void)b; (void)c;
    return KERN_SUCCESS;
}

static struct image im;
static struct ubc_info info;
static struct cs_blob attached, extra;

static void run(void) // what the end of ubc_cs_blob_add and then exec leave behind
{
    fresh(&im);
    im.blob.csb_ro_addr = &attached;
    CHECK(add_blob(&im, HOOK) == 0);
    attached = im.blob;
    info = (struct ubc_info){ .cs_blobs = &attached, .cs_add_gen = 1 };
    im.vnode.v_ubcinfo = &info;
    self = (struct proc){ &im.vnode, 0, CS_SIGNED | CS_VALID | CS_ADHOC };
    amfi = &table;
    cs_blob_generation_count = nc_smr_enabled = 1;
    dying = reads = 0;
}

static void finish(void)
{
    on_lock = NULL;
    CHECK(!holds && !locks && !in_smr && !reads);
    drop(&im);
}

static void expect(kern_return_t want)
{
    void *object = &object;
    CHECK(sf_query_entitlement_boolean(&self, "a") == want);
    CHECK(sf_query_entitlement_string(&self, "a", "b") == want);
    CHECK(sf_copy_entitlement(&self, "a", &object) == want && !object);
    // XNU's callers turn either answer into "not entitled".
    CHECK(!IOTaskHasEntitlement(NULL, "a"));
    CHECK(!IOTaskHasStringEntitlement(NULL, "a", "b"));
    CHECK(!IOTaskHasEntitlementAsBooleanOrObject(NULL, "a"));
}

#define REFUSE(change) do { run(); expect(KERN_NOT_FOUND); change; \
    expect(KERN_DENIED); finish(); } while (0)

static void arguments(void)
{
    void *object = &object;
    run();
    CHECK(sf_query_entitlement_boolean(NULL, "a") == KERN_INVALID_ARGUMENT);
    CHECK(sf_query_entitlement_boolean(&self, NULL) == KERN_INVALID_ARGUMENT);
    CHECK(sf_query_entitlement_string(NULL, "a", "b") == KERN_INVALID_ARGUMENT);
    CHECK(sf_query_entitlement_string(&self, NULL, "b") == KERN_INVALID_ARGUMENT);
    CHECK(sf_query_entitlement_string(&self, "a", NULL) == KERN_INVALID_ARGUMENT);
    CHECK(sf_copy_entitlement(&self, "a", NULL) == KERN_INVALID_ARGUMENT);
    CHECK(sf_copy_entitlement(NULL, "a", &object) == KERN_INVALID_ARGUMENT && !object);
    object = &object;
    CHECK(sf_copy_entitlement(&self, NULL, &object) == KERN_INVALID_ARGUMENT && !object);
    finish();
}

static void provenance(void)
{
    static amfi_t foreign;
    foreign = table;
    foreign.OSEntitlements.adjustContext = other_adjust;
    REFUSE(amfi = NULL);
    REFUSE(amfi = &foreign);
    REFUSE(mac_vnode_enforce = 0);
    REFUSE(proc_enforce = 0);
    REFUSE(attached.csb_ro_addr = &im.blob);
    REFUSE(attached.csb_vnode = &other.vnode);
    REFUSE(pin_store[1][0] ^= 1);
    REFUSE(pin_store[1][19] ^= 1);
    REFUSE(sf_snapshot_pins.count = 0);
    REFUSE(sf_snapshot_pins.count = 257);
    REFUSE(sf_snapshot_pins.digests = NULL);
}

static void process(void)
{
    REFUSE(self.flags &= ~CS_VALID);
    REFUSE(self.flags &= ~CS_SIGNED);
    REFUSE(self.p_textvp = NULL);
    REFUSE(self.p_textoff = 4096);
    REFUSE(nc_smr_enabled = 0);
    REFUSE(dying = 1);
}

static void truncate_signature(void) // really short, so that ASan sees any overread
{
    im.signature = realloc(im.signature, 40);
    attached.csb_mem_kaddr = im.signature;
    attached.csb_cd = (void *)(im.signature + 20);
    attached.csb_mem_size = 40;
}

static void blob(void)
{
    static int x;
    REFUSE(im.vnode.v_ubcinfo = NULL);
    REFUSE(info.cs_blobs = NULL);
    REFUSE(attached.csb_next = &extra);
    REFUSE(attached.csb_flags |= 0x4000000);
    REFUSE(attached.csb_cpu_type = 7);
    REFUSE(attached.csb_platform_binary = 1);
    REFUSE(attached.csb_platform_path = 1);
    REFUSE(attached.csb_teamid = "t");
    REFUSE(attached.csb_entitlements = &x);
    REFUSE(attached.csb_entitlements_blob = &x);
    REFUSE(attached.csb_der_entitlements_blob = &x);
    REFUSE(attached.csb_reconstituted = 1);
    REFUSE(attached.csb_base_offset = 4096);
    REFUSE(attached.csb_start_offset = 4096);
    REFUSE(attached.csb_mem_kaddr = NULL);
    REFUSE(attached.csb_mem_size = 107);
    REFUSE(truncate_signature());
    REFUSE(attached.csb_cd = (void *)(im.signature + 24));
    REFUSE(put(im.signature + 8, 2)); // a second slot could hold claims
    REFUSE(im.mount.mnt_flag &= ~MNT_RDONLY);
    REFUSE(im.vnode.writers = 1);
}

static void reset_cache(void) { cs_blob_generation_count += 2; }
static void mark_only(void) { info.ui_flags |= UI_CSBLOBINVALID; }

static void invalidation(void)
{
    // XNU's own functions, which for this blob never reach the AMFI callback.
    notices = 0;
    REFUSE(csvnode_invalidate_flags(&im.vnode));
    REFUSE(csblob_invalidate_flags(&attached));
    CHECK(notices == 2);
    REFUSE(reset_cache());
    REFUSE(info.cs_add_gen = 0);     // failed ubc_cs_blob_revalidate
    REFUSE(mark_only());             // between the mark and clearing CS_VALID
    REFUSE(on_lock = mark_only);     // while a query waits for the lock
}

static struct vnode *second;
static void exec_other(void) { self.p_textvp = second; }
static void reclaim(void) { im.vnode.v_ubcinfo = NULL; }

static void races(void)
{
    REFUSE(second = &other.vnode; on_lock = exec_other; other.vnode = im.vnode);
    REFUSE(second = NULL; on_lock = exec_other);
    REFUSE(on_lock = reclaim);
}

#define PANICS(call) do { volatile int hit = 1; \
    if (!setjmp(panicked)) { (void)(call); hit = 0; } CHECK(hit); } while (0)

static void objects(void)
{
    int x;
    CS_GenericBlob store, *xml = &store;
    const CS_GenericBlob *der = &store;
    run();
    // An admitted blob has no object, so XNU stops before the callbacks.
    CHECK(!csblob_os_entitlements_get(&attached));
    CHECK(!csblob_entitlements_dictionary_copy(&attached));
    CHECK(!sf_entitlements_as_dictionary(NULL));
    CHECK(!sf_entitlements_get_xml(NULL, &xml) && !xml);
    CHECK(!sf_entitlements_get_transmuted(NULL, &der) && !der);
    sf_entitlements_invalidate(NULL);
    struct cs_blob bad = attached;
    bad.csb_entitlements = &x;
    PANICS(csblob_entitlements_dictionary_copy(&bad));
    PANICS(sf_entitlements_get_xml(&x, &xml));
    PANICS(sf_entitlements_get_transmuted(&x, &der));
    // Another policy's object: refused, then cleaned up as ubc_cs_blob_add does.
    CHECK(sf_adjust_no_claims(&x, &bad, NULL) != KERN_SUCCESS);
    released = notices = 0;
    cs_blob_cleanup(&bad);
    CHECK(released == 1 && notices == 1 && !bad.csb_entitlements && !bad.csb_mem_kaddr);
    finish();
}

int main(void)
{
    arguments();
    provenance();
    process();
    blob();
    invalidation();
    races();
    objects();
    printf("PASS %d query checks\n", checks);
}
