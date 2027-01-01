/* SPDX-License-Identifier: MIT */
/* A fake ANS at register level, under Aura's real nvme.c, rtkit.c, asc.c, sart.c and pmgr.c.
 * It can withhold each stop acknowledgement and refuse, ignore or lose the reset. After the
 * handoff it does the DMA that nothing has ended yet.
 * usage: ans CHIP DOMAIN START_FAULT STOP_FAULTS RESET */
#include <stdarg.h>
#include <sys/mman.h>
#include "host.h"
#include "adt.h"
#include "asc.h"
#include "dart.h"
#include "iova.h"
#include "nvme.h"
#include "pcie.h"
#include "pmgr.h"
#undef free
#undef printf

/* J314s restore trees, behind the 0x200000000 bus offset. test_shutdown.py checks them. */
#define ASC  0x38f400000ull
#define NVME 0x393cc0000ull
#define SART 0x393c50000ull
#define PMGR 0x28e080000ull
#define PAGE 4096

enum { START_OK, NO_HELLO, BAD_BOOT_STATUS, NEVER_READY, LOST_CREATE };
enum { NO_DELETE_SQ = 1, NO_DELETE_CQ = 2, NO_SHST = 4, NO_DISABLE = 8, NO_AP_ACK = 16,
       NO_SLEEP_ACK = 32, CRASH = 64, LOST_READ = 128 };
enum { RESETS, GATED, NO_DOMAIN, OTHER_DOMAIN, OTHER_ONLY, RUN_STUCK, NO_EFFECT };

u32 chip_id;
void *adt;
u64 ram_base = 1ull << 40, mem_size_actual = 32ull << 30;
static u64 now;
static u32 start_fault, stop_faults, mode;

static void require(bool ok, const char *what)
{
    if (!ok) {
        fprintf(stderr, "fake ANS: %s\n", what);
        abort();
    }
}

u64 get_ticks(void) { return now; }
void udelay(u32 us) { now += us; }
bool timeout_expired(u64 timeout) { return (now += 1000) > timeout; }

/* Memory at the J314s DRAM base: SART and RTKit messages cannot hold a Linux heap address. */
static struct { u8 *p; size_t size; bool live; } blocks[256];
static u32 nblocks;
static u8 *arena;

void *fake_memalign(size_t align, size_t size)
{
    require(align <= SZ_16K && size && nblocks < 256, "allocation");
    size = ALIGN_UP(size, (size_t)SZ_16K);
    if (!arena)
        arena = (u8 *)ram_base;
    void *p = mmap(arena, size, PROT_READ | PROT_WRITE,
                   MAP_PRIVATE | MAP_ANONYMOUS | MAP_FIXED_NOREPLACE, -1, 0);
    require(p == arena, "arena");
    blocks[nblocks].p = p, blocks[nblocks].size = size, blocks[nblocks++].live = true;
    arena += size;
    return p;
}

void fake_free(void *p)
{
    if ((u64)p < ram_base || (u64)p >= (u64)arena) {
        free(p);
        return;
    }
    for (u32 i = 0; i < nblocks; i++)
        if (blocks[i].p == p) {
            require(blocks[i].live, "double free");
            blocks[i].live = false;
            require(!mprotect(p, blocks[i].size, PROT_NONE), "mprotect"); /* so the driver faults */
            return;
        }
    require(false, "bad free");
}

static u32 live(void)
{
    u32 n = 0;
    for (u32 i = 0; i < nblocks; i++)
        n += blocks[i].live;
    return n;
}

/* Late DMA. Returns whether it hit memory the driver had given back. */
static u32 late_hits, late_writes;
static void late_write(u64 at, size_t n)
{
    for (u32 i = 0; i < nblocks; i++)
        if (at >= (u64)blocks[i].p && at + n <= (u64)blocks[i].p + blocks[i].size) {
            late_writes++;
            if (blocks[i].live)
                memset((void *)at, 0xd1, n);
            else
                late_hits++;
            return;
        }
    require(false, "late DMA outside every allocation");
}

/* Registers, and a digest of every access. Addresses of buffers differ between builds. */
static u32 nvme[0x60010 / 4], sart[0x100 / 4], cpu_control, domain[2] = {0xff, 0xff};
static u64 digest[2] = {0xcbf29ce484222325, 0xcbf29ce484222325};
static u32 accesses[2];
#define REG(a) nvme[(a) / 4]
static u64 reg64(u32 a) { return REG(a) | (u64)REG(a + 4) << 32; }

