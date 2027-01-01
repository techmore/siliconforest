# Offline link test only. Keeps the denial guard and both empty pin lists.
# No provider registration.
(import ../runtime-queries/kernel.nix).overrideAttrs (old: {
  name = "siliconforest-t6000-dylinker-lab";
  postPatch = old.postPatch + ''
    d=src/Kernel/xnu/bsd/kern
    sed -i '/^#include "sf_snapshot.inc"/i #define SF_VALIDATE_DYLINKER 1' "$d/ubc_subr.c"
    grep -qx '#define SF_VALIDATE_DYLINKER 1' "$d/ubc_subr.c"
    cp ${./sf_dylinker.h} "$d/sf_dylinker.h"
    cp ${./sf_dylinker.inc} "$d/sf_dylinker.inc"
    printf '\n#include "sf_dylinker.inc"\n' >> "$d/ubc_subr.c"
  '';
  postInstall = old.postInstall + ''
    grep -E ' F __TEXT_EXEC,__text _sf_dylinker_identity_verified$' runtime-sections
  '';
})
