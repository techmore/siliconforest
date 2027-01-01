// SPDX-License-Identifier: MIT
// The SDK's OSAtomic umbrella omits deprecated function declarations.
// Match the existing definitions in libSystem/stub/sf_libSystem_compat.c.
#include <libkern/OSAtomic.h>
extern void OSSpinLockLock(OSSpinLock *);
extern void OSSpinLockUnlock(OSSpinLock *);
#include "compiler_rt/atomic.c"
