# Standalone diagnostic object compiled with real DEVELOPMENT_ARM64_T6000 flags.
let
  lab = import ../objects.nix;
  inherit (import ../../../../release/base-tree.nix {system = builtins.currentSystem;}) pkgs;
in lab.overrideAttrs (old: {
  name = "siliconforest-t6000-registration-preflight";
  postPatch = old.postPatch + ''
    cd src/Kernel/xnu
    cp ${./preflight.c} bsd/kern/sf_preflight.c
    echo 'bsd/kern/sf_preflight.c standard' >> bsd/conf/files
    substituteInPlace bsd/conf/Makefile.template --replace-fail \
      'do_all: mach_loader.o ubc_subr.o' 'do_all: sf_preflight.o'
    cd ../../..
  '';
  installPhase = ''
    mkdir "$out"
    obj=$(find build-nix -path '*/DEVELOPMENT_ARM64_T6000/*/sf_preflight.o' -type f)
    cp "$obj" "$out/"
    ${pkgs.llvmPackages_21.llvm}/bin/llvm-nm "$obj" > "$out/symbols"
    grep -q ' T _sf_registration_blocker$' "$out/symbols"
    grep -q ' U _amfi$' "$out/symbols"
    grep -q ' U _libCoreEntitlements$' "$out/symbols"
    if grep -q "_register$" "$out/symbols"; then
      echo "Unexpected registration reference in preflight" >&2
      exit 1
    fi
    grep -aq 'unverified CE V2' "$obj"
  '';
})