static void trace(bool write, u64 a, u64 v)
{
    bool control = a == ASC + 0x44 || a == NVME + 0x14 || (a >= PMGR && a < PMGR + 0x80000);
    u64 words[] = {write, a, write && control ? v : 0};
    accesses[write]++;
    for (u32 all = 0; all < 1 + (u32)write; all++) /* [0] everything, [1] writes only */
        for (u32 i = 0; i < 24; i++)
            digest[all] = (digest[all] ^ ((u8 *)words)[i]) * 0x100000001b3;
}

/* Firmware */
static struct asc_message box[32];
static u32 head, tail;
static u64 a2i, syslog_at;
static bool wedged;
static u32 resets, resets_while_running;

static void say(u32 ep, u64 type, u64 payload)
{
    require(tail - head < 32, "mailbox overrun");
    box[tail++ % 32] = (struct asc_message){type << 52 | payload, ep};
}

static void hear(u64 m, u32 ep)
{
    u32 type = (m >> 52) & 0xff, state = m & 0xffff;
    if (!(cpu_control & 0x10) || wedged)
        return;
    if (ep == 2 && type == 1)
        syslog_at = m & GENMASK(41, 0);
    if (ep)
        return;
    if (type == 6 && state == 0x220 && start_fault != NO_HELLO)
        say(0, 1, 12 << 16 | 11);
    else if (type == 2)
        say(0, 8, BIT(51) | 0x17); /* management, crashlog, syslog, ioreport */
    else if (type == 5) {
        u32 started = (m >> 32) & 0xff;
        say(started, 1, 4ull << 44); /* a 16 KiB buffer */
        if (started == 4)
            say(0, 7, 0x20);
    } else if (type == 0xb && !(state == 0x10 && (stop_faults & NO_AP_ACK)))
        say(0, 0xb, state);
    else if (type == 6 && state == 1) {
        if (stop_faults & CRASH)
            say(1, 1, 4ull << 44);
        else if (!(stop_faults & NO_SLEEP_ACK))
            say(0, 7, 1);
    }
}

/* NVMe, admin queue first. A lost command stays with the controller. */
static u32 phase[2], cq_tail[2];
static u64 io_cmds, io_cqes, lost_page;
static bool lost[2];
static bool shutting_down;

static bool enabled(void) { return REG(0x14) & 1; }
static bool ready(void)
{
    if (enabled())
        return start_fault != NEVER_READY;
    return shutting_down && (stop_faults & NO_DISABLE);
}

static u64 next_cqe(u32 io) { return (io ? io_cqes : reg64(0x30)) + 16 * cq_tail[io]; }

static void execute(u32 io, u32 tag)
{
    u32 *cmd = (u32 *)((io ? io_cmds : reg64(0x28)) + tag * 64ull);
    u32 op = cmd[0] & 0xff;
    u64 prp1 = cmd[6] | (u64)cmd[7] << 32;

    require(enabled() && !lost[io], "command while disabled or after a lost one");
    if (!io && op == 5)
        io_cqes = prp1, phase[1] = 1, cq_tail[1] = 0;
    if (!io && op == 1)
        io_cmds = prp1;
    if (io)
        require(op == 2 && !cmd[12], "only single-block reads are expected");
    if (io ? stop_faults & LOST_READ : (op == 5 && start_fault == LOST_CREATE) ||
                                       (op == 0 && (stop_faults & NO_DELETE_SQ)) ||
                                       (op == 4 && (stop_faults & NO_DELETE_CQ))) {
        lost[io] = true;
        if (io)
            lost_page = prp1;
        return;
    }
    if (io)
        memset((void *)prp1, cmd[10], PAGE);
    u32 *cqe = (u32 *)next_cqe(io);
    cqe[3] = tag | phase[io] << 16;
    if (++cq_tail[io] == 64)
        cq_tail[io] = 0, phase[io] ^= 1;
}

static void reset_ans(void)
{
    resets++;
    if (cpu_control & 0x10)
        wedged = true, resets_while_running++; /* nvme.c: such an ANS never says HELLO */
    memset(nvme, 0, sizeof nvme);
    cpu_control = 0, head = tail = 0, lost[0] = lost[1] = false;
}

/* What the controller and the firmware still do once the driver has let go. */
static void late_dma(void)
{
    for (u32 io = 0; io < 2; io++)
        if (lost[io] && ready()) {
            if (io)
                late_write(lost_page, PAGE);
            late_write(next_cqe(io), 16);
        }
    for (u32 i = 0; (cpu_control & 0x10) && syslog_at && i < 16; i++)
        if (sart[i] >> 24 && (u64)sart[16 + i] << 12 == syslog_at)
            late_write(syslog_at, 64);
}

