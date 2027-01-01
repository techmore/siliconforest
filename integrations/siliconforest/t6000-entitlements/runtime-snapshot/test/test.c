// SPDX-License-Identifier: MIT
// Runs the real policy, context callback and snapshot backend against a fake
// vnode. add_blob follows the order of calls in the patched ubc_cs_blob_add.
#include <xnu.h>
#include <stdio.h>
#include "../../claims/claims.c"
#include "../../runtime-policy/policy.inc"
#include "../../runtime-context/context.inc"
#include "../sf_snapshot.inc"

static _Atomic int checks;
#define CHECK(x) do { checks++; if (!(x)) { \
    fprintf(stderr, "FAIL %s:%d: %s\n", __func__, __LINE__, #x); exit(1); } } while (0)

static uint8_t pin_store[3][32];
struct sf_authenticated_list sf_snapshot_pins;
unsigned int mac_proc_enforce, mac_vnode_enforce;
static int sys_enforce, proc_enforce;
static _Atomic int live_allocs, reads;

enum fault { NO_FAULT, IO_ERROR, SHORT_READ, REMOUNT, WRITER, RECYCLE, CHANGE_COPY,
    MAC_OFF, NO_MEMORY };
static enum fault fault;
static int fault_at; // read number
static struct cs_blob *fault_blob;

int cs_system_enforcement(void) { return sys_enforce; }
int cs_process_global_enforcement(void) { return proc_enforce; }
void *kalloc_data(size_t n, int f)
{
    (void)f;
    if (fault == NO_MEMORY) return NULL;
    live_allocs++;
    return malloc(n);
}
void kfree_data(void *p, size_t n) { (void)n; live_allocs--; free(p); }
int vnode_size(struct vnode *vp, off_t *out, void *c) { (void)c; *out = vp->size; return 0; }
int vn_rdwr(int rw, struct vnode *vp, caddr_t buf, int n, off_t off, int seg,
    int io, void *cred, int *resid, void *proc)
{
    (void)seg; (void)io; (void)cred; (void)proc;
    CHECK(rw == UIO_READ && off >= 0 && off + n <= vp->size);
    memcpy(buf, vp->data + off, (size_t)n);
    *resid = 0;
    if (reads++ == fault_at) switch (fault) {
    case IO_ERROR: return EIO;
    case SHORT_READ: *resid = 1; break;
    case REMOUNT: vp->v_mount->mnt_flag &= ~MNT_RDONLY; break;
    case WRITER: vp->writers++; break;
    case RECYCLE: vp->vid++; break;
    case CHANGE_COPY: // in the file too, so comparing the two cannot reveal it
        ((uint8_t *)fault_blob->csb_mem_kaddr)[60]++;
        vp->data[vp->size - (off_t)fault_blob->csb_mem_size + 60]++;
        break;
    case MAC_OFF: mac_vnode_enforce = 0; break;
    default: break;
    }
    return 0;
}

static void put(uint8_t *p, uint32_t v)
{
    p[0] = v >> 24; p[1] = v >> 16; p[2] = v >> 8; p[3] = v;
}

struct image {
    struct mount mount;
    struct vnode vnode;
    struct cs_blob blob;
    uint8_t *signature;
    uint32_t limit, size;
};

static void wrap(struct image *m, uint8_t *file, uint32_t limit, uint32_t size)
{
    uint8_t full[32];
    *m = (struct image){ .limit = limit, .size = size };
    m->mount.mnt_flag = MNT_RDONLY | MNT_ROOTFS;
    m->vnode = (struct vnode){ .v_mount = &m->mount, .vid = 7, .regular = 1,
        .data = file, .size = size };
    m->signature = malloc(size - limit);
    memcpy(m->signature, file + limit, size - limit);
    SHA256(m->signature + 20, size - limit - 20, full);
    static int ro, type;
    m->blob = (struct cs_blob){ .csb_vnode = &m->vnode, .csb_ro_addr = &ro,
        .csb_cpu_type = CPU_TYPE_ARM64,
        .csb_flags = CS_VALID | CS_ADHOC | CS_LINKER_SIGNED,
        .csb_end_offset = (limit + 4095) & ~4095U, .csb_mem_size = size - limit,
        .csb_mem_kaddr = m->signature, .csb_hashtype = &type,
        .csb_hash_pageshift = 12, .csb_cd = (void *)(m->signature + 20) };
    memcpy(m->blob.csb_cdhash, full, 20);
}

static const char *real_path;

static void fresh(struct image *m)
{
    uint32_t limit = 2*4096 + 1234, pages = 3, hashes = 96;
    uint32_t size = limit + 20 + hashes + pages*32;
    uint8_t *f;
    if (real_path) { // a real linker-signed image, found through its signature
        FILE *in = fopen(real_path, "rb");
        CHECK(in && !fseek(in, 0, SEEK_END));
        size = (uint32_t)ftell(in);
        rewind(in);
        f = malloc(size);
        CHECK(fread(f, 1, size, in) == size);
        fclose(in);
        uint32_t off = 32, count, cmd[4];
        limit = 0;
        memcpy(&count, f + 16, 4);
        while (count--) {
            memcpy(cmd, f + off, 16);
            if (cmd[0] == 0x1d) limit = cmd[2];
            off += cmd[1];
        }
        CHECK(limit && limit < size);
    } else {
        f = calloc(1, size);
        for (uint32_t i = 0; i < limit; i++) f[i] = (uint8_t)(i * 31 + i / 4096);
        uint8_t *s = f + limit, *cd = s + 20;
        put(s, 0xfade0cc0); put(s+4, size-limit); put(s+8, 1); put(s+16, 20);
        put(cd, 0xfade0c02); put(cd+4, size-limit-20); put(cd+8, 0x20400);
        put(cd+12, 0x20002); put(cd+16, hashes); put(cd+20, 88);
        put(cd+28, pages); put(cd+32, limit);
        cd[36] = 32; cd[37] = 2; cd[39] = 12;
        memcpy(cd+88, "launchd", 8);
        for (uint32_t i = 0; i < pages; i++)
            SHA256(f + i*4096, MIN(limit - i*4096, 4096), cd + hashes + i*32);
    }
    wrap(m, f, limit, size);
    memset(pin_store, 0x11, sizeof pin_store);
    SHA256(m->signature + 20, size - limit - 20, pin_store[1]);
    sf_snapshot_pins = (struct sf_authenticated_list){ (const uint8_t (*)[32])pin_store, 3 };
    mac_proc_enforce = mac_vnode_enforce = 1;
    sys_enforce = proc_enforce = 1;
    fault = NO_FAULT;
    reads = 0;
    fault_blob = &m->blob;
}

static void drop(struct image *m)
{
    CHECK(!live_allocs && !sf_receipts);
    free(m->vnode.data);
    free(m->signature);
}

enum { HOOK = 1, OTHER_DENIES = 2, FLAGS_CHANGE = 4, SIGNER_CHANGE = 8, NO_COMPLETE = 16,
    SECOND_HOOK = 32 };
static void (*between)(struct image *); // after the MAC check, before the callback

static int hook(struct image *m, unsigned *flags, unsigned *signer)
{
    return sf_check_signature(&m->vnode, NULL, CPU_TYPE_ARM64, &m->blob, flags, signer,
        0, 1, NULL, NULL);
}

static int add_blob(struct image *m, int how)
{
    struct sf_mac_receipt receipt = {0};
    unsigned flags = m->blob.csb_flags, signer = m->blob.csb_signer_type;
    int error = 0;
    sf_mac_receipt_begin(&receipt, &m->vnode, &m->blob);
    if (how & HOOK) error = hook(m, &flags, &signer);
    if (how & SECOND_HOOK) error = hook(m, &flags, &signer);
    if (how & OTHER_DENIES) error = EACCES;
    if (how & FLAGS_CHANGE) flags ^= 0x100;
    if (how & SIGNER_CHANGE) signer ^= 1;
    if (!(how & NO_COMPLETE)) sf_mac_receipt_complete(&receipt, error, flags, signer);
    if (!error) {
        if (between) between(m);
        if (sf_adjust_no_claims(NULL, &m->blob, NULL) != KERN_SUCCESS) error = EPERM;
        // Single use. A second query on the same receipt must fail.
        else CHECK(!sf_trusted_snapshot(&m->blob, true));
    }
    sf_mac_receipt_end(&receipt);
    CHECK(receipt.state == SF_RECEIPT_NONE);
    return error;
}

#define DENY(setup) do { struct image m; fresh(&m); setup; \
    CHECK(add_blob(&m, HOOK) != 0); between = NULL; drop(&m); } while (0)
