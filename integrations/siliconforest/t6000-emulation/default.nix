let
  base = import ../../../release/base-tree.nix { system = "aarch64-linux"; };
  inherit (base) pkgs;
  diagnostic = import ../t6000-stage;
  inherit (import ../../../release/boot-stages.nix { inherit base; }) stage1;
in pkgs.runCommand "siliconforest-j314s-emulation.json" {
  nativeBuildInputs = [ pkgs.python3 pkgs.qemu pkgs.llvmPackages_21.clang-unwrapped
                        pkgs.llvmPackages_21.llvm ];
} ''
  mkdir -p sf/t6000-emulation sf/t6000-stage sf/m1-native-boot/b1
  cp ${./run.py} sf/t6000-emulation/run.py
  cp ${./harness.S} sf/t6000-emulation/harness.S
  cp ${../t6000-stage/verify.py} sf/t6000-stage/verify.py
  cp ${../t6000-stage/test_stage.py} sf/t6000-stage/test_stage.py
  cp ${../m1-native-boot/b1/test_b1.py} sf/m1-native-boot/b1/test_b1.py
  cp ${../m1-native-boot/b1/pdsf_pack.py} sf/m1-native-boot/b1/pdsf_pack.py
  python3 -B sf/t6000-emulation/run.py ${diagnostic} --stage1 ${stage1}/sf-stage1.bin > "$out"
''
