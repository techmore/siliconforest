# SPDX-License-Identifier: MIT
# Object check only, in the enforced snapshot variant. Registers nothing.
{ manifest ? null, signature ? null, publicKey ? null }:
let
  inherit (import ../../../../release/base-tree.nix { system = builtins.currentSystem; }) pkgs;
in (import ../runtime-snapshot/enforced.nix { inherit manifest signature publicKey; }).overrideAttrs (old: {
  name = "siliconforest-t6000-query-objects";
  postPatch = old.postPatch + ''
    d=src/Kernel/xnu/bsd/kern
    cp ${./sf_queries.h} "$d/sf_queries.h"
    cp ${./sf_queries.inc} "$d/sf_queries.inc"
    printf '\n#include "sf_queries.inc"\n' >> "$d/ubc_subr.c"
  '';
  installPhase = old.installPhase + ''
    nm="$out/ubc_subr.o.nm"
    for s in query_entitlement_boolean query_entitlement_string copy_entitlement \
      entitlements_invalidate entitlements_as_dictionary \
      entitlements_get_transmuted entitlements_get_xml; do
      grep -q " T _sf_$s$" "$nm"
    done
    # errexit ignores a bare "! grep".
    if grep ' U _sf_' "$nm"; then exit 1; fi
    if grep -E '_amfi_[a-z_]*register$' "$nm"; then exit 1; fi
    ${pkgs.llvmPackages_21.llvm}/bin/llvm-objdump -dr --no-show-raw-insn \
      "$out/ubc_subr.o" > "$out/ubc_subr.s"
    # Queries must never do file I/O or hash.
    sed -n '/^[0-9a-f]* <_sf_\(query\|copy\)_\|^[0-9a-f]* <_sf_find_claim/,/^$/p' \
      "$out/ubc_subr.s" > "$out/queries.s"
    grep -q '_vnode_hold_smr' "$out/queries.s"
    if grep -E '_(vn_rdwr|SHA256_Update|kalloc[a-z_]*)' "$out/queries.s"; then exit 1; fi
  '';
})
