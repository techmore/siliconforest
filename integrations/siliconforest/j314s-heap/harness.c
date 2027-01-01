/* SPDX-License-Identifier: MIT */
/*
 * Linux process only. Runs the stage's own pdsf_boot_file() on a disk image, with Aura's compiled
 * heapblock and dlmalloc handing out memory at the J314s's physical addresses. RAM is an anonymous
 * mapping there; what follows it is unmapped, so a heap that leaves RAM faults.
 *
 * usage: harness DISK PATCHES PARTUUID BOOTARGS ADT ADDRESS ROOT|- DUMP|- [key=value ...]
 * One JSON object on stdout, the stage's log on stderr.
 */
#include "xnuboot.h"
#include "heapblock.h"
#include "log_print.h"
#include <fcntl.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/resource.h>
#include <sys/stat.h>
#include <ucontext.h>
#include <unistd.h>

void *aura_malloc(size_t), *aura_memalign(size_t, size_t);
void aura_free(void *);
int pdsf_boot_file(const char *partuuid);
void fake_fail(u32 at, u32 mode);
u32 fake_commands(void);

struct next { void *entry; u64 args[5]; bool restore_logo; };
struct next next_stage;
struct boot_args cur_boot_args;
void *adt;
u32 chip_id = 0x6000;
int boot_cpu_idx;
struct { u64 base, size; } mcc_carveouts[1];
size_t mcc_carveout_count;
extern u8 _pdsf_el2_start[];

static u8 *disk, *root;
static size_t disk_size, root_size;
static u32 nranges;
static struct { u64 base, size; } ranges[64];
static bool pass_gate;
static int gates, attempts_done;
static char why[256];
static struct { u64 start, startup, file, kernel, layout, end; } heap;
static struct { u64 base, end, guest, bootargs, adt, tc, ramdisk, top, el2; } lay;
static u64 hold_reg[10];
static int held;

static void need(bool ok, const char *what)
{
    if (!ok) {
        fprintf(stderr, "harness: %s\n", what);
        _exit(3);
    }
}

static u8 *map(const char *name, size_t *size)
{
    struct stat st;
    int fd = open(name, O_RDONLY);
    need(fd >= 0 && !fstat(fd, &st), name);
    *size = (size_t)st.st_size;
    u8 *p = mmap(NULL, *size, PROT_READ | PROT_WRITE, MAP_PRIVATE, fd, 0);
    need(p != MAP_FAILED, name);
    close(fd);
    return p;
}

/* Firmware memory holds a pattern of its address. */
static u8 pattern(u64 a) { return (u8)(a ^ a >> 8 ^ a >> 16 ^ 0xa5); }

static u64 damaged(void)
{
    u64 n = 0;
    for (u32 i = 0; i < nranges; i++)
        for (u64 a = ranges[i].base; a < ranges[i].base + ranges[i].size; a++)
            n += *(volatile u8 *)a != pattern(a);
    return n;
}

static void report(const char *result, int ret)
{
    u64 el2_bad = 0, root_bad = 0;
    if (!strcmp(result, "booted")) {
        /* Code only: the parameters and the acknowledgements are written on purpose. */
        el2_bad = memcmp((void *)lay.el2, _pdsf_el2_start, 0x200) != 0;
        if (root)
            root_bad = memcmp((void *)lay.ramdisk, root, root_size) != 0;
    }
    printf("{\"result\":\"%s\",\"ret\":%d,\"why\":\"%s\",\"gates\":%d,\"attempts\":%d,\"held\":%d,"
           "\"damaged\":%lu,\"el2_bad\":%lu,\"root_bad\":%lu,\"commands\":%u,"
           "\"heap\":{\"start\":%lu,\"startup\":%lu,\"file\":%lu,\"kernel\":%lu,\"layout\":%lu,\"end\":%lu,"
           "\"limit\":%lu},"
           "\"layout\":{\"base\":%lu,\"end\":%lu,\"guest\":%lu,\"bootargs\":%lu,\"adt\":%lu,\"tc\":%lu,"
           "\"ramdisk\":%lu,\"top\":%lu,\"el2\":%lu}}\n",
           result, ret, why, gates, attempts_done, held, damaged(), el2_bad, root_bad, fake_commands(),
           heap.start, heap.startup, heap.file, heap.kernel, heap.layout, (u64)heapblock_high_water(),
           (u64)heapblock_limit(), lay.base, lay.end, lay.guest, lay.bootargs, lay.adt, lay.tc,
           lay.ramdisk, lay.top, lay.el2);
    fflush(stdout);
    _exit(0);
}

static void fault(int sig, siginfo_t *info, void *context)
{
    (void)sig, (void)context;
    u64 a = (u64)info->si_addr, end = cur_boot_args.phys_base + cur_boot_args.mem_size;
    snprintf(why, sizeof why, "access %s", a >= end && a < end + (1ul << 40) ? "past RAM" : "elsewhere");
    report("fault", 0);
}

