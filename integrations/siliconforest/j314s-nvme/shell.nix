# SPDX-License-Identifier: MIT
let
  base = import ../../../release/base-tree.nix { system = "aarch64-linux"; };
  inherit (base) pkgs sources;
  lock = builtins.fromJSON (builtins.readFile ../../../sources.lock);
in pkgs.mkShell {
  packages = [
    (import ../../../release/rust.nix { inherit pkgs; })
    pkgs.python3 pkgs.git pkgs.llvmPackages_21.clang
  ];
  SF_M1N1 = sources.m1n1.outPath;
  SF_CARGO_DEPS = pkgs.rustPlatform.importCargoLock {
    lockFile = sources.m1n1.outPath + "/rust/Cargo.lock";
    outputHashes."fatfs-0.4.0" = lock.sources.fatfs.narHash;
  };
}
