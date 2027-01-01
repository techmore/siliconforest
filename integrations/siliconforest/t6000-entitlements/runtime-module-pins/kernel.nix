# Lab-only composition. The pin source is always the empty default, never
# the synthetic object target. Keep the provider denial in place.
let
  lab = import ../runtime-snapshot/readonly.nix;
  objects = import ./objects.nix {};
  inherit (import ../../../../release/base-tree.nix { system = builtins.currentSystem; }) pkgs;
in lab.overrideAttrs (old: {
  name = "siliconforest-t6000-cache-snapshot-lab";
  patches = old.patches ++ [ ../runtime-cache/runtime-init.patch ];
  postPatch = old.postPatch + ''
    d=src/Kernel/xnu/bsd/kern
    cp ${../runtime-cache/cache.h} "$d/sf_cache.h"
    sed 's/"cache.h"/"sf_cache.h"/' ${../runtime-cache/cache.inc} > "$d/sf_cache.inc"
    cp ${../runtime-cache/kernel.inc} "$d/sf_cache_kernel.inc"
    cp ${./module_pins.inc} "$d/sf_module_pins.inc"
    cp ${objects}/sf_module_pins.h "$d/sf_module_pins.h"
    grep -qx '#define SF_MODULE_PINS_COUNT 0' "$d/sf_module_pins.h"
    printf '\n#include "sf_cache_kernel.inc"\n#include "sf_module_pins.inc"\n' >> "$d/kern_trustcache.c"
  '';
  postInstall = old.postInstall + ''
    ${pkgs.llvmPackages_21.llvm}/bin/llvm-nm "$out/System/Library/Kernels/kernel.development.t6000" > "$out/runtime-symbols"
    ${pkgs.llvmPackages_21.llvm}/bin/llvm-objdump --syms "$out/System/Library/Kernels/kernel.development.t6000" > runtime-sections
    for sym in sf_trusted_module_pins sf_tc_load_module sf_tc_query sf_trusted_snapshot sf_trust_cache_runtime_init; do
      grep -E " F __TEXT_EXEC,__text _$sym$" runtime-sections
    done
    if grep -E ' U _sf_|_sf_test_module_pins_must_not_link' "$out/runtime-symbols"; then exit 1; fi
  '';
})
