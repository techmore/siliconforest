let
  base = import ../../../release/base-tree.nix { system = "aarch64-linux"; };
  inherit (base) pkgs;
in pkgs.mkShell {
  packages = [ pkgs.python3 pkgs.qemu pkgs.llvmPackages_21.clang-unwrapped
               pkgs.llvmPackages_21.lld pkgs.llvmPackages_21.llvm ];
}
