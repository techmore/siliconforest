# T6000 trust cache module pins

This defines `sf_trusted_module_pins`, the symbol that
[runtime-cache](../runtime-cache/README.md) leaves unresolved. The pins are
constants compiled into `kern_trustcache.c` from a signed manifest that is
verified at build time. It has been compiled, not linked or booted. It
registers nothing and is not part of any default build.

**No production key exists.** `policy.json` is unprovisioned, so the default
object returns NULL and every module is denied.

## Trust

- `policy.json` holds the raw Ed25519 public key and the minimum sequence.
  The production build reads both only from there, never from an argument or
  the manifest. Changing either is a source change to review.
- The signature is checked over the exact bytes that are parsed.
- A sequence below the floor stops the build. The compiler checks it again.
- Neither the generator nor the kernel function reads a module, device tree or
  root image. There is deliberately no tool that makes a pin from a module.
  The signer must take digests from a reviewed build, not from the image under
  test.

## Manifest

```
siliconforest t6000 trust-cache module sha256 pins v1
sequence 1
static <size> <sha256>
```

Lines end in a newline. There are 1 to 4 sorted pins of type `engineering` or
`static`, at most two of them static. Size and digest cover the exact version 1
module, 24 + 22 bytes per entry. A digest may appear only once.

After a production key is provisioned, sign offline with
`openssl pkeyutl -sign -rawin` and build with:

```sh
nix-build --no-out-link --option substitute false objects.nix \
  --arg manifest /path/manifest --arg signature /path/signature
```

Raise `minimum_sequence` to the new sequence in the same change that adopts a
manifest. Until then the older manifest still builds.

## Synthetic trust

Tests use `testPolicy`, with a key made and discarded in the build sandbox.
Test manifests need a different first line, so a test signature is never valid
for production. Objects with test pins refer to
`sf_test_module_pins_must_not_link`, which nothing defines, so a kernel cannot
link them.

## Checks

```sh
nix-build --no-out-link --option substitute false test.nix
nix-build --no-out-link --option substitute false objects.nix
nix-build --no-out-link --option substitute false test-objects.nix
```

The first runs the generator and the real runtime on the host under ASan and
UBSan, and removes generator guards one at a time. The others compile the empty
and the synthetic list with the real DEVELOPMENT_ARM64_T6000 flags. They check
that the symbol is defined, that no other lab symbol is missing and that the
pins are constant data.

## Gaps

1. No production key, signed manifest or key custody process exists.
2. The floor acts at build time only. An older kernel still carries its older
   pins, and nothing at boot prevents starting it. That needs a verified boot
   chain and a monotonic counter in hardware.
3. The lab boot chain does not authenticate the kernel, and there is no PPL or
   CTRR. The pins are only as trustworthy as the kernel containing them.
4. Whoever controls the source or the build can change the policy. Two
   manifests signed with the same sequence are not told apart. There is no
   expiry, and revocation means changing the key and rebuilding.
5. Pins identify modules. They do not show that a module lists the right code.
   No production module has been made for the T6000 root.
6. The other blockers in the runtime-cache README remain: Image4,
   CoreEntitlements, the MAC policy, and the untested corecrypto boot order.
   The older runtime-cache recipe still leaves the symbol unresolved by design.

## Full kernel negative control

Build `kernel.nix` instead of `../runtime-snapshot/readonly.nix` in the
[read-only VM test](../../t6000-loader/README.md#snapshot-kernel-runtime-check).
The build consumes the empty pin header from the default object and checks
the final ARM64 symbol table for both snapshot and cache functions. It has no
test-key option. A successful link does not establish runtime registration.

For this build the loader records which provider pointers are populated at
trust cache initialization, static load and launchd execution. It checks that
the lab cache remains inactive when registration is absent. A populated
crypto table alone cannot establish SHA-256 availability or correctness.
