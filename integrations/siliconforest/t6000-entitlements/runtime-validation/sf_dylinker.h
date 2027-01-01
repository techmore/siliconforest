// SPDX-License-Identifier: MIT
#pragma once
#include <stdbool.h>
struct cs_blob;

enum sf_dylinker_reason {
    SF_DYLINKER_ARGUMENT = 0, // missing argument or blob pointers
    SF_DYLINKER_PROFILE,      // not the plain ad hoc arm64 blob the policy accepts
    SF_DYLINKER_ENFORCEMENT,  // MAC or code signing enforcement is off
    SF_DYLINKER_RUNTIME,      // trust cache queries do not reach our runtime
    SF_DYLINKER_UNLISTED,     // not a plain SHA-256 entry of a static trust cache
    SF_DYLINKER_SNAPSHOT,     // directory not pinned, or file or mount differs
    SF_DYLINKER_READ,         // load commands unreadable or not the signed ones
    SF_DYLINKER_MACHO,        // not a self-contained /usr/lib/dyld XNU would map
    SF_DYLINKER_CHANGED,      // something above stopped holding during the check
    SF_DYLINKER_VERIFIED
};

/* True only if the blob's image is the authenticated system dylinker: pinned,
 * listed in an authenticated static trust cache and a well-formed /usr/lib/dyld.
 * This is evidence for a platform identity decision, not the decision. It sets
 * no flag and neither uses nor creates a MAC receipt. It reads the file, so the
 * caller must be able to block. `why` is optional. */
__attribute__((noinline)) bool sf_dylinker_identity_verified(const struct cs_blob *, enum sf_dylinker_reason *why);
