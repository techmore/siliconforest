# SPDX-License-Identifier: MIT
# Object check only. With no arguments the pin list is empty and denies all.
{ manifest ? null, signature ? null, publicKey ? null }:
let
  inherit (import ../../../../release/base-tree.nix { system = builtins.currentSystem; }) pkgs;
  given = builtins.filter (x: x != null) [ manifest signature publicKey ];
  pins = pkgs.runCommand "siliconforest-t6000-snapshot-pins.h" {} ''
    ${pkgs.python3}/bin/python3 ${./make_pins.py} "$out" --openssl ${pkgs.openssl.bin}/bin/openssl \
      ${pkgs.lib.optionalString (given != []) "--manifest ${manifest} --signature ${signature} --key ${publicKey}"}
  '';
  unresolved = "grep -q ' U _sf_trusted_snapshot$' \"$out/ubc_subr.o.nm\"";
in assert builtins.length given == 0 || builtins.length given == 3;
(import ../runtime-objects.nix).overrideAttrs (old:
  # The older check wants the symbol missing. Here it must be defined.
  assert pkgs.lib.hasInfix unresolved old.installPhase;
  {
  name = "siliconforest-t6000-snapshot-objects";
  patches = old.patches ++ [ ./receipt.patch ];
  postPatch = old.postPatch + ''
    d=src/Kernel/xnu/bsd/kern
    cp ${./sf_snapshot.h} "$d/sf_snapshot.h"
    cp ${./sf_snapshot.inc} "$d/sf_snapshot.inc"
    cp ${pins} "$d/sf_pins.h"
    printf '\n#include "sf_snapshot.inc"\n' >> "$d/ubc_subr.c"
  '';
  installPhase = builtins.replaceStrings [ unresolved ]
    [ "grep -q ' T _sf_trusted_snapshot$' \"$out/ubc_subr.o.nm\"" ] old.installPhase + ''
    cp ${pins} "$out/sf_pins.h"
    for s in begin complete end; do
      grep -q " T _sf_mac_receipt_$s$" "$out/ubc_subr.o.nm"
    done
    if grep ' U _sf_' "$out/ubc_subr.o.nm"; then exit 1; fi
    # The MAC check must sit between opening and completing the receipt.
    ${pkgs.llvmPackages_21.llvm}/bin/llvm-objdump -dr --no-show-raw-insn \
      --disassemble-symbols=_ubc_cs_blob_add "$out/ubc_subr.o" > "$out/blob_add.s"
    order=$(grep -oE '_(sf_mac_receipt_(begin|complete)|mac_vnode_check_signature)>?$' "$out/blob_add.s" | tr -d '>' | uniq | tr '\n' ' ')
    echo "calls: $order"
    test "$order" = '_sf_mac_receipt_begin _mac_vnode_check_signature _sf_mac_receipt_complete '
    grep -qE '_sf_mac_receipt_end>?$' "$out/blob_add.s"
  '';
})
