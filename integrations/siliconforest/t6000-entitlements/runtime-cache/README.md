# T6000 bounded TrustCache runtime

A real, fixed-size replacement for the placeholder TrustCache runtime, for
version 1 modules in the offline T6000 lab. It compiles in the pinned XNU
`kern_trustcache.c`. It has not been linked or booted, registers nothing and
is not part of any default build.

## Behaviour

- `runtime-init.patch` replaces the placeholder `trustCacheInitializeRuntime`
  call, which sets both private pointers to NULL. It changes only the lab
  copy, in the branch without a code signing monitor. A PPL or SPTM
  configuration is a compile error.
- `loadModule` copies the module into private storage, checks that copy and
  requires its SHA-256, size and type to match a pin. The boot loader's
  region is not used again. A failed load erases the copy.
- Limits are 4 modules of 256 entries. Entries must be ascending, unique,
  SHA-256 and without flags. Version 2 modules are rejected.
- Only static and engineering types load, and only before lockdown. Nothing
  can be unloaded, so query tokens stay valid outside XNU's lock.
- Token accessors look the cache up by address and check the entry bounds
  before reading. Forged or stale tokens return an error.
- Engineering entries match only `kTCQueryTypeAll`. Apple's semantics for
  `kTCQueryTypeStatic` are not public, so this is the narrower choice.
- `getModule` returns a borrowed, read-only view of exactly the authenticated
  module. Both outputs are required. `getUUID`, `queryGetUUID` and
  `queryGetCapabilities` use the same private storage. A copied handle or
  an invalid entry cannot retrieve metadata. These four optional readers
  do not change the eight direct calls required by registration preflight.
- Capabilities are reported as none because the public header defines no
  other value. This understates the hash type and flags support.

`sf_trusted_module_pins` ([cache.h](cache.h)) is unresolved in this standalone object. The
[module pin build](../runtime-module-pins/README.md) supplies it. A missing pin list denies every module. XNU then panics for a static
module, which is its existing behaviour for a failed static load.

## Checks

From this directory on the ARM64 lab host:

```sh
nix-shell --option substitute false shell.nix --run 'python3 -B test_cache.py -v'
nix-build --no-out-link --option substitute false default.nix
```

The host tests use the pinned `TrustCache/API.h` under address and undefined
behaviour sanitizers. They cover truncation, every single-bit change to a
pinned module, and a set of mutations that each remove one check. Another
test looks up the real launchd and dyld CDHashes. Its pin is computed by the
test, so it demonstrates lookup and not trust. The object build uses the real
DEVELOPMENT_ARM64_T6000 flags and checks callback types against `amfi.h`.

## Still blocking registration

1. No production signing key, signed module list or trusted boot chain.
2. No Image4 verifier, so there is no `TrustCache.load` callback. XNU also
   skips the trust cache when `img4if` is NULL. The
   [preflight](../runtime-registration/README.md) still rejects the table.
3. No CoreEntitlements V2 implementation. The [no-claims operations](../runtime-queries/README.md)
   are not a complete entitlement provider.
4. The snapshot backend has no production pins. The MAC policy is unregistered.
5. SHA-256 needs the corecrypto kext registered before `trust_cache_init`.
   The runtime refuses modules otherwise. The combined VM trace observed
   the crypto table, SHA-256 descriptor and digest callbacks at entry.
   It did not test actual digest operations inside the guest.
6. This configuration enables `CONFIG_SECOND_STATIC_TRUST_CACHE`. XNU loads
   the second module as static, so it needs a static pin. With only one
   module, `static_trust_cache_capabilities` asserts on the empty second
   cache. No caller in the pinned XNU was found, but a kext could call it.
7. The lab lacks PPL and CTRR. Kernel write access defeats this runtime.