static u32 psreg(u64 a)
{
    require(a == PMGR || a == PMGR + 0x3b8 || a == PMGR + 0x3c8, "unexpected power register");
    return a == PMGR ? 2 : a == PMGR + 0x3c8;
}

u32 read32(u64 a)
{
    trace(false, a, 0);
    if (a == ASC + 0x44)
        return cpu_control;
    if (a == ASC + 0x8110)
        return 0;
    if (a == ASC + 0x8114)
        return head == tail ? BIT(17) : 0;
    if (a >= SART && a < SART + 0x80)
        return sart[(a - SART) / 4];
    if (a >= PMGR && a < PMGR + 0x80000)
        return psreg(a) == 2 ? 0xff : domain[psreg(a)];
    a -= NVME;
    require(a < sizeof nvme, "unexpected register read");
    if (a == 0x1300)
        return start_fault == BAD_BOOT_STATUS ? 0 : 0xde71ce55;
    if (a == 0x1c)
        return ready() | ((REG(0x14) >> 14 & 3) && !(stop_faults & NO_SHST) ? 2 << 2 : 0);
    return a == 0x28120 ? 0 : REG(a);
}

void write32(u64 a, u32 v)
{
    trace(true, a, v);
    if (a == ASC + 0x44) {
        cpu_control = mode == RUN_STUCK ? v | (cpu_control & 0x10) : v;
    } else if (a >= SART && a < SART + 0x80) {
        sart[(a - SART) / 4] = v;
    } else if (a >= PMGR && a < PMGR + 0x80000) {
        u32 i = psreg(a);
        require(i < 2, "write to an unrelated power domain");
        bool pulse = (v & ~domain[i]) >> 31;
        domain[i] = v;
        if (pulse && !i && mode != NO_EFFECT)
            reset_ans();
    } else {
        a -= NVME;
        require(a < sizeof nvme, "unexpected register write");
        if (a == 0x14 && (v & 1) && !enabled())
            phase[0] = 1, cq_tail[0] = 0, lost[0] = lost[1] = false;
        REG(a) = v;
        if (a == 0x2490c || a == 0x24910)
            execute(a == 0x24910, v);
    }
}

u64 read64(u64 a)
{
    trace(false, a, 0);
    require(head != tail && (a == ASC + 0x8830 || a == ASC + 0x8838), "unexpected 64-bit read");
    return a == ASC + 0x8830 ? box[head % 32].msg0 : box[head++ % 32].msg1;
}

void write64(u64 a, u64 v)
{
    trace(true, a, 0);
    require(a == ASC + 0x8800 || a == ASC + 0x8808, "unexpected 64-bit write");
    if (a == ASC + 0x8800)
        a2i = v;
    else
        hear(a2i, v);
}

/* The few device tree answers the drivers ask for. */
enum { ARM_IO = 1, ANS, NUB, SART_NODE, PMGR_NODE };
static u8 devices[3][48]; /* struct pmgr_device, private to pmgr.c */
static u32 ndevices = 1;

static void add_domain(const char *name, u32 offset)
{
    u8 *d = devices[ndevices];
    d[10] = offset >> 3;
    d[26] = ++ndevices;
    strcpy((char *)d + 32, name);
}

int adt_path_offset(const void *t, const char *p)
{
    (void)t;
    return !strcmp(p, "/arm-io") ? ARM_IO : !strcmp(p, "/arm-io/ans") ? ANS :
           !strcmp(p, "/arm-io/sart-ans") ? SART_NODE : !strcmp(p, "/arm-io/pmgr") ? PMGR_NODE : -1;
}
int adt_path_offset_trace(const void *t, const char *p, int *o) { return o[0] = adt_path_offset(t, p); }
int adt_first_child_offset(const void *t, int n) { return (void)t, n == ANS ? NUB : -1; }
bool adt_is_compatible(const void *t, int n, const char *s) { return (void)t, (void)n, (void)s, false; }
const void *adt_getprop(const void *t, int n, const char *s, u32 *len)
{
    static const u32 version = 2, gate = 481, ps_regs[3];
    const struct { int node; const char *name; const void *p; u32 len; } all[] = {
        {ANS, "clock-gates", &gate, 4}, {SART_NODE, "sart-version", &version, 4},
        {PMGR_NODE, "ps-regs", ps_regs, 12}, {PMGR_NODE, "devices", devices, ndevices * 48}};
    (void)t;
    for (u32 i = 0; i < ARRAY_SIZE(all); i++)
        if (all[i].node == n && !strcmp(all[i].name, s)) {
            if (len)
                *len = all[i].len;
            return all[i].p;
        }
    return NULL;
}
const struct adt_property *adt_get_property(const void *t, int n, const char *s)
{
    require(!adt_getprop(t, n, s, NULL), "property header");
    return NULL;
}
int adt_getprop_copy(const void *t, int n, const char *s, void *out, size_t size)
{
    u32 len;
    const void *p = adt_getprop(t, n, s, &len);
    if (!p || len != size)
        return -1;
    memcpy(out, p, size);
    return size;
}
int adt_get_reg(const void *t, int *path, const char *p, int idx, u64 *addr, u64 *size)
{
    (void)t, (void)p;
    require(idx == (path[0] == ANS && size ? 3 : 0), "unexpected register window");
    *addr = path[0] == SART_NODE ? SART : path[0] == PMGR_NODE ? PMGR : size ? NVME : ASC;
    if (size)
        *size = sizeof nvme;
    return 0;
}

