let
  base = import ../../../release/base-tree.nix { system = "aarch64-linux"; };
  inherit (base) pkgs sources;
in pkgs.mkShell {
  packages = [ pkgs.python3 pkgs.git pkgs.llvmPackages_21.clang ];
  SF_M1N1 = sources.m1n1.outPath;
}