/* Aura's device tree code asks whether the MMU is on, which a process may not read. It is. */
static void system_register(int sig, siginfo_t *info, void *context)
{
    (void)sig, (void)info;
    mcontext_t *m = &((ucontext_t *)context)->uc_mcontext;
    u32 insn = *(u32 *)m->pc;
    need((insn & ~0x1fu) == 0xd5381000, "unexpected instruction"); /* mrs xN, sctlr_el1 */
    if ((insn & 0x1f) < 31)
        m->regs[insn & 0x1f] = 0x1005;
    m->pc += 4;
}

int debug_printf(const char *format, ...)
{
    va_list args;
    char buffer[LOG_CAP], text[2048];
    va_start(args, format);
    format = log_format(format, &args, buffer);
    int r = vsnprintf(text, sizeof text, format, args);
    va_end(args);
    fputs(text, stderr);
    /* The object keeps its T8103 check. Asked to, pass it as T8103, for that check only, to reach
     * the T6000 code of a stage that refuses this machine. */
    if (strstr(text, "SiliconForest payload at")) {
        heap.file = heapblock_high_water();
        if (pass_gate)
            chip_id = 0x8103;
    } else if (chip_id == 0x8103) {
        chip_id = 0x6000;
    }
    gates += strstr(text, "this stage boots T8103 only (chip 0x6000)") != NULL;
    if (strstr(text, "PDSF: collection vm"))
        heap.kernel = heapblock_high_water();
    if (sscanf(text, "PDSF: XNU memory 0x%lx..0x%lx; kernel 0x%lx, bootargs 0x%lx, adt 0x%lx,\n"
                     "PDSF: trustcache 0x%lx, ramdisk 0x%lx, top 0x%lx; EL2 page %lx",
               &lay.base, &lay.end, &lay.guest, &lay.bootargs, &lay.adt, &lay.tc, &lay.ramdisk,
               &lay.top, &lay.el2) == 9)
        heap.layout = heapblock_high_water();
    /* Keep the last refusal, without quotes or the newline. */
    if ((!strncmp(text, "PDSF: ", 6) && strcmp(text, "PDSF: inflating the RAM disk...\n")) ||
        strstr(text, "out of memory")) {
        size_t n = strcspn(text, "\n\"");
        snprintf(why, sizeof why, "%.*s", (int)n, text);
    }
    return r;
}

void iodev_console_write(const void *text, u64 n) { fwrite(text, 1, n, stderr); }
void flush_and_reboot(void) { report("panic", 0); }

void fake_disk_read(u64 lba, void *page, size_t n)
{
    need(lba < disk_size / 4096, "read past the end of the disk");
    memcpy(page, disk + lba * 4096, n);
}

/* What the loader asks of the rest of Aura. Nine cores that do as they are told. */
bool sptm_virt_heap_window(u64 *base, u64 *limit) { return (void)base, (void)limit, false; }
void dc_cvau_range(void *p, size_t n) { (void)p, (void)n; }
void ic_ivau_range(void *p, size_t n) { (void)p, (void)n; }
void fb_improve_logo(void) {}
size_t sep_get_random(void *p, size_t n) { return memset(p, 0x5e, n), n; }
int smp_start_secondaries(void) { return 0; }
void smp_set_wfe_mode(bool on) { (void)on; }
bool smp_is_alive(int cpu) { return cpu > 0 && cpu < 10; }
bool smp_has_pending_calls(void) { return false; }
void smp_forget_call(int cpu) { (void)cpu; }
u64 smp_get_impl_reg(int cpu) { return cpu >= 0 && cpu < 10 ? (u64)&hold_reg[cpu] : 0; }
bool smp_call4(int cpu, void *f, u64 reg, u64 stub, u64 ack, u64 magic)
{
    (void)cpu, (void)f, (void)reg, (void)stub;
    *(u64 *)ack = magic;
    return false;
}
int sf_finish_hold(int cpu, u64 entry, u64 reg, u64 base, u64 slot, u64 magic)
{
    (void)cpu, (void)entry, (void)reg, (void)base;
    held++;
    return *(u64 *)slot != magic;
}

static void *take(size_t align, size_t size)
{
    u8 *p = align ? aura_memalign(align, size) : aura_malloc(size);
    need(p != NULL, "startup allocation");
    p[0] = p[size - 1] = 1;
    return p;
}

