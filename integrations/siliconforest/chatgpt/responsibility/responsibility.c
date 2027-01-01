// SPDX-License-Identifier: MIT
#include <errno.h>
#include <limits.h>
#include <stdint.h>
#include <sys/types.h>

extern int __mac_syscall(const char *, int, void *);

pid_t responsibility_get_pid_responsible_for_pid(pid_t pid)
{
    if (pid < 0) {
        errno = EINVAL;
        return -1;
    }
    // Finch userland/libsystem/quarantine/quarantine.c, responsibility_get:
    // query 180 takes pid, output pid, output unique ID, and optional path slots.
    uint64_t owner = UINT64_MAX, unique = UINT64_MAX;
    uint64_t request[] = {
        (uint64_t)pid, (uintptr_t)&owner, (uintptr_t)&unique, 0, 0
    };
    if (__mac_syscall("Quarantine", 180, request) != 0)
        return -1;
    // SiliconForest's sf_qtn_policy_syscall can return success without
    // populating either output. Never turn an absent result into PID 0.
    if (owner == UINT64_MAX) {
        errno = ENOTSUP;
        return -1;
    }
    if (owner > INT_MAX) {
        errno = EOVERFLOW;
        return -1;
    }
    return (pid_t)owner;
}
