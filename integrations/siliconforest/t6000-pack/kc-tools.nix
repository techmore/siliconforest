# SPDX-License-Identifier: MIT
# Same locked source and ARM64 __TEXT fix as m1-bringup, built for this host.
let
  system = builtins.currentSystem;
  base = import ../../../release/base-tree.nix { inherit system; };
in
base.pd.inputs.kc-tools.packages.${system}.default.overrideAttrs (old: {
  pname = "kc-tools-arm64-text-fixed";
  patches = (old.patches or []) ++ [ ../m1-bringup/kc-tools-arm64-text.patch ./codeless.patch ];
})
