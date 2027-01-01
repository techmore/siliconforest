# Trusted snapshot backend

This directory defines `sf_trusted_snapshot` for the
[signature policy](../runtime-policy/trust.h). It supports offline object and host
tests and separate full-kernel experiments. Nothing registers a policy. The trust list
is empty by default, so every request is denied.

## What a non-NULL result means

- The image's full CodeDirectory SHA-256 is in the constant list compiled into
  the kernel. An unpinned image is refused before any file I/O.
- Every byte of the file was read through the supplied vnode. Code pages match
  the pinned directory, and the signature matches the kernel's own copy. The
  file has no other bytes. Code is limited to 16 MiB.
- Before and after the reads, the vnode had the same vid, was a regular file
  with no writers, and sat directly on the read-only root mount.
- MAC and system-wide code signing enforcement were on.

A context query also needs a receipt. `receipt.patch` opens one on the stack
of `ubc_cs_blob_add`, immediately around `mac_vnode_check_signature`. The
receipt completes only if our hook verified this snapshot during that call, the
combined result of all policies was success, and no policy changed the flags or
signer type. It is bound to the thread, blob, vnode and vid, signature memory
and full directory digest. The file is read and hashed again for the query,
and each receipt works once. Revalidating an attached blob can be checked by
the hook but never satisfies a context query.

## Supplying trust

`make_pins.py` accepts a manifest only with a valid Ed25519 signature from the
key given to the build. The first line is
`siliconforest t6000 code-directory sha256 pins v1`, followed by 1 to 256
sorted lowercase SHA-256 digests, one per line.

```sh
nix-build --no-out-link --option substitute false objects.nix \
  --arg manifest /path/manifest --arg signature /path/sig --arg publicKey /path/key.pub
```

Whoever runs the build chooses the key. Hashes measured from the image being
tested, signed with a key made for the test, prove nothing about its origin.

## Checks

```sh
nix-build --no-out-link --option substitute false objects.nix
nix-build --no-out-link --option substitute false test.nix
nix-build --no-out-link --option substitute false test.nix --argstr image /nix/store/.../sbin/launchd
```

The first compiles the policy, context callback and backend in the pinned T6000
`ubc_subr.c`. It checks that no `sf_` symbol is left undefined and that the MAC
call lies between opening and completing the receipt. The second runs the same
three sources on the host against a fake vnode, under ASan and UBSan. It also
removes guards one at a time and expects the test to fail each time.
The fake vnode does not reproduce XNU locking, caching or file systems.

## Gaps

- **The original T6000 lab kernel always gets a denial, even with a valid list.** Its
  configuration lacks `config_enforce_signed_code`, so
  `cs_process_global_enforcement()` is 0 and `cs_invalid_page` may allow a
  changed page in later. Accepting needs that option and its consequences
  reviewed. The check must not be removed instead.
- No production key or signed manifest exists.
- The list is only as trustworthy as the kernel containing it. The lab boot
  chain does not authenticate the kernel, and the lab has neither CTRR nor PPL.
  The list has no expiry or rollback protection.
- The proof covers the moment of the check. A later remount or raw write to
  the root device is left to XNU's enforced page validation.
- Policy registration, CoreEntitlements and the AMFI provider are still
  missing. See [registration](../runtime-registration/README.md).
- The older object recipes still leave `sf_trusted_snapshot` undefined. Use
  this directory's `objects.nix` for the combined object.

## Enforced object variant

Run `nix-build --no-out-link --option substitute false enforced.nix` to
compile the snapshot backend with process code signing enforcement enabled
in a private copy of MASTER.arm64.t6000. The build asserts the option in
mach_loader.c, ubc_subr.c and kern_cs.c and checks the process enforcement
default at compile time. The actual runtime check remains in place.
Neither the ordinary lab kernel nor the default pin list changes.

This also enables XNU's CS_NO_UNTRUSTED_HELPERS requirement. The tested
launchd names /usr/lib/dyld through LC_LOAD_DYLINKER. In the pinned
bsd/kern/mach_loader.c, load_dylinker clears this flag for a non-platform
helper and parse_machfile rejects the main image without the flag. The
current ad hoc dyld lacks an authenticated platform identity. A pin match
alone cannot grant that identity. This is an additional blocker even after
the missing AMFI and CoreEntitlements interfaces are implemented.

## Full kernel experiments

`kernel.nix` links the no-claims callback, policy, receipt and snapshot
backend into an isolated DEVELOPMENT kernel with process enforcement enabled.
It retains the empty pin set and the missing-provider denial. The original
RAM disk advertises itself as writable, so ext4 clears MNT_RDONLY. This is a
negative control for `runtime.py --require-enforcement`.

`readonly.nix` adds a device-level overlay on md0 only. It sets mdRO before
publishing the initialized device, reports write protection to DKIOCISWRITABLE
and refuses both raw character writes and block strategy writes. The existing
open path already denies FWRITE with mdRO. Use a clean filesystem requiring
no journal replay. Do not use these kernels to boot physical storage.

The [loader test](../../t6000-loader/README.md#snapshot-kernel-runtime-check)
observes flags at the first process. It cannot establish that a registered
policy ran or that a vnode will never change. The guard rejects launchd
before reaching the callback because the providers are still absent.
