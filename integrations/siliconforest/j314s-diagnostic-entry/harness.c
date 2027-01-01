/* SPDX-License-Identifier: MIT */
/*
 * Linux process only. ../j314s-entry/fixture.c supplies memory and the Aura service stubs.
 * This adds firmware-like boot arguments and watches for the diagnostic's terminal loop.
 */
#define _GNU_SOURCE
#include "xnuboot.h"
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/time.h>
#include <ucontext.h>

extern struct boot_args cur_boot_args;
extern void *adt;
extern struct { void *entry; } next_stage;
extern void __real_get_device_info(void);

static u64 number(const char *name)
{
    const char *s = getenv(name);
    return s ? strtoull(s, NULL, 0) : 0;
}

/* Only reached if the process is still running: at the terminal loop, or stuck elsewhere. */
static void tick(int sig, siginfo_t *info, void *context)
{
    static int seen;
    u64 pc = ((ucontext_t *)context)->uc_mcontext.pc, loop = number("SF_LOOP");
    (void)sig, (void)info;
    if (pc != loop && pc != loop + 4) {
        if (++seen > 200) {
            printf("@stuck 0x%lx\n", (unsigned long)pc);
            _exit(5);
        }
        return;
    }
    const u32 *code = (const u32 *)loop;
    if (code[0] != 0xd503205f || code[1] != 0x17ffffff)
        _exit(6);
    printf("@stopped %s\n", (const char *)number("SF_LOG"));
    printf("@result entry=%p\n", next_stage.entry);
    _exit(42);
}

/* After the fixture set up memory, before Aura reads the tree. */
void __wrap_get_device_info(void)
{
    struct boot_args *ba = &cur_boot_args;
    struct sigaction sa = {.sa_sigaction = tick, .sa_flags = SA_SIGINFO};
    struct itimerval every = {{0, 100000}, {0, 100000}};

    if (getenv("SF_PLACE")) {
        /* Aura and the boot arguments agree on the tree, elsewhere in RAM. */
        void *to = (void *)(ba->phys_base + number("SF_PLACE"));
        memcpy(to, adt, ba->devtree_size);
        adt = to;
    }
    ba->virt_base = 0xfffffe0000000000;
    ba->devtree = (void *)((u64)adt - ba->phys_base + ba->virt_base);
    if (getenv("SF_REVISION"))
        ba->revision = number("SF_REVISION");
    /* Differences from a good record. The tree pointer follows only if asked to. */
    ba->phys_base += number("SF_BASE");
    ba->virt_base += number("SF_VIRT");
    ba->mem_size += number("SF_SIZE");
    ba->top_of_kernel_data += number("SF_TOP");
    ba->devtree = (void *)((u64)ba->devtree + number("SF_DEVTREE"));
    if (getenv("SF_TREE_SIZE"))
        ba->devtree_size = number("SF_TREE_SIZE");
    if (sigaction(SIGALRM, &sa, NULL) || setitimer(ITIMER_REAL, &every, NULL))
        exit(4);
    __real_get_device_info();
}
