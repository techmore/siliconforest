# Missing entitlement provider on the T6000 lab kernel

This opt-in diagnostic denies Mach-O execution, including launchd, when the
AMFI or CoreEntitlements registration or a required context callback is absent.
It inherits the offline DEVELOPMENT configuration in
[lab.nix](../t6000-kernel/lab.nix), which lacks PPL and CTRR. Do not deploy it.

The root image can mount before the first signed executable reaches
`bsd/kern/ubc_subr.c` in XNU. There, `accelerate_entitlement_queries` needs
the registered AMFI context callbacks. The guard returns EPERM before UBC
takes ownership of the caller's buffer. A second guard in `parse_machfile`
returns LOAD_PROTECT before processing load commands. That boundary matters
because the loader can ignore a signature load error when global enforcement
is off. The rest of the original validation and cleanup code remains intact.

## Provider gap

In the inspected SiliconForest `src/Kernel/Extensions/amfi/amfi_kext_main.c`,
the context adjustment functions unconditionally succeed and the registered
CoreEntitlements storage is an unused integer. The SFStubAppleMobileFileIntegrity
binary does not import the two registration functions. Neither is included
here. The public V2 headers expose opaque types. See the
[provider audit](../t6000-kernel/ce-provider/README.md) for the missing API.

The guard detects absence only. A non-null registration cannot establish
implementation authenticity, completeness or policy compliance. Keep the
placeholder kexts out of the collection. A genuine provider still needs
independent validation before integration.

## Offline checks

From this directory on the lab build host, run

```sh
nix-build --no-out-link objects.nix
python3 -B test_guard.py
nix-instantiate default.nix
```

The first command compiles the two ARM64 T6000 objects and checks their
references and diagnostics. The tests apply the patch to temporary copies of
the pinned sources without fuzz, verify placement and remove the expected
additions to compare against the originals. The last command evaluates the
separate full kernel recipe. These checks do not link a kernel or test boot.

See the [upstream provider review](upstream.md) for candidate revisions and the distinction between the immediate AMFI fault and protected V2 requirements.

## Executable integrity work

The [launchd checker](codedirectory/README.md) and [claims parser](claims/README.md)
work together on one immutable Mach-O snapshot. The [reference check](trust/README.md)
also covers dyld. The [full payload test](../t6000-stage/README.md#full-compact-payload-under-an-ephemeral-lab-key)
runs that comparison on the same root it signs. These checks run outside
XNU. An absent entitlement slot is not evidence that an executable is
authorized. Neither a locally measured hash nor a newly generated test key
can replace a trusted boot policy. No registration is performed here.

## Runtime component builds

Run `nix-build --no-out-link runtime-objects.nix` to compile the
[signature policy](runtime-policy/README.md), claims parser and
[context callback](runtime-context/README.md) together in the T6000 XNU
UBC object. The only unresolved sf_ symbol must be sf_trusted_snapshot.
The object is separate from the [denial boot test](../t6000-loader/README.md#rebuilt-kernel-process-1-comparison).
The [registration preflight](runtime-registration/README.md) explains why
these callbacks alone cannot safely populate the global provider tables.

The [bounded TrustCache runtime](runtime-cache/README.md) compiles in an
isolated copy of kern_trustcache.c. It provides eleven callback implementations
for offline testing. No callback table is published. The separate
[module pin build](runtime-module-pins/README.md) resolves the pin source.
Image4 verification and production signing credentials are still missing. The preflight
continues to reject the unmodified runtime.

The [snapshot object builds](runtime-snapshot/README.md) add the missing
vnode verifier and bind the context callback to a completed MAC check.
The enforced variant also checks the signed-code configuration of the
loader and process policy. Neither variant registers a provider.

The [no-claims query build](runtime-queries/README.md) adds the seven
query, copy, invalidation and object access operations used alongside
context adjustment. Its full kernel variant checks symbol linkage. The
callbacks stay unregistered and cannot grant claims.

## Offline dylinker policy

The runtime-validation variant adds a veto to both the signature hook and
the single-use context check. After verifying a pinned snapshot it reads
the Mach-O header through the vnode and checks the first page hash again.
An arm64 MH_DYLINKER must pass the independent dyld verifier, including
membership in an authenticated static trust cache and validation of its
entry point, mapped segments and install name. Ordinary MH_EXECUTE,
MH_DYLIB and MH_BUNDLE images retain the existing snapshot requirements.
Other file types fail. The independent verifier cannot issue a MAC receipt.

From this directory, run

```sh
nix-build --no-out-link --option substitute false runtime-validation/objects.nix
nix-build --no-out-link --option substitute false runtime-validation/test.nix
```

The host test also accepts `--argstr image /nix/store/.../usr/lib/dyld`.
It generates test pins and a static cache locally, so it checks compatibility
with the supplied bytes without establishing their origin. The object test
checks for a call to the verifier in T6000 UBC. The separate
`runtime-validation/kernel.nix` keeps the empty trust lists and missing-provider
denial. No platform identity is granted. XNU's trusted-helper requirement,
provider registration and boot trust remain unresolved.

## Typed DER inventory

The optional [DER lookup](runtime-der/lookup.inc) calls XNU's
`csblob_get_der_entitlements` on an already structurally validated immutable
blob. XNU checks the SHA-256 hash of the complete slot 7 blob against the
selected CodeDirectory. The lookup distinguishes a missing key, false,
true, a borrowed string and an invalid or unsupported dictionary. It checks
all entries before returning a value. It accepts only the version 1 envelope,
strictly ascending printable ASCII keys, canonical Boolean values and
printable ASCII strings in a blob of at most 65535 bytes.

Run from this directory, with LAUNCHD set to the original virt-minimal
store path ending in /sbin/launchd and RCODESIGN set to the local package store path containing bin/rcodesign.

```sh
nix-build --no-out-link --option substitute false runtime-der/objects.nix
nix-build --no-out-link --option substitute false runtime-der/test.nix --argstr launchd "$LAUNCHD" --argstr rcodesign "$RCODESIGN"
```

The object build adds the lookup to the dylinker validation variant of UBC.
The host test signs a temporary copy with rcodesign and uses the pinned XNU
slot getter and slot locator with host structs and OpenSSL under ASan and
UBSan. It does not run the copy. A matching slot hash establishes consistency
with the directory only. The test signature has no policy authority.

This is a prerequisite for typed queries. The lookup does not authenticate
the directory, compare XML against DER, implement the opaque V2 ABI or
register a provider. No admission or query callback calls it. The unchanged
launchd has no DER slot and the runtime still rejects images with claims.
