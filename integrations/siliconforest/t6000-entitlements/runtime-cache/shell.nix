# SPDX-License-Identifier: MIT
# Host tools for test_cache.py.
let
  inherit (import ../../../../release/base-tree.nix { system = builtins.currentSystem; }) pkgs;
in pkgs.mkShell { packages = [ pkgs.openssl pkgs.python3 ]; }
