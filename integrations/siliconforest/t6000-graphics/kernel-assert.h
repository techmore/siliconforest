// SPDX-License-Identifier: MIT
// Keep decoder invariants checked using XNU's real assertion handler.
// The userspace __assert_rtn is unavailable in kernel extensions.
#include <kern/assert.h>
#undef assert
#define assert(condition) ((condition) ? (void)0 : Assert(__FILE_NAME__, __LINE__, #condition))
