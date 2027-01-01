# SPDX-License-Identifier: MIT
# Check callback composition in one XNU translation unit, without publishing
# a policy or supplying an unauthenticated trust source.
(import ./runtime-policy/objects.nix).overrideAttrs (old: {
  name = "siliconforest-t6000-runtime-objects";
  postPatch = old.postPatch + ''
    d=src/Kernel/xnu/bsd/kern
    cp ${./runtime-context/context.h} "$d/context.h"
    cp ${./runtime-context/context.inc} "$d/sf_no_claims.inc"
    printf '\n#include "sf_no_claims.inc"\n' >> "$d/ubc_subr.c"
  '';
  installPhase = old.installPhase + ''
    grep -q ' T _sf_adjust_no_claims$' "$out/ubc_subr.o.nm"
    grep -q ' T _sf_inspect_claims$' "$out/ubc_subr.o.nm"
    if grep -E ' U _sf_' "$out/ubc_subr.o.nm" | grep -v ' U _sf_trusted_snapshot$'; then
      exit 1
    fi
  '';
})
