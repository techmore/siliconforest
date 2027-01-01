# SPDX-License-Identifier: MIT
let
  lab = import ./default.nix;
  base = import ../../../release/base-tree.nix { system = builtins.currentSystem; };
in lab.overrideAttrs (old: {
  name = "siliconforest-t6000-entitlement-denial-objects";
  postPatch = old.postPatch + ''
    cd src/Kernel/xnu
    substituteInPlace CMakeLists.txt --replace-fail '-C <SOURCE_DIR> install ARCH_CONFIGS=' '-C <SOURCE_DIR> build ARCH_CONFIGS='
    substituteInPlace Makefile --replace-fail 'COMP_SUBDIRS_ARM64 = $(ALL_SUBDIRS)' 'COMP_SUBDIRS_ARM64 = bsd'
    substituteInPlace makedefs/MakeInc.kernel --replace-fail 'do_build_all:: do_build_kernel' '# object test only'
    substituteInPlace makedefs/MakeInc.kernel --replace-fail 'do_build_all:: do_build_compile_commands_json' '# no kernel-wide file lists'
    substituteInPlace bsd/conf/Makefile.template --replace-fail 'do_all: $(COMPONENT).filelist' 'do_all: mach_loader.o ubc_subr.o'
    cd ../../..
  '';
  installPhase = ''
    mkdir "$out"
    for f in mach_loader.o ubc_subr.o; do
      src=$(find build-nix -path "*/DEVELOPMENT_ARM64_T6000/*/$f" -type f)
      test -s "$src"
      cp "$src" "$out/$f"
      ${base.pkgs.llvmPackages_21.llvm}/bin/llvm-nm "$src" > "$out/$f.nm"
      grep -q ' U _amfi$' "$out/$f.nm"
      grep -q ' U _libCoreEntitlements$' "$out/$f.nm"
      grep -aq 'missing AMFI/CoreEntitlements provider' "$src"
    done
  '';
  dontFixup = true;
})
