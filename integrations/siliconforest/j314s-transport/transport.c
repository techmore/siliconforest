// SPDX-License-Identifier: MIT
/* Run the stage's pdsf_boot_file against a disk image on the fake controller.
 * usage: reader DISK EXPECTED PATCHES PARTUUID|- COMMAND MODE */
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <fcntl.h>
#include "xnuboot.h"
#include "log_print.h"

struct boot_args cur_boot_args;
int pdsf_boot_file(const char *partuuid);
void fake_fail(u32 at, u32 mode);
u32 fake_commands(void);
bool fake_stopped(void);

static u8 *disk, *want;
static size_t disk_size, want_size;
static int records, chip_stops, identical, stopped;
static char verdict[64];

static void need(bool ok, const char *what)
{
    if (!ok) {
        fprintf(stderr, "harness: %s\n", what);
        exit(3);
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
    return p;
}

void fake_disk_read(u64 lba, void *page, size_t n)
{
    need(lba < disk_size / 4096, "read past the end of the disk");
    memcpy(page, disk + lba * 4096, n);
}

void iodev_console_write(const void *text, u64 n) { fwrite(text, 1, n, stderr); }

int debug_printf(const char *format, ...)
{
    va_list args;
    char buffer[LOG_CAP], text[512];
    va_start(args, format);
    format = log_format(format, &args, buffer);
    int r = vsnprintf(text, sizeof text, format, args);
    va_end(args);
    fputs(text, stderr);
    sscanf(text, "secboot: payloads: %63s", verdict);
    void *at;
    const char *line = strstr(text, "SiliconForest payload at ");
    if (line) {
        /* The record list is about to be used. Compare it with the file that was signed. */
        need(sscanf(line, "SiliconForest payload at %p", &at) == 1, "payload address");
        records++;
        identical = !memcmp(at, want + 4096, want_size - 4096);
        stopped = fake_stopped();
    }
    chip_stops += strstr(text, "this stage boots T8103 only (chip 0x6000)") != NULL;
    return r;
}

int main(int argc, char **argv)
{
    need(argc == 7, "arguments");
    disk = map(argv[1], &disk_size);
    want = map(argv[2], &want_size);
    FILE *patches = fopen(argv[3], "r");
    need(patches, argv[3]);
    size_t at;
    unsigned value;
    while (fscanf(patches, "%zu %x", &at, &value) == 2) {
        need(at < disk_size, "patch offset");
        disk[at] = (u8)value;
    }
    need(feof(patches), "patch list");
    fake_fail((u32)atoi(argv[5]), (u32)atoi(argv[6]));
    int ret = pdsf_boot_file(strcmp(argv[4], "-") ? argv[4] : NULL);
    printf("{\"ret\":%d,\"records\":%d,\"chip_stops\":%d,\"identical\":%d,\"stopped\":%d,"
           "\"stopped_at_end\":%d,\"commands\":%u,\"verdict\":\"%s\"}\n",
           ret, records, chip_stops, identical, stopped, fake_stopped(), fake_commands(), verdict);
    return 0;
}
