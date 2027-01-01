# SPDX-License-Identifier: MIT
(import ../objects.nix).overrideAttrs (old: {
  name = "siliconforest-t6000-policy-objects";
  postPatch = old.postPatch + ''
    d=src/Kernel/xnu/bsd/kern
    cp ${./policy.h} "$d/policy.h"
    cp ${./mac.h} "$d/mac.h"
    cp ${./trust.h} "$d/trust.h"
    cp ${./match.h} "$d/match.h"
    cp ${./policy.inc} "$d/sf_policy.inc"
    cp ${../claims/claims.h} "$d/claims.h"
    cp ${../claims/claims.c} "$d/sf_claims.inc"
    printf '\n#include "sf_claims.inc"\n#include "sf_policy.inc"\n' >> "$d/ubc_subr.c"
  '';
  installPhase = old.installPhase + ''
    grep -q ' T _sf_check_signature$' "$out/ubc_subr.o.nm"
    grep -q ' T _sf_context_identity_verified$' "$out/ubc_subr.o.nm"
    grep -q ' U _sf_trusted_snapshot$' "$out/ubc_subr.o.nm"
  '';
})
