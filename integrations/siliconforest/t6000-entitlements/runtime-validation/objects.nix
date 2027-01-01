# SPDX-License-Identifier: MIT
# Object check only, in the enforced snapshot variant. Check the additional signature veto.
{ manifest ? null, signature ? null, publicKey ? null }:
let
  inherit (import ../../../../release/base-tree.nix { system = builtins.currentSystem; }) pkgs;
in (import ../runtime-snapshot/enforced.nix { inherit manifest signature publicKey; }).overrideAttrs (old: {
  name = "siliconforest-t6000-dylinker-objects";
  postPatch = old.postPatch + ''
    d=src/Kernel/xnu/bsd/kern
    cp ${../runtime-cache/cache.h} "$d/sf_cache.h"
    sed -i '/^#include "sf_snapshot.inc"/i #define SF_VALIDATE_DYLINKER 1' "$d/ubc_subr.c"
    grep -qx '#define SF_VALIDATE_DYLINKER 1' "$d/ubc_subr.c"
    cp ${./sf_dylinker.h} "$d/sf_dylinker.h"
    cp ${./sf_dylinker.inc} "$d/sf_dylinker.inc"
    printf '\n#include "sf_dylinker.inc"\n' >> "$d/ubc_subr.c"
    # Pinned facts that the verifier relies on and cannot express in C.
    grep -qx '#define DEFAULT_DYLD_PATH "/usr/lib/dyld"' "$d/mach_loader.c"
    printf '%s\n' '_Static_assert(__builtin_offsetof(arm_thread_state64_t, pc) == 8 * SF_DYLINKER_PC, "pc");' \
      '_Static_assert(sizeof(arm_thread_state64_t) == 8 * SF_DYLINKER_REGS, "thread state");' >> "$d/ubc_subr.c"
  '';
  # The older check allows no undefined sf_ symbol. Allow exactly the trust
  # cache runtime, which lives in kern_trustcache.o.
  installPhase =
    let none = "if grep ' U _sf_' \"$out/ubc_subr.o.nm\"; then exit 1; fi";
        previous = "grep -v ' U _sf_trusted_snapshot$'";
    in assert pkgs.lib.hasInfix none old.installPhase && pkgs.lib.hasInfix previous old.installPhase;
    builtins.replaceStrings [ none previous ] [ ''
      undefined=$(grep ' U _sf_' "$out/ubc_subr.o.nm" | awk '{print $2}' | sort | tr '\n' ' ')
      echo "undefined: $undefined"
      test "$undefined" = '_sf_tc_load_module _sf_tc_query _sf_tc_token_flags _sf_tc_token_hash_type _sf_tc_token_type '
    '' "grep -Ev ' U _sf_tc_(load_module|query|token_flags|token_hash_type|token_type)$'" ] old.installPhase + ''
    nm="$out/ubc_subr.o.nm"
    grep -q ' T _sf_dylinker_identity_verified$' "$nm"
    if grep -E '_amfi_[a-z_]*register$|_mac_policy_register$' "$nm"; then exit 1; fi
    ${pkgs.llvmPackages_21.llvm}/bin/llvm-objdump -dr --no-show-raw-insn "$out/ubc_subr.o" > "$out/ubc_subr.s"
    grep -E 'RELOC.*_sf_dylinker_identity_verified' "$out/ubc_subr.s"
  '';
})