#define DENY_HOW(how) do { struct image m; fresh(&m); \
    CHECK(add_blob(&m, (how)) != 0); drop(&m); } while (0)

static void accepts(void)
{
    struct image m;
    fresh(&m);
    CHECK(add_blob(&m, HOOK) == 0);
    int pages = (int)((m.limit + 4095) / 4096 + (m.size - m.limit + 4095) / 4096);
    CHECK(reads == 2 * pages); // the whole file, at the hook and at the callback
    CHECK(add_blob(&m, HOOK) == 0);
    drop(&m);
}

static void mac_completion(void)
{
    struct image m;
    DENY_HOW(0);                     // success with no veto run, like no registration
    DENY_HOW(HOOK | OTHER_DENIES);
    DENY_HOW(HOOK | FLAGS_CHANGE);
    DENY_HOW(HOOK | SIGNER_CHANGE);
    DENY_HOW(HOOK | NO_COMPLETE);
    DENY_HOW(HOOK | SECOND_HOOK);
    DENY(mac_vnode_enforce = 0);
    DENY(mac_proc_enforce = 0);
    DENY(sys_enforce = 0);
    DENY(proc_enforce = 0);
    fresh(&m);                       // no receipt at all
    unsigned flags = m.blob.csb_flags, signer = 0;
    CHECK(hook(&m, &flags, &signer) == 0);
    CHECK(!sf_context_identity_verified(&m.blob));
    CHECK(!sf_trusted_snapshot(NULL, false));
    struct sf_mac_receipt r = {0};   // a denied MAC result reaching the callback
    sf_mac_receipt_begin(&r, &m.vnode, &m.blob);
    CHECK(hook(&m, &flags, &signer) == 0);
    sf_mac_receipt_complete(&r, EPERM, flags, signer);
    CHECK(!sf_context_identity_verified(&m.blob));
    sf_mac_receipt_end(&r);
    sf_mac_receipt_begin(&r, &m.vnode, &m.blob); // completion alone, no hook
    sf_mac_receipt_complete(&r, 0, flags, signer);
    CHECK(r.state == SF_RECEIPT_DEAD);
    sf_mac_receipt_end(&r);
    drop(&m);
}

