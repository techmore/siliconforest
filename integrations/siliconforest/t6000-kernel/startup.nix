# SPDX-License-Identifier: MIT
# Offline object probe only. No kernel link or installation target.
{ selection, console, consoleFlag }:
let
  base = import ../../../release/base-tree.nix { system = "aarch64-linux"; };
  kernel = base.pd.packages.aarch64-linux.kernel-arm64-t8103-debug;
  config = "-DSILICONFOREST_XNU_KERNEL_CONFIG=";
  machine = "-DSILICONFOREST_ARM64_MACHINE_CONFIG=";
in
assert builtins.hashFile "sha256" selection == "58d2b5a0850c5909d8735333a2b29497cf1f97a40bfcdb9545ccec987a85c91e";
assert builtins.hashFile "sha256" console == "f39e3e61b8cc3ed3dcd80647c35c80d7976942500cadeee9caee40496580bfc9";
assert builtins.hashString "sha256" consoleFlag == "08a4b9124ee93f717fdc8ee86461cb452e14560e69fc9afc865b9c2cea4d2946";
kernel.overrideAttrs (old: {
  name = "siliconforest-t6000-startup-object";
  patches = (old.patches or []) ++ [
    ../m1-bringup/kernel-patches-tip/0001-xnu-m1-bringup-on-upstream-t8103.patch
    ../m1-dcp/kernel-patches/0004-xnu-t8103-may-be-built-as-development.patch
    ../m1-smp/kernel-patches/0001-xnu-applearmsmp-pass-reset-vector-to-iopmgr.patch
    ../m1-smp/kernel-patches-tip/0003-xnu-park-offline-cores-idle-accounting-deep-idle.patch
    selection console ./board-probe.patch
  ];
  postPatch = (old.postPatch or "") + ''
    cd src/Kernel/xnu
    sed -i '/^MACHINE_FLAGS_ARM64_T6000 = /s/$/ -DSF_T6000_BOARD_PROBE=1 -D${consoleFlag}=1/' cmake/MakeInc.def.in
    # Use XNU's own setup, exported headers, doconf, genassym and assembler rules.
    substituteInPlace CMakeLists.txt --replace-fail '-C <SOURCE_DIR> install ARCH_CONFIGS=' '-C <SOURCE_DIR> build ARCH_CONFIGS='
    substituteInPlace Makefile --replace-fail 'COMP_SUBDIRS_ARM64 = $(ALL_SUBDIRS)' 'COMP_SUBDIRS_ARM64 = osfmk'
    substituteInPlace makedefs/MakeInc.kernel --replace-fail 'do_build_all:: do_build_kernel' '# omitted for object probe'
    substituteInPlace makedefs/MakeInc.kernel --replace-fail 'do_build_all:: do_build_compile_commands_json' '# no kernel-wide file lists'
    substituteInPlace osfmk/conf/Makefile.template --replace-fail 'do_all: $(COMPONENT).filelist' 'do_all: start.o'
    cd ../../..
  '';
  configurePhase = assert base.pkgs.lib.hasInfix (machine + "T8103") old.configurePhase;
    builtins.replaceStrings [ (machine + "T8103") (config + "DEBUG") ]
      [ (machine + "T6000") (config + "DEVELOPMENT") ] old.configurePhase;
  installPhase = ''
    mkdir "$out"
    for f in start.o assym.s; do
      src=$(find build-nix -path "*/DEVELOPMENT_ARM64_T6000/*/$f" -type f)
      test -s "$src"
      cp "$src" "$out/$f"
    done
    grep -q '^#define BA_PHYS_BASE ' "$out/assym.s"
    grep -q '^#define CPU_DATA_ENTRIES ' "$out/assym.s"
    ${base.pkgs.llvmPackages_21.llvm}/bin/llvm-nm "$out/start.o" > "$out/symbols"
    grep -q ' T __start$' "$out/symbols"
    grep -q ' U _arm_init$' "$out/symbols"
    ${base.pkgs.llvmPackages_21.llvm}/bin/llvm-objdump -d "$out/start.o" > "$out/disassembly"
    grep -A1 '#0x9b200000' "$out/disassembly" | grep -q 'movk.*#0x3, lsl #32'
    if grep -q '#0x35200000' "$out/disassembly"; then exit 1; fi
  '';
  dontFixup = true;
})
