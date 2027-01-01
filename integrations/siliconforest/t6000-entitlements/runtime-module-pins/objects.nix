# SPDX-License-Identifier: MIT
# Object check in the real T6000 kern_trustcache.c. Links and registers nothing.
# testPolicy replaces the reviewed policy.json and makes the object unlinkable.
{ manifest ? null, signature ? null, testPolicy ? null }:
let
  inherit (import ../../../../release/base-tree.nix { system = builtins.currentSystem; }) pkgs;
  inherit (pkgs) lib;
  generator = lib.fileset.toSource {
    root = ./.;
    fileset = lib.fileset.unions [ ./make_module_pins.py ./policy.json ];
  };
  option = name: value: lib.optionalString (value != null) "--${name} ${value}";
  test = testPolicy != null;
  pins = pkgs.runCommand "siliconforest-t6000-module-pins${lib.optionalString test "-TEST-ONLY"}.h" {} ''
    ${pkgs.python3}/bin/python3 -B ${generator}/make_module_pins.py "$out" \
      --openssl ${pkgs.openssl.bin}/bin/openssl \
      ${option "manifest" manifest} ${option "signature" signature} ${option "test-policy" testPolicy}
  '';
  unresolved = ''test "$(grep -E ' U _sf_' "$out/symbols" | awk '{print $2}')" = _sf_trusted_module_pins'';
in (import ../runtime-cache/default.nix).overrideAttrs (old:
  # The older check wants the symbol missing. Here it must be defined.
  assert lib.hasInfix unresolved old.installPhase;
  {
  name = "siliconforest-t6000-module-pin-objects${lib.optionalString test "-TEST-ONLY"}";
  postPatch = old.postPatch + ''
    d=src/Kernel/xnu/bsd/kern
    cp ${./module_pins.inc} "$d/sf_module_pins.inc"
    cp ${pins} "$d/sf_module_pins.h"
    printf '\n#include "sf_module_pins.inc"\n' >> "$d/kern_trustcache.c"
  '';
  installPhase = builtins.replaceStrings [ unresolved ] [ ''
    grep -q ' T _sf_trusted_module_pins$' "$out/symbols"
    # Only synthetic pins may leave a symbol undefined, which blocks linking.
    undefined=$(grep -E ' U _sf_' "$out/symbols" | awk '{print $2}' || true)
    test "$undefined" = "${lib.optionalString test "_sf_test_module_pins_must_not_link"}"
  '' ] old.installPhase + ''
    cp ${pins} "$out/sf_module_pins.h"
    # Pin data must be constant, never in a writable section.
    if grep -E '_sf_module_pin(_table|_list)$' "$out/sections" | grep -vE '__(TEXT|DATA),__const'; then
      exit 1
    fi
    if grep -q '^#define SF_MODULE_PINS_COUNT 0$' "$out/sf_module_pins.h"; then
      if grep -E '_sf_module_pin(_table|_list)$' "$out/symbols"; then exit 1; fi
    else
      test "$(grep -cE ' _sf_module_pin(_table|_list)$' "$out/symbols")" = 2
    fi
  '';
})