static void trust(void)
{
    DENY(sf_snapshot_pins.count = 0);
    DENY((sf_snapshot_pins = (struct sf_authenticated_list){ NULL, 0 }));
    DENY(sf_snapshot_pins.count = 257);
    DENY(pin_store[1][31] ^= 1);     // same 20-byte cdhash, different digest
    struct image m;
    fresh(&m);
    pin_store[1][0] ^= 1;
    CHECK(add_blob(&m, HOOK) != 0 && reads == 0);
    drop(&m);
}

static void file_contents(void)
{
    struct image m;
    fresh(&m);
    uint32_t size = m.size, limit = m.limit;
    drop(&m);
    uint32_t step = real_path ? size / 97 : 1;
    for (uint32_t i = 0; i < size; i += step) DENY(m.vnode.data[i] ^= 0x10);
    DENY(m.vnode.data[limit - 1] ^= 1);
    DENY(m.vnode.data[size - 1] ^= 1);
    DENY(m.vnode.size -= 1);
    DENY(m.vnode.size += 1);
    DENY(m.blob.csb_end_offset += 4096);
    DENY(m.blob.csb_base_offset = 4096);
    DENY(m.blob.csb_reconstituted = 1);
}

static void vnode_state(void)
{
    DENY(m.mount.mnt_flag &= ~MNT_RDONLY);
    DENY(m.mount.mnt_flag &= ~MNT_ROOTFS);
    DENY(m.mount.mnt_flag |= MNT_UNION);
    DENY(m.vnode.writers = 1);
    DENY(m.vnode.regular = 0);
    DENY(m.vnode.v_mount = NULL);
}

static void faults(void)
{
    struct image m;
    fresh(&m);
    CHECK(add_blob(&m, HOOK) == 0);
    int total = reads;
    drop(&m);
    int step = real_path ? total / 13 : 1;
    for (int f = IO_ERROR; f <= MAC_OFF; f++)
        for (int at = 0; at < total; at += step) {
            DENY(fault = (enum fault)f; fault_at = at);
            CHECK(reads > at);
        }
    DENY(fault = NO_MEMORY);
    // The backend itself must notice, before the policy compares the copy again.
    fresh(&m);
    fault = CHANGE_COPY;
    fault_at = 0;
    CHECK(!sf_trusted_snapshot(&m.blob, false) && reads == total / 2);
    drop(&m);
}

