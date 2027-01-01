# Entitlement provider search for the T6000 lab

No reviewed candidate supplies a working AMFI policy and matching CoreEntitlements
V2 implementation for this kernel. These are findings about the revisions
inspected, not a claim about every branch or any unreleased Apple source.

## What the kernel needs

1. [XNU's registration code](https://github.com/apple-oss-distributions/xnu/blob/f6217f891ac0bb64f3d375211650a4c1ff8ca1ea/libkern/amfi/amfi.c)
   starts with two null pointers. A trusted provider must register its
   `amfi_t` and `CEKernelAPI_t` exactly once before late read-only lockdown
   and before the first executable is processed. These are separate tables.
2. [The UBC signature path](https://github.com/apple-oss-distributions/xnu/blob/f6217f891ac0bb64f3d375211650a4c1ff8ca1ea/bsd/kern/ubc_subr.c)
   invokes `mac_vnode_check_signature` before `accelerate_entitlement_queries`.
   The policy must authenticate the signature and bind any validated entitlements
   to the correct code blob. A parser for the embedded XML alone cannot
   establish trust. The immediate lab fault is the null **AMFI** pointer at
   the read of `amfi->OSEntitlements.adjustContext`. No CE table read occurs
   on this particular unmonitored branch. A CE header or library alone
   cannot repair that fault.
3. The [AMFI interface](https://github.com/apple-oss-distributions/xnu/blob/f6217f891ac0bb64f3d375211650a4c1ff8ca1ea/libkern/libkern/amfi/amfi.h)
   permits unified adjustment with a null monitor context, or the legacy
   `adjustContextWithoutMonitor`. A provider also needs correct typed
   queries, copy/retain semantics and invalidation before object release.
   The monitored legacy path requires `contextGetLegacyContext` plus
   `adjustContextWithMonitor`.
4. For the protected build, [pmap](https://github.com/apple-oss-distributions/xnu/blob/f6217f891ac0bb64f3d375211650a4c1ff8ca1ea/osfmk/arm/pmap/pmap.c)
   consumes `contextInitWithTypeLegacy`, `contextCheckAcceleration`,
   `contextEvaluateAcceleration`, `contextAccelerate`, `contextValueForKey`,
   `elementGetCEBuffer` and `elementMatchBool`. The [existing ABI preflight](../t6000-kernel/ce-provider/README.md)
   describes the missing concrete context layouts and pmap runtime. KDK
   headers alone would address only declarations.

## Source evidence

The complete Git trees for [Apple XNU](https://github.com/apple-oss-distributions/xnu/tree/f6217f891ac0bb64f3d375211650a4c1ff8ca1ea/EXTERNAL_HEADERS/CoreEntitlements)
and [Security](https://github.com/apple-oss-distributions/Security/blob/db15acbe6a7f257a859ad9a3bb86097bfe0679d9/OSX/libsecurity_codesigning/lib/signer.cpp#L49-L50)
expose legacy headers and a user-space consumer. Neither tree supplies the V2
kernel provider. SiliconForest's local 26.5 OSS SDK has a V2 Kernel.h that
only includes its placeholder API.h. The local Aurora installer and AuroraDive
sources supplied no registrations.

The indexed GitHub C search for `amfi_core_entitlements_register extension:c -filename:amfi.c`
returned the following three implementations outside the registration unit.
All identify their policy as permissive and supply placeholder CE storage.

- [PureDarwin](https://github.com/PureDarwin/PureDarwin/blob/213215f925a2c06652e6122a5e6757cd3a1ef390/src/Kernel/Extensions/Core/amfi/amfi_kext_main.c#L681-L691)
- [kido-sh/darwin](https://github.com/kido-sh/darwin/blob/db2c11a31111e9c9a38224b64b15575f078994e0/darwin/src/Kernel/Extensions/amfi/amfi_kext_main.c#L824-L834)
- [Jamlee's PureDarwin kernel](https://github.com/Jamlee/puredarwin-kernel/blob/6e8f6331394088cf45df59f7261d86beabccc809/src/Kernel/Extensions/Core/amfi/amfi_kext_main.c#L681-L691)

Searching `amfi_interface_register` separately surfaced several partial paths.

- [Gunyah's bridge](https://github.com/lateautumn233/gunyah-xnu-ci/blob/d8b6824477d0c104f0818bc612fb7b9a031c493c/UniXNU-gunyah/security/GunyahEntitlementBridge.cpp#L19-L45)
  demonstrates retaining a process entitlement object under the process lock
  and invalidating it on teardown. Its [diagnostic policy](https://github.com/lateautumn233/gunyah-xnu-ci/blob/d8b6824477d0c104f0818bc612fb7b9a031c493c/UniXNU-gunyah/security/GunyahSignaturePolicy.hpp#L10-L14)
  is scoped to two iPhone inputs and lacks signature authentication.
  [CoreEntitlements is unsupported](https://github.com/lateautumn233/gunyah-xnu-ci/blob/d8b6824477d0c104f0818bc612fb7b9a031c493c/UniXNU-gunyah/security/GunyahAmfi.cpp#L12).
- [DSA-Next](https://github.com/DSA-Next/dsa-next/blob/57c92327757c08bd0b172673e8546133b58f70e2/dsx/kernel/xnu/osfmk/hosted/hosted_signatures.c#L1-L12)
  and [Mochi](https://github.com/velosystem/mochi-xnu/blob/3df7a44b4625fcd87a69419b0ea82d2c3516f967/libkern/mochi/mochi_security.c#L1-L12)
  model an environment without entitlements. [GraphyxOS](https://github.com/ayeed-xec/GraphyxOS/blob/282262e1f1afcbc7397b7134922d9b944d071d31/Kernel/Extensions/Image4/src/Image4Support.c#L406-L440)
  leaves context adjustment empty. None supplies the missing V2 provider.

Before building a collection with a future candidate, verify its provenance,
matching ABI, startup order and actual policy enforcement. Validate signed
fixtures with known typed entitlements, rejection of tampered signatures
and mismatched entitlement blobs, and invalidation across exec. No candidate
from this review was added to the kernel or collection.
