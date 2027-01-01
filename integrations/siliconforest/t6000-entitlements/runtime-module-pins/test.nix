# SPDX-License-Identifier: MIT
# Host tests. Signing keys are made and discarded inside the sandbox.
let
  inherit (import ../../../../release/base-tree.nix { system = builtins.currentSystem; }) pkgs;
  xnu = (import ../runtime-cache/default.nix).src;
  source = pkgs.lib.fileset.toSource {
    root = ../.;
    fileset = pkgs.lib.fileset.unions [ ../runtime-cache/cache.h ../runtime-cache/cache.inc ./. ];
  };
in pkgs.runCommandCC "siliconforest-t6000-module-pin-tests" {
  nativeBuildInputs = [ pkgs.python3 pkgs.openssl ];
  buildInputs = [ pkgs.openssl ];
  SF_TRUSTCACHE_HEADERS = "${xnu}/src/Kernel/xnu/EXTERNAL_HEADERS/TrustCache";
} ''
  python3 -B ${source}/runtime-module-pins/test_module_pins.py -v 2>&1 | tee "$out"
''
