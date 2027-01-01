# SPDX-License-Identifier: MIT
# Build only the two original failing non-provider objects, with all protections on.
{ selection }:
assert builtins.hashFile "sha256" selection == "58d2b5a0850c5909d8735333a2b29497cf1f97a40bfcdb9545ccec987a85c91e";
let
  base = import ../../../../release/base-tree.nix { system = "aarch64-linux"; };
  build = builtins.scopedImport {
    import = path: if toString path == toString ../../rebase/pd.nix
      then base // { pd = base.pd // { packages = base.pd.packages // {
        x86_64-linux = base.pd.packages.aarch64-linux;
      }; }; }
      else import path;
  } ../../rebase/kernel.nix {};
in build.overrideAttrs (old: {
  name = "siliconforest-t6000-ce-consumers";
  patches = old.patches ++ [ selection ./opaque-pmap.patch ];
  configurePhase = builtins.replaceStrings [ "MACHINE_CONFIG=T8103" ] [ "MACHINE_CONFIG=T6000" ] old.configurePhase;
  postPatch = (old.postPatch or "") + ''
    cd src/Kernel/xnu
    substituteInPlace CMakeLists.txt --replace-fail '-C <SOURCE_DIR> install ARCH_CONFIGS=' '-C <SOURCE_DIR> build ARCH_CONFIGS='
    substituteInPlace Makefile --replace-fail 'COMP_SUBDIRS_ARM64 = $(ALL_SUBDIRS)' 'COMP_SUBDIRS_ARM64 = bsd iokit'
    substituteInPlace makedefs/MakeInc.kernel --replace-fail 'do_build_all:: do_build_kernel' '# object probe only'
    substituteInPlace makedefs/MakeInc.kernel --replace-fail 'do_build_all:: do_build_compile_commands_json' '# no kernel-wide file lists'
    substituteInPlace bsd/conf/Makefile.template --replace-fail 'do_all: $(COMPONENT).filelist' 'do_all: vfs_bio.o'
    substituteInPlace iokit/conf/Makefile.template --replace-fail 'do_all: $(COMPONENT).filelist' 'do_all: IOKitBSDInit.cpo'
    cd ../../..
  '';
  installPhase = ''
    mkdir "$out"
    for f in vfs_bio.o IOKitBSDInit.cpo; do
      src=$(find build-nix -path "*/DEVELOPMENT_ARM64_T6000/*/$f" -type f)
      test -s "$src"
      cp "$src" "$out/$f"
    done
  '';
  dontFixup = true;
})
