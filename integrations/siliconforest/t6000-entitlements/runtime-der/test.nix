# SPDX-License-Identifier: MIT
{ launchd, rcodesign }:
let
  inherit (import ../../../../release/base-tree.nix { system = builtins.currentSystem; }) pkgs;
in pkgs.runCommandCC "siliconforest-t6000-der-tests" {
  nativeBuildInputs = [ pkgs.python3 (builtins.storePath rcodesign) ];
  buildInputs = [ pkgs.openssl ];
  XNU = "${(import ../objects.nix).src}/src/Kernel/xnu";
} ''
  python3 -B ${./.}/test.py "${builtins.storePath launchd}" > "$out"
''