static struct image other;
static void edit_file(struct image *m) { m->vnode.data[5]++; }
static void recycle(struct image *m) { m->vnode.vid++; }
static void mac_off(struct image *m) { (void)m; mac_vnode_enforce = 0; }
static void remount(struct image *m) { m->mount.mnt_flag &= ~MNT_RDONLY; }
static void swap_vnode(struct image *m)
{
    // Identical bytes and vid on a different vnode still have no receipt.
    other = *m;
    other.vnode.v_mount = &other.mount;
    m->blob.csb_vnode = &other.vnode;
}
static void swap_signature(struct image *m)
{
    uint8_t *copy = malloc(m->size - m->limit);
    memcpy(copy, m->signature, m->size - m->limit);
    free(m->signature);
    m->signature = copy;
    m->blob.csb_mem_kaddr = copy;
    m->blob.csb_cd = (void *)(copy + 20);
}
static void swap_ro(struct image *m) { m->blob.csb_ro_addr = m; }
static void *query(void *b) { return (void *)(uintptr_t)sf_context_identity_verified(b); }
static void other_thread(struct image *m)
{
    pthread_t t;
    void *ok = (void *)1;
    CHECK(!pthread_create(&t, NULL, query, &m->blob) && !pthread_join(t, &ok));
    CHECK(!ok);
}
static void other_directory(struct image *m)
{
    /* A second pinned directory for the same file, swapped in place between
     * the MAC check and the callback. Only the receipt digest can tell. */
    uint32_t n = m->size - m->limit;
    uint8_t *cd = m->signature + 20;
    cd[88] ^= 1;
    memcpy(m->vnode.data + m->limit, m->signature, n);
    SHA256(cd, n - 20, pin_store[2]);
    memcpy(m->blob.csb_cdhash, pin_store[2], 20);
}

static void binding(void)
{
    void (*bad[])(struct image *) = { edit_file, recycle, mac_off, remount, swap_vnode,
        swap_signature, swap_ro, other_directory };
    for (size_t i = 0; i < sizeof bad / sizeof *bad; i++) DENY(between = bad[i]);
    struct image m, n;
    fresh(&m);                       // another thread cannot borrow the receipt
    between = other_thread;
    CHECK(add_blob(&m, HOOK) == 0);
    between = NULL;
    drop(&m);

    fresh(&m);                       // nested calls keep their receipts apart
    fresh(&n);
    unsigned flags = m.blob.csb_flags, signer = 0;
    struct sf_mac_receipt a = {0}, b = {0};
    sf_mac_receipt_begin(&a, &m.vnode, &m.blob);
    CHECK(hook(&m, &flags, &signer) == 0);
    sf_mac_receipt_begin(&b, &n.vnode, &n.blob);
    sf_mac_receipt_complete(&a, 0, flags, signer);
    CHECK(!sf_context_identity_verified(&n.blob));
    sf_mac_receipt_end(&a);          // not the list head
    CHECK(sf_receipts == &b && !b.next);
    CHECK(!sf_context_identity_verified(&m.blob));
    sf_mac_receipt_end(&b);
    sf_mac_receipt_end(&b);
    drop(&m);
    drop(&n);
}

static void *worker(void *arg)
{
    for (int i = 0; i < 200; i++) if (add_blob(arg, HOOK)) return arg;
    return NULL;
}

static void threads(void)
{
    enum { N = 4 };
    struct image m[N];
    pthread_t t[N];
    for (int i = 0; i < N; i++) fresh(&m[i]);
    for (int i = 0; i < N; i++) CHECK(!pthread_create(&t[i], NULL, worker, &m[i]));
    for (int i = 0; i < N; i++) {
        void *bad;
        CHECK(!pthread_join(t[i], &bad) && !bad);
    }
    for (int i = 0; i < N; i++) drop(&m[i]);
}

int main(int argc, char **argv)
{
    if (argc > 1) real_path = argv[1];
    accepts();
    mac_completion();
    trust();
    file_contents();
    vnode_state();
    faults();
    binding();
    if (!real_path) threads();
    printf("PASS %d checks on %s\n", checks, real_path ? real_path : "a synthetic image");
}
