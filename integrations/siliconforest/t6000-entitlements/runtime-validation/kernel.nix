# Offline link test only. Keeps the denial guard and both empty pin lists.
# Nothing registers a provider or calls the verifier.
(import ../runtime-queries/kernel.nix).overrideAttrs (old: {
  name = "siliconforest-t6000-dylinker-lab";
  postPatch = old.postPatch + ''
    d=src/Kernel/xnu/bsd/kern
    cp ${./sf_dylinker.h} "$d/sf_dylinker.h"
    cp ${./sf_dylinker.inc} "$d/sf_dylinker.inc"
    printf '\n#include "sf_dylinker.inc"\n' >> "$d/ubc_subr.c"
  '';
  postInstall = old.postInstall + ''
    grep -E ' F __TEXT_EXEC,__text _sf_dylinker_identity_verified$' runtime-sections
  '';
})
