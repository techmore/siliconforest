# SPDX-License-Identifier: MIT
# Compile probe for the real AMCC translation unit in the T6000 kernel.
# No special board flags. All original protection settings must remain active.
{ selection }:
assert builtins.hashFile "sha256" selection == "58d2b5a0850c5909d8735333a2b29497cf1f97a40bfcdb9545ccec987a85c91e";
let
  base = import ../../../release/base-tree.nix { system = "aarch64-linux"; };
  # Reuse the lab kernel series with the existing ARM64 Linux build packages.
  build = builtins.scopedImport {
    import = path: if toString path == toString ../rebase/pd.nix
      then base // { pd = base.pd // { packages = base.pd.packages // {
        x86_64-linux = base.pd.packages.aarch64-linux;
      }; }; }
      else import path;
  } ../rebase/kernel.nix {};
  kernel = build.overrideAttrs (old: {
    patches = old.patches ++ [ selection ];
    configurePhase = builtins.replaceStrings [ "MACHINE_CONFIG=T8103" ] [ "MACHINE_CONFIG=T6000" ] old.configurePhase;
  });
in
assert builtins.match ".*MACHINE_CONFIG=T6000.*" kernel.configurePhase != null;
kernel.overrideAttrs (old: {
  name = "siliconforest-t6000-amcc-object";
  postPatch = (old.postPatch or "") + ''
    cd src/Kernel/xnu
    cp ${./ctrr_registers.h} osfmk/arm64/ctrr_registers.h
    substituteInPlace osfmk/arm64/amcc_rorgn.c --replace-fail '#include <memmap_types.h>' '#include "ctrr_registers.h"'
    substituteInPlace CMakeLists.txt --replace-fail '-C <SOURCE_DIR> install ARCH_CONFIGS=' '-C <SOURCE_DIR> build ARCH_CONFIGS='
    substituteInPlace Makefile --replace-fail 'COMP_SUBDIRS_ARM64 = $(ALL_SUBDIRS)' 'COMP_SUBDIRS_ARM64 = osfmk'
    substituteInPlace makedefs/MakeInc.kernel --replace-fail 'do_build_all:: do_build_kernel' '# omitted for object probe'
    substituteInPlace makedefs/MakeInc.kernel --replace-fail 'do_build_all:: do_build_compile_commands_json' '# no kernel-wide file lists'
    substituteInPlace osfmk/conf/Makefile.template --replace-fail 'do_all: $(COMPONENT).filelist' 'do_all: amcc_rorgn.o'
    cd ../../..
  '';
  installPhase = ''
    mkdir "$out"
    src=$(find build-nix -path "*/DEVELOPMENT_ARM64_T6000/*/amcc_rorgn.o" -type f)
    test -s "$src"
    cp "$src" "$out/amcc_rorgn.o"
  '';
  dontFixup = true;
})
