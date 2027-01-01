/* SPDX-License-Identifier: MIT */
/* A fake ANS controller in host memory. It executes the commands the pinned
 * nvme.c really queues. One chosen I/O command can time out and keep its
 * destination pages, which fake_late_dma() then writes. */
#include "host.h"
#include "asc.h"
#include "nvme.h"
#include "pmgr.h"
#include "rtkit.h"
#include "sart.h"

#define BASE 0x393cc0000ull /* reg[3] of /arm-io/ans behind the 0x200000000 bus offset */
#define PAGE 4096
enum { COMPLETE, TIMEOUT, STATUS_ERROR, WRONG_TAG };

u32 chip_id = 0x6000;
void *adt;
static u32 regs[0x60010 / 4];
static u64 now;
static u32 fail_at, fail_mode, commands, phase[2], tail[2];
static u64 pages[256];
static u32 held;
static u64 io_cmds, io_cqes;

#define REG(a) regs[(a) / 4]
static u64 reg64(u32 a) { return REG(a) | (u64)REG(a + 4) << 32; }
static void require(bool ok, const char *what)
{
    if (!ok) {
        fprintf(stderr, "fake controller: %s\n", what);
        abort();
    }
}

static void execute(bool admin, u32 tag)
{
    u32 *cmd = (u32 *)((admin ? reg64(0x28) : io_cmds) + tag * 64ull);
    u32 *tcb = (u32 *)(reg64(admin ? 0x28108 : 0x28110) + tag * 128ull);
    u32 *cqes = (u32 *)(admin ? reg64(0x30) : io_cqes);
    u64 prp1 = cmd[6] | (u64)cmd[7] << 32, prp2 = cmd[8] | (u64)cmd[9] << 32;
    u32 mode = COMPLETE, count = 0;
    u64 dma[256];

    if (admin) {
        if ((cmd[0] & 0xff) == 5)
            io_cqes = prp1, phase[1] = 1, tail[1] = 0;
        if ((cmd[0] & 0xff) == 1)
            io_cmds = prp1;
    } else {
        require((cmd[0] & 0xff) == 2, "only reads are expected");
        require(((tcb[0] >> 8) & 0xff) == 1, "TCB must allow device writes");
        require(!memcmp(tcb + 6, cmd + 6, 16), "TCB and command PRPs differ");
        require(!held, "command issued while DMA is outstanding");
        count = cmd[12] + 1;
        require(count <= 256 && tcb[1] == cmd[12], "bad length");
        for (u32 i = 0; i < count; i++) {
            dma[i] = !i ? prp1 : count == 2 ? prp2 : ((u64 *)prp2)[i - 1];
            require(dma[i] && !(dma[i] % PAGE), "bad PRP");
        }
        if (++commands == fail_at)
            mode = fail_mode;
        if (mode == TIMEOUT || mode == WRONG_TAG) {
            memcpy(pages, dma, count * sizeof(*dma));
            held = count;
        }
        if (mode == COMPLETE)
            for (u32 i = 0; i < count; i++)
                memset((void *)dma[i], (u8)(cmd[10] + i), PAGE);
        if (mode == TIMEOUT)
            return;
    }
    u32 *cqe = cqes + 4 * tail[!admin];
    cqe[3] = (mode == WRONG_TAG ? tag + 1 : tag) |
             (u32)((mode == STATUS_ERROR ? 4 << 1 : 0) | phase[!admin]) << 16;
    if (++tail[!admin] == 64)
        tail[!admin] = 0, phase[!admin] ^= 1;
}

u32 read32(u64 a)
{
    a -= BASE;
    require(a < sizeof(regs), "register outside reg[3]");
    if (a == 0x1300)
        return 0xde71ce55;
    if (a == 0x1c) /* ready follows enable, shutdown completes at once */
        return (REG(0x14) & 1) | ((REG(0x14) >> 14 & 3) ? 2 << 2 : 0);
    return a == 0x28120 ? 0 : REG(a);
}

void write32(u64 a, u32 v)
{
    a -= BASE;
    require(a < sizeof(regs), "register outside reg[3]");
    if (a == 0x14 && (v & 1) && !(REG(a) & 1))
        phase[0] = 1, tail[0] = 0;
    REG(a) = v;
    if (a == 0x2490c || a == 0x24910)
        execute(a == 0x2490c, v);
}

/* Interface for late_dma.rs */
void fake_fail(u32 at, u32 mode) { commands = 0, fail_at = at, fail_mode = mode; }
u32 fake_commands(void) { return commands; }
u32 fake_held(u64 *out)
{
    memcpy(out, pages, held * sizeof(*pages));
    return held;
}
void fake_late_dma(void)
{
    for (u32 i = 0; i < held; i++)
        memset((void *)pages[i], 0xd1, PAGE);
}

u64 timeout_calculate(u32 us) { return now + us; }
bool timeout_expired(u64 timeout) { return (now += 10000) > timeout; }

/* The J314s node: T8103-style, one BAR for NVMe and NVMMU. test_nvme.py checks the trees. */
int adt_path_offset(const void *t, const char *p) { return (void)t, (void)p, 1; }
int adt_path_offset_trace(const void *t, const char *p, int *o) { return (void)t, (void)p, (void)o, 1; }
const void *adt_getprop(const void *t, int n, const char *s, u32 *l) { return (void)t, (void)n, (void)s, (void)l, NULL; }
const void *adt_get_property(const void *t, int n, const char *s) { return (void)t, (void)n, (void)s, NULL; }
bool adt_is_compatible(const void *t, int n, const char *s) { return (void)t, (void)n, (void)s, false; }
int adt_getprop_copy(const void *t, int n, const char *s, void *out, size_t len)
{
    (void)t, (void)n;
    require(!strcmp(s, "clock-gates") && len == 4, "unexpected property");
    *(u32 *)out = 481;
    return 4;
}
int adt_get_reg(const void *t, int *p, const char *s, int idx, u64 *addr, u64 *size)
{
    (void)t, (void)p, (void)s;
    require(idx == 3, "unexpected register window");
    *addr = BASE, *size = sizeof(regs);
    return 0;
}
static int dummy;
asc_dev_t *asc_init(const char *p) { return (void)p, (asc_dev_t *)&dummy; }
void asc_free(asc_dev_t *a) { (void)a; }
bool asc_cpu_running(asc_dev_t *a) { return (void)a, false; }
sart_dev_t *sart_init(const char *p) { return (void)p, (sart_dev_t *)&dummy; }
void sart_free(sart_dev_t *s) { (void)s; }
rtkit_dev_t *rtkit_init(const char *n, asc_dev_t *a, dart_dev_t *d, iova_domain_t *i, sart_dev_t *s,
                        bool b)
{
    return (void)n, (void)a, (void)d, (void)i, (void)s, (void)b, (rtkit_dev_t *)&dummy;
}
bool rtkit_boot(rtkit_dev_t *r) { return (void)r, true; }
bool rtkit_sleep(rtkit_dev_t *r) { return (void)r, true; }
void rtkit_free(rtkit_dev_t *r) { (void)r; }
int rtkit_recv(rtkit_dev_t *r, struct rtkit_message *m) { return (void)r, (void)m, 0; }
int pmgr_reset(int die, const char *name)
{
    (void)die, (void)name;
    held = 0; /* Model assumption: an ANS reset ends outstanding DMA. */
    return 0;
}
