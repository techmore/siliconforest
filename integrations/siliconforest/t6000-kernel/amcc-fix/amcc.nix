# Compile precisely the real T6000 AMCC translation unit, with no changes to protections.
(import ../full-probe.nix).overrideAttrs (old: {
  name = "siliconforest-t6000-amcc-object";
  postPatch = (old.postPatch or "") + ''
    cd src/Kernel/xnu
    substituteInPlace CMakeLists.txt --replace-fail '-C <SOURCE_DIR> install ARCH_CONFIGS=' '-C <SOURCE_DIR> build ARCH_CONFIGS='
    substituteInPlace Makefile --replace-fail 'COMP_SUBDIRS_ARM64 = $(ALL_SUBDIRS)' 'COMP_SUBDIRS_ARM64 = osfmk'
    substituteInPlace makedefs/MakeInc.kernel --replace-fail 'do_build_all:: do_build_kernel' '# No kernel link'
    substituteInPlace makedefs/MakeInc.kernel --replace-fail 'do_build_all:: do_build_compile_commands_json' '# No other components'
    substituteInPlace osfmk/conf/Makefile.template --replace-fail 'do_all: $(COMPONENT).filelist' 'do_all: amcc_rorgn.o'
    cd ../../..
  '';
  installPhase = ''
    mkdir "$out"
    src=$(find build-nix -path '*/DEVELOPMENT_ARM64_T6000/*/amcc_rorgn.o' -type f)
    test -s "$src"
    cp "$src" "$out/"
  '';
  dontFixup = true;
})
