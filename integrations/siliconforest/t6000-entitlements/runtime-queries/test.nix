# SPDX-License-Identifier: MIT
# Host tests, with XNU functions taken from the pinned source.
let
  inherit (import ../../../../release/base-tree.nix { system = builtins.currentSystem; }) pkgs;
  source = pkgs.lib.fileset.toSource {
    root = ../.;
    fileset = pkgs.lib.fileset.unions [ ../claims ../runtime-policy ../runtime-context ../runtime-snapshot ./. ];
  };
in pkgs.runCommandCC "siliconforest-t6000-query-tests" {
  nativeBuildInputs = [ pkgs.python3 ];
  buildInputs = [ pkgs.openssl ];
  XNU = "${(import ../objects.nix).src}/src/Kernel/xnu";
} ''
  export PYTHONDONTWRITEBYTECODE=1
  python3 ${source}/runtime-queries/test/test_host.py -v 2>&1 | tee "$out"
''
