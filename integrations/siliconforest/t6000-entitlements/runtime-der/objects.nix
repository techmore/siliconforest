# SPDX-License-Identifier: MIT
(import ../runtime-validation/objects.nix {}).overrideAttrs (old: {
  name = "siliconforest-t6000-der-objects";
  postPatch = old.postPatch + ''
    d=src/Kernel/xnu/bsd/kern
    cp ${./lookup.h} "$d/lookup.h"
    cp ${./lookup.inc} "$d/sf_der.inc"
    printf '\n#include "sf_der.inc"\n' >> "$d/ubc_subr.c"
  '';
  installPhase = old.installPhase + ''
    grep -q ' T _sf_der_lookup$' "$out/ubc_subr.o.nm"
  '';
})
