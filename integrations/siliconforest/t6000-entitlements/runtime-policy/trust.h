// SPDX-License-Identifier: MIT
#pragma once
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
struct cs_blob;
struct sf_authenticated_list {
    const uint8_t (*digests)[32];
    size_t count;
};

/* Trusted kernel integration boundary, intentionally unresolved. The caller
 * must authenticate the list independently of guest bytes, verify the original
 * immutable file snapshot and bind that snapshot to this vnode and directory.
 * For context queries, also require completed enforcing MAC checks on this
 * exact snapshot. Return NULL on any failure. Storage must remain immutable
 * and live throughout the call. No mutable policy setter or image self-pin. */
const struct sf_authenticated_list *sf_trusted_snapshot(const struct cs_blob *,
    bool require_enforced_check);