int main(int argc, char **argv)
{
    u64 extra = 4 << 20, frag = 0, attempts = 1, fail_at = 0, fail_mode = 0, after = 0;
    size_t n;

    need(argc >= 9, "arguments");
    setrlimit(RLIMIT_CORE, &(struct rlimit){0}); /* RAM is a huge mapping */
    disk = map(argv[1], &disk_size);
    FILE *patches = fopen(argv[2], "r");
    need(patches, argv[2]);
    size_t at;
    unsigned value;
    while (fscanf(patches, "%zu %x", &at, &value) == 2) {
        need(at < disk_size, "patch offset");
        disk[at] = (u8)value;
    }
    need(feof(patches), "patch list");
    fclose(patches);
    u8 *ba = map(argv[4], &n);
    memcpy(&cur_boot_args, ba, sizeof cur_boot_args < n ? sizeof cur_boot_args : n);
    if (strcmp(argv[7], "-"))
        root = map(argv[7], &root_size);
    for (int i = 9; i < argc; i++) {
        u64 a, b;
        if (sscanf(argv[i], "range=%lu:%lu", &a, &b) == 2) {
            need(nranges < 64, "ranges");
            ranges[nranges].base = a, ranges[nranges++].size = b;
        } else if (sscanf(argv[i], "fail=%lu:%lu", &a, &b) == 2)
            fail_at = a, fail_mode = b;
        else if (sscanf(argv[i], "extra=%lu", &a) == 1)
            extra = a;
        else if (sscanf(argv[i], "frag=%lu", &a) == 1)
            frag = a;
        else if (sscanf(argv[i], "attempts=%lu", &a) == 1)
            attempts = a;
        else if (sscanf(argv[i], "after=%lu", &a) == 1)
            after = a;
        else if (sscanf(argv[i], "pass=%lu", &a) == 1)
            pass_gate = a;
        else
            need(false, argv[i]);
    }

    void *ram = (void *)cur_boot_args.phys_base;
    need(mmap(ram, cur_boot_args.mem_size, PROT_READ | PROT_WRITE,
              MAP_PRIVATE | MAP_ANONYMOUS | MAP_NORESERVE | MAP_FIXED_NOREPLACE, -1, 0) == ram, "RAM");
    adt = (void *)strtoul(argv[6], NULL, 0);
    u8 *tree = map(argv[5], &n);
    memcpy(adt, tree, n);
    for (u32 i = 0; i < nranges; i++)
        for (u64 a = ranges[i].base; a < ranges[i].base + ranges[i].size; a++)
            *(u8 *)a = pattern(a);
    static u8 stack[1 << 16];
    sigaltstack(&(stack_t){.ss_sp = stack, .ss_size = sizeof stack}, NULL);
    struct sigaction action = {.sa_sigaction = fault, .sa_flags = SA_SIGINFO | SA_ONSTACK};
    sigaction(SIGSEGV, &action, NULL);
    sigaction(SIGBUS, &action, NULL);
    action.sa_sigaction = system_register;
    sigaction(SIGILL, &action, NULL);

    heapblock_init();
    heap.start = heapblock_high_water();
    /* Startup allocations whose size the source gives: GXF stacks, the framebuffer copy, logos. */
    for (int i = 0; i < 20; i++)
        take(0x4000, 0x10000);
    take(0, cur_boot_args.video.stride * cur_boot_args.video.height);
    take(64, 256 * 256 * 4);
    take(0, 256 * 256 * 4);
    /* The rest (page tables, display and USB buffers) is not known: `extra` bytes of pages. */
    for (u64 i = 0; i < extra; i += 0x4000)
        take(0x4000, 0x4000);
    /* Holes of many sizes, none of which can merge. */
    void **hole = calloc(frag + 1, sizeof *hole);
    for (u64 i = 0; i < frag; i++) {
        hole[i] = take(i % 3 ? 0 : 4096, 24 + (i * 7919) % 300000);
        take(0, 40);
    }
    for (u64 i = 0; i < frag; i++)
        aura_free(hole[i]);
    heap.startup = heapblock_high_water();

    int ret = -1;
    for (u64 i = 0; i < attempts && ret; i++) {
        /* A chosen command of each attempt but the last fails. */
        fake_fail(i + 1 < attempts || attempts == 1 ? (u32)fail_at : 0, (u32)fail_mode);
        next_stage.entry = NULL;
        ret = pdsf_boot_file(argv[3]);
        attempts_done++;
    }
    if (ret)
        report("refused", ret);
    need(next_stage.entry == (void *)(lay.el2 + 4) && next_stage.args[1] == lay.bootargs, "next stage");
    for (u64 i = 0; i < after; i += 0x10000)
        take(0x4000, 0x10000 - 64);
    if (strcmp(argv[8], "-")) {
        FILE *f = fopen(argv[8], "wb");
        need(f && fwrite((void *)lay.guest, 1, lay.ramdisk - lay.guest, f) == lay.ramdisk - lay.guest &&
             !fclose(f), argv[8]);
    }
    report("booted", ret);
}
