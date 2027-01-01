// SPDX-License-Identifier: MIT
#include <errno.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>

extern char *_dirhelper(int, char *, size_t);
extern char *getsectdata(const char *, const char *, unsigned long *);
extern void load_bytes(int, void *, void *, int) __asm__("___atomic_load");
extern void store_bytes(int, void *, void *, int) __asm__("___atomic_store");

static int round_trip(int n)
{
    unsigned long long src[3] = {0xABCD, 0xDEADBEEF, 0xFFFF};
    unsigned long long slot[3] = {0}, dst[3] = {0};
    store_bytes(n, slot, src, __ATOMIC_RELEASE);
    load_bytes(n, slot, dst, __ATOMIC_ACQUIRE);
    return !memcmp(src, dst, n);
}
extern pid_t responsibility_get_pid_responsible_for_pid(pid_t);
int main(void)
{
    if (responsibility_get_pid_responsible_for_pid(-1) != -1 || errno != EINVAL)
        return 1;
    errno = 0;
    pid_t result = responsibility_get_pid_responsible_for_pid(getpid());
    int error = errno;
    printf("owner=%d errno=%d (ENOTSUP=%d)\n", result, error, ENOTSUP);
    if (result != -1 || error != ENOTSUP)
        return 2;
    // Invalid selector exercises the existing helper without touching disk.
    char buffer[8];
    if (_dirhelper(-1, buffer, sizeof buffer) || errno != EINVAL)
        return 3;
    unsigned long size = 0;
    if (!getsectdata("__TEXT", "__text", &size) || size == 0)
        return 4;
    if (getsectdata("__TEXT", "__absent", &size) || size != 0)
        return 5;
    if (!round_trip(8) || !round_trip(24))
        return 6;
    puts("directory validation, section lookup, atomic 8/24-byte round trips passed");
    return 0;
}
