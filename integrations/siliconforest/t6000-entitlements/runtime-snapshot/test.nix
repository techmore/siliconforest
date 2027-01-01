# SPDX-License-Identifier: MIT
# Host tests. Optional: --argstr image /nix/store/.../sbin/launchd
{ image ? null }:
let
  inherit (import ../../../../release/base-tree.nix { system = builtins.currentSystem; }) pkgs;
  source = pkgs.lib.fileset.toSource {
    root = ../.;
    fileset = pkgs.lib.fileset.unions [ ../claims ../runtime-policy ../runtime-context ./. ];
  };
in pkgs.runCommandCC "siliconforest-t6000-snapshot-tests" {
  nativeBuildInputs = [ pkgs.python3 pkgs.openssl ];
  buildInputs = [ pkgs.openssl ];
} ''
  export PYTHONDONTWRITEBYTECODE=1
  ${pkgs.lib.optionalString (image != null) "export SF_IMAGE=${builtins.storePath image}"}
  python3 ${source}/runtime-snapshot/test/test_host.py -v 2>&1 | tee "$out"
''
