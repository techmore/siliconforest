# SPDX-License-Identifier: MIT
# Relocatable object only. The remaining undefined names must be resolved
# by the real kernel link. No host SDK, generated providers or entry point.
{ selection }:
let
  base = import ../../../../release/base-tree.nix { system = "aarch64-linux"; };
  input = import ./consumers.nix { inherit selection; };
  ld = base.pd.packages.aarch64-linux.native-ld;
  llvm = base.pkgs.llvmPackages_21.llvm;
in base.pkgs.runCommand "siliconforest-t6000-ce-partial-link" {} ''
  set -euo pipefail
  export LC_ALL=C
  mkdir "$out"
  a=${input}/vfs_bio.o
  b=${input}/IOKitBSDInit.cpo
  obj="$out/ce-consumers.o"
  ${ld}/bin/ld -r -Z -keep_private_externs -arch arm64 \
    -platform_version macos 26.5 26.5 -o "$obj" "$a" "$b"

  nm=${llvm}/bin/llvm-nm
  for f in "$a" "$b"; do
    "$nm" -gUj "$f" >> inputs.defined
    "$nm" -guj "$f" >> inputs.undefined
  done
  sort -u inputs.defined > expected.defined
  sort -u inputs.undefined > imports
  comm -23 imports expected.defined > expected.undefined
  "$nm" -gUj "$obj" | sort -u > "$out/defined.txt"
  "$nm" -guj "$obj" | sort -u > "$out/undefined.txt"
  diff -u expected.defined "$out/defined.txt"
  diff -u expected.undefined "$out/undefined.txt"
  grep -Fxq _bufinit "$out/defined.txt"
  grep -Fxq _IOFindBSDRoot "$out/defined.txt"
  grep -Fxq _gIOPolledCoreFileGrp "$out/defined.txt"
  grep -Fxq _panic "$out/undefined.txt"
  ${llvm}/bin/llvm-objdump --macho --private-headers "$obj" > "$out/headers.txt"
  grep -Eq 'MH_MAGIC_64 +ARM64 +ALL +0x00 +OBJECT ' "$out/headers.txt"
  grep -Eq '^ +nreloc +[1-9]' "$out/headers.txt"
  printf 'defined=%s\nundefined=%s\n' "$(wc -l < "$out/defined.txt")" \
    "$(wc -l < "$out/undefined.txt")" > "$out/counts.txt"
''
