# T6000 registration preflight

This diagnostic has no publishing path. Run `nix-build --no-out-link`
for a standalone DEVELOPMENT_ARM64_T6000 object, then
`python3 -B test_preflight.py -v` for source coverage. No KEXT or kernel
is installed. The function returns a reason to block registration even
when all checked pointers are populated.

In the pinned XNU, `libkern/amfi/amfi.c` stores two borrowed pointers
in separate SECURITY_READ_ONLY_LATE globals. Each setter panics on
repeat registration. Both have to run before late-const with lifetime
guarantees for their targets. There is no rollback or atomic pair setter.
A future provider must finish initialization before any publication and
serialize both calls against consumers. These setters do not register a
MAC policy or validate an executable.

The preflight uses the current header versions (OSEntitlements 2,
TrustCache 4). XNU's trust-cache runtime alone rejects versions below 2.
The diagnostic deliberately requires the modern adjustContext path,
avoiding both legacy fallbacks in bsd/kern/ubc_subr.c. In addition to
context adjustment, direct callers require the following operations.

- UBC and BSD code signing invalidate objects, access their dictionary
  representation and read XML and transmuted blobs.
- IOKit and IOUserClient call boolean, string and copy operations with a
  process argument. Providing adjustContext alone leaves these unsafe.
- Trust-cache initialization, loading, querying and VM consumers rely on
  the eight TrustCache callbacks listed in preflight.c. The list includes
  monitor-specific code as a conservative compatibility check.
- The two MTE callbacks used by kern_exec.c have explicit pointer guards.
  The source coverage test distinguishes these and the two legacy fallbacks.

Even a complete callback table cannot establish compatibility. The pinned
EXTERNAL_HEADERS/CoreEntitlements/V2/API.h only declares opaque handles.
EXTERNAL_HEADERS/TrustCache/API.h describes reconstructed layouts, sets
every entitlement requirement to NULL and leaves the runtime's two private
pointers NULL. These need real implementations plus Image4, authenticated
trust data and working MAC policy before registration can be considered.
The test audits direct call expressions, not indirect aliases or semantics.
