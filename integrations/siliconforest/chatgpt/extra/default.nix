# SPDX-License-Identifier: MIT
# Follow release/packages.nix for the build host, retaining the Cocoa pin.
{ system ? builtins.currentSystem, security ? null }:
let
  base = import ../../../../release/base-tree.nix { inherit system; };
  cocoa = builtins.scopedImport { import = recipe; } ../../../../release/cocoa-base.nix;
  recipe = path:
    if path == ../../../../release/base.nix then base
    else if path == ../../../../release/cocoa-base.nix then cocoa
    else if path == ../../../../release/base-tree.nix then args: import path (args // { inherit system; })
    else if base.pkgs.lib.hasPrefix "${toString ../../.}/" (toString path)
    then builtins.scopedImport { import = recipe; } path
    else import path;
in recipe ./build.nix { inherit security; }
