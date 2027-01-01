// SPDX-License-Identifier: MIT
#pragma once
#include <libkern/amfi/amfi.h>

/* The verifier must authenticate the original signed image, bind it to this
 * exact vnode + code directory and confirm a successful enforcing MAC policy
 * check for this blob. A parsed signature or CS_VALID is insufficient. */
kern_return_t sf_adjust_no_claims(void *, struct cs_blob *, const CEContext_t *);
