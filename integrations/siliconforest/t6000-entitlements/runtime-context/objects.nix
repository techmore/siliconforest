# SPDX-License-Identifier: MIT
let
  objects = import ../objects.nix;
in objects.overrideAttrs (old: {
  name = "siliconforest-t6000-no-claims-objects";
  postPatch = old.postPatch + ''
    d=src/Kernel/xnu/bsd/kern
    cp ${./context.h} "$d/context.h"
    cp ${../runtime-policy/policy.h} "$d/policy.h"
    cp ${../claims/claims.h} "$d/claims.h"
    cp ${../claims/claims.c} "$d/sf_claims.inc"
    cp ${./context.inc} "$d/sf_no_claims.inc"
    printf '\n#include "sf_claims.inc"\n#include "sf_no_claims.inc"\n' >> "$d/ubc_subr.c"
  '';
  installPhase = old.installPhase + ''
    grep -q ' T _sf_adjust_no_claims$' "$out/ubc_subr.o.nm"
    grep -q ' T _sf_inspect_claims$' "$out/ubc_subr.o.nm"
    grep -q ' U _sf_context_identity_verified$' "$out/ubc_subr.o.nm"
  '';
})