/* Linked but not reachable on a controller of the M1 type without a DART. */
#define UNUSED_HERE(...) __VA_ARGS__ { require(false, __func__); __builtin_unreachable(); }
UNUSED_HERE(int pcie_ans_power_on(void))
UNUSED_HERE(int pcie_ans_power_off(void))
UNUSED_HERE(bool dart_has_failed(dart_dev_t *d))
UNUSED_HERE(int dart_map(dart_dev_t *d, uintptr_t a, void *b, size_t n))
UNUSED_HERE(bool dart_unmap_checked(dart_dev_t *d, uintptr_t a, size_t n))
UNUSED_HERE(void *dart_translate_range(dart_dev_t *d, uintptr_t a, size_t n))
UNUSED_HERE(void *dart_translate_silent(dart_dev_t *d, uintptr_t a))
UNUSED_HERE(u64 dart_iova_mask(dart_dev_t *d))
UNUSED_HERE(u64 iova_alloc(iova_domain_t *i, size_t n))
UNUSED_HERE(void iova_free(iova_domain_t *i, u64 a, size_t n))
UNUSED_HERE(int adt_get_child_count(const void *t, int n))
UNUSED_HERE(int adt_next_sibling_offset(const void *t, int n))
UNUSED_HERE(const char *adt_get_name(const void *t, int n))

int main(int argc, char **argv)
{
    require(argc == 6, "arguments");
    chip_id = strtoul(argv[1], NULL, 16);
    start_fault = atoi(argv[3]);
    u32 faults = atoi(argv[4]);
    mode = atoi(argv[5]);
    strcpy((char *)devices[0] + 32, "SIO");
    devices[0][26] = 1;
    if (mode == OTHER_DOMAIN || mode == OTHER_ONLY)
        add_domain("ANS", 0x3c8);
    if (mode != NO_DOMAIN && mode != OTHER_ONLY)
        add_domain(argv[2], 0x3b8);
    require(!pmgr_init(), "pmgr_init");
    if (mode == GATED || mode == OTHER_DOMAIN)
        domain[0] = 0x0f; /* asked on, not on */
    if (start_fault == NO_HELLO)
        stop_faults = faults;

    static u8 page[PAGE] __attribute__((aligned(PAGE)));
    bool started = nvme_init(), read = false;
    if (started) {
        u8 *buffer = faults & LOST_READ ? fake_memalign(PAGE, PAGE) : page;
        stop_faults = faults; /* a lost read keeps its buffer, as the Rust reader does */
        read = nvme_read(1, 7, buffer) && buffer[PAGE - 1] == 7;
    }
    u32 owned = live();
    shutting_down = true;
    bool first = nvme_shutdown();
    u32 kept = live();
    bool again = nvme_shutdown(); /* main.c asks once more right before the jump */
    u64 all = digest[0], writes = digest[1];
    u32 reads = accesses[0];
    late_dma();

    /* The next owner: a fresh start, if this one may be followed. */
    shutting_down = false, start_fault = START_OK, stop_faults = 0;
    if (mode == GATED || mode == OTHER_DOMAIN)
        domain[0] = 0xff;
    bool next = nvme_init() && nvme_read(1, 9, page) && page[0] == 9;
    printf("{\"started\":%d,\"read\":%d,\"shutdown\":%d,\"again\":%d,\"owned\":%u,\"kept\":%u,"
           "\"resets\":%u,\"resets_while_running\":%u,\"late_writes\":%u,\"late_hits\":%u,"
           "\"next\":%d,\"reads\":%u,\"all\":\"%016lx\",\"writes\":\"%016lx\"}\n",
           started, read, first, again, owned, kept, resets, resets_while_running, late_writes,
           late_hits, next, reads, all, writes);
    return 0;
}
