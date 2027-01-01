/* SPDX-License-Identifier: MIT */
/*
 * Run Aura's compiled get_device_info, run_actions and payload_run in a Linux process.
 * The RAM, device tree and payload are ordinary memory at fixed addresses. The stubs below are
 * the only Aura services available. traps.c, made from the linker's list, ends the process on
 * a call to any other one.
 */
#include "xnuboot.h"
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include "log_print.h"

#define RAM     0x40000000ul /* also _base */
#define TREE    0x40800000ul
#define PAYLOAD 0x41000000ul /* _payload_start */
#define SIZE    0x04000000ul

struct next { void *entry; u64 args[5]; bool restore_logo; };
extern struct next next_stage;
extern void get_device_info(void), run_actions(void), heapblock_init(void);
extern int payload_run(void);

struct boot_args cur_boot_args;
void *adt = (void *)TREE;
int boot_cpu_idx;
bool is_mac, nvme_keep_running_for_linux;

int debug_printf(const char *format, ...)
{
    va_list args;
    char buffer[LOG_CAP];
    va_start(args, format);
    int ret = vprintf(log_format(format, &args, buffer), args);
    va_end(args);
    return ret;
}

void unexpected(const char *name)
{
    printf("\n@unexpected %s\n", name);
    exit(3);
}

#define CALL(name, ret) long name(void) { puts("@" #name); return ret; }
/* Proxy fallback. Returning from it ends run_actions. */
CALL(proxy_fallback, 0)
CALL(usb_init, 0)
CALL(usb_iodev_init, 0)
CALL(uartproxy_run, 0)
CALL(usb_cdc_ready, 0)
CALL(usb_cdc_owns_carrier, 0)
CALL(udelay, 0)
/* Ordinary payloads */
CALL(cpufreq_payload_boost, 0)
CALL(cpufreq_init, 0)
CALL(smp_start_secondaries, 0)
CALL(mitigations_perform, 0)
CALL(nvme_post_m4_passed_off, 0)
CALL(nvme_shutdown, 1)
CALL(firmware_os_components, 0)
CALL(kboot_request_hibernate_layout_default, 0)
CALL(kboot_prepare_dt, 0)

void fb_set_active(bool on) { printf("@fb_set_active %d\n", on); }

void flush_and_reboot(void)
{
    puts("@flush_and_reboot");
    printf("@result entry=%p\n", next_stage.entry);
    exit(0);
}

int kboot_set_chosen(const char *name, const char *value)
{
    printf("@kboot_set_chosen %s=%s\n", name, value);
    return 0;
}

int kboot_boot(void *kernel)
{
    printf("@kboot_boot %p\n", kernel);
    next_stage.entry = kernel;
    return 0;
}

int chainload_load(const char *spec, char **vars, size_t *count, size_t capacity)
{
    printf("@chainload_load %s capacity=%zu\n", spec, capacity);
    for (size_t i = 0; i < *count; i++)
        printf("@chainload_var %s\n", vars[i]);
    next_stage.entry = (void *)RAM;
    return 0;
}

static size_t load(const char *name, u64 address, size_t limit)
{
    FILE *f = fopen(name, "rb");
    if (!f)
        exit(4);
    size_t n = fread((void *)address, 1, limit, f);
    if (ferror(f) || fgetc(f) != EOF)
        exit(4);
    fclose(f);
    return n;
}

int main(int argc, char **argv)
{
    if (argc < 3)
        return 4;
    if (mmap((void *)RAM, SIZE, PROT_READ | PROT_WRITE,
             MAP_PRIVATE | MAP_ANONYMOUS | MAP_FIXED_NOREPLACE, -1, 0) != (void *)RAM)
        return 4;
    cur_boot_args.revision = 3;
    cur_boot_args.phys_base = RAM;
    cur_boot_args.mem_size = SIZE;
    cur_boot_args.devtree_size = load(argv[1], TREE, 0x100000);
    size_t size = load(argv[2], PAYLOAD, 0x1000000);
    /* As the loading stage leaves it: the heap starts on a page after the payload. */
    cur_boot_args.top_of_kernel_data = (PAYLOAD + size + 0x3fff) & ~0x3ffful;
    setvbuf(stdout, NULL, _IONBF, 0);
    get_device_info();
    heapblock_init();
    run_actions();
    printf("@result entry=%p\n", next_stage.entry);
    /* A proxy host can ask for the payloads again. */
    if (argc > 3)
        printf("@again %d entry=%p\n", payload_run(), next_stage.entry);
    return 0;
}
