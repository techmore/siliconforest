# SPDX-License-Identifier: MIT
# Host tests against pinned XNU headers and trust cache code.
# Optional: --argstr image /nix/store/.../usr/lib/dyld
{ image ? null }:
let
  inherit (import ../../../../release/base-tree.nix { system = builtins.currentSystem; }) pkgs;
  source = pkgs.lib.fileset.toSource {
    root = ../.;
    fileset = pkgs.lib.fileset.unions [ ../claims ../runtime-policy ../runtime-context ../runtime-snapshot ../runtime-cache ./. ];
  };
in pkgs.runCommandCC "siliconforest-t6000-dylinker-tests" {
  nativeBuildInputs = [ pkgs.python3 ];
  buildInputs = [ pkgs.openssl ];
  XNU = "${(import ../objects.nix).src}/src/Kernel/xnu";
} ''
  export PYTHONDONTWRITEBYTECODE=1
  ${pkgs.lib.optionalString (image != null) "export SF_IMAGE=${builtins.storePath image}"}
  python3 ${source}/runtime-validation/test/test_host.py -v 2>&1 | tee "$out"
''
