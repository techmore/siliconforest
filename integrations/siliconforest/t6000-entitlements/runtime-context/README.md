# T6000 no-claims context callback

Run `nix-build --no-out-link --option substitute false objects.nix` on the
ARM64 lab host. This compiles the callback and the [claims parser](../claims)
in the actual XNU UBC translation unit, checks the callback type against
`OSEntitlements_adjustContext` and checks the reference to the separate
[policy verifier](../runtime-policy/policy.h). This is an object test only.
It does not register callbacks, link a kernel or modify any default build.

In the pinned `bsd/kern/ubc_subr.c`, the single call to
`accelerate_entitlement_queries` in `ubc_cs_blob_add` follows the successful
`mac_vnode_check_signature` branch and the auxiliary blob checks. A build
without CONFIG_MACF always denies. A successful MAC framework return alone
cannot prove that a policy enforced authentication. The callback therefore
requires `sf_context_identity_verified(blob)` to independently verify the
original immutable image against an authenticated reference and confirm
an enforcing MAC check for this exact blob. Missing proof must fail. The
object deliberately imports that verifier and cannot link without it.

Only an unmodified, non-platform, 4 KiB page, SHA-256, ad-hoc linker
signature with a single CodeDirectory and zero special slots is in scope.
The caller must supply a live, XNU-validated code blob. The callback rejects
reconstituted signatures, an entitlement object, XML/DER, monitor contexts,
extra flags or an absent verifier result. A successful result means only
that there is no entitlement state to adjust. It grants no claims and does
not supply a CoreEntitlements table, signing identity or trust root.
