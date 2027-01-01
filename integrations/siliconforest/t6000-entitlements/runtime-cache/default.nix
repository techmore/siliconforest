# SPDX-License-Identifier: MIT
# Object test in the real T6000 XNU unit. Links no kernel, registers nothing.
let
  lab = import ../objects.nix;
  inherit (import ../../../../release/base-tree.nix { system = builtins.currentSystem; }) pkgs;
in lab.overrideAttrs (old: {
  name = "siliconforest-t6000-trust-cache-objects";
  patches = old.patches ++ [ ./runtime-init.patch ];
  postPatch = old.postPatch + ''
    d=src/Kernel/xnu/bsd/kern
    cp ${./cache.h} "$d/sf_cache.h"
    sed 's/"cache.h"/"sf_cache.h"/' ${./cache.inc} > "$d/sf_cache.inc"
    cp ${./kernel.inc} "$d/sf_cache_kernel.inc"
    printf '\n#include "sf_cache_kernel.inc"\n' >> "$d/kern_trustcache.c"
    substituteInPlace src/Kernel/xnu/bsd/conf/Makefile.template --replace-fail \
      'do_all: mach_loader.o ubc_subr.o' 'do_all: kern_trustcache.o'
  '';
  installPhase = ''
    mkdir "$out"
    obj=$(find build-nix -path '*/DEVELOPMENT_ARM64_T6000/*/kern_trustcache.o' -type f)
    test -s "$obj"
    cp "$obj" "$out/"
    nm=${pkgs.llvmPackages_21.llvm}/bin/llvm-nm
    objdump=${pkgs.llvmPackages_21.llvm}/bin/llvm-objdump
    "$nm" "$obj" > "$out/symbols"
    "$objdump" -dr "$obj" > "$out/disassembly"
    "$objdump" --syms "$obj" > "$out/sections"
    for f in sf_trust_cache_runtime_init sf_tc_load_module sf_tc_query \
      sf_tc_check_uuid sf_tc_get_capabilities sf_tc_token_type \
      sf_tc_token_flags sf_tc_token_hash_type sf_tc_get_module sf_tc_get_uuid \
      sf_tc_token_uuid sf_tc_token_capabilities; do
      grep -q " T _$f\$" "$out/symbols"
    done
    # The pin source must stay the only unresolved lab symbol.
    test "$(grep -E ' U _sf_' "$out/symbols" | awk '{print $2}')" = _sf_trusted_module_pins
    # errexit ignores a bare "! grep".
    if grep -E '_amfi_[a-z_]*register$' "$out/symbols"; then exit 1; fi
    # State belongs to the section that XNU write-protects at lockdown.
    grep -E '__DATA_CONST,__const_late|__DATA,__const' "$out/sections" | grep -q ' _sf_tc_state$'
  '';
})
