# SPDX-License-Identifier: MIT
# Fast regression check for the final padding object outside osfmk/bsd.
(import ./lab.nix).overrideAttrs (old: {
  name = "siliconforest-t6000-padding";
  postPatch = old.postPatch + ''
    cd src/Kernel/xnu
    substituteInPlace CMakeLists.txt --replace-fail '-C <SOURCE_DIR> install ARCH_CONFIGS=' '-C <SOURCE_DIR> build ARCH_CONFIGS='
    substituteInPlace Makefile --replace-fail 'COMP_SUBDIRS_ARM64 = $(ALL_SUBDIRS)' 'COMP_SUBDIRS_ARM64 = osfmk'
    substituteInPlace makedefs/MakeInc.kernel --replace-fail 'do_build_all:: do_build_kernel' 'do_build_all:: lastkerneldataconst.o' --replace-fail 'do_build_all:: do_build_compile_commands_json' '# skip database'
    substituteInPlace osfmk/conf/Makefile.template --replace-fail 'do_all: $(COMPONENT).filelist' 'do_all: start.o'
    cd ../../..
  '';
  installPhase = ''
    mkdir "$out"
    src=$(find build-nix -path '*/DEVELOPMENT_ARM64_T6000/*lastkerneldataconst.o' -type f)
    test -s "$src"
    cp "$src" "$out/"
  '';
  postInstall = "";
  dontFixup = true;
})
