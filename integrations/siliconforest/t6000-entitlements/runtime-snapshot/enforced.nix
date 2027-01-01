# Object-only lab variant. No change to the ordinary kernel or signing policy.
{ manifest ? null, signature ? null, publicKey ? null }:
let
  snapshot = import ./objects.nix { inherit manifest signature publicKey; };
  inherit (import ../../../../release/base-tree.nix { system = builtins.currentSystem; }) pkgs;
in snapshot.overrideAttrs (old: {
  name = "siliconforest-t6000-enforced-snapshot-objects";
  postPatch = old.postPatch + ''
    cd src/Kernel/xnu
    printf '\noptions CONFIG_ENFORCE_SIGNED_CODE\n' >> config/MASTER.arm64.t6000
    substituteInPlace bsd/conf/Makefile.template --replace-fail \
      'do_all: mach_loader.o ubc_subr.o' 'do_all: mach_loader.o ubc_subr.o kern_cs.o'
    for f in bsd/kern/{mach_loader,ubc_subr,kern_cs}.c; do
      printf '\n#if !CONFIG_ENFORCE_SIGNED_CODE\n#error Missing signed code enforcement\n#endif\n' >> "$f"
    done
    printf '\n_Static_assert(DEFAULT_CS_PROCESS_ENFORCEMENT_ENABLE == 1, "process enforcement off");\n' >> bsd/kern/kern_cs.c
    cd ../../..
  '';
  installPhase = old.installPhase + ''
    obj=$(find build-nix -path '*/DEVELOPMENT_ARM64_T6000/*/kern_cs.o' -type f)
    cp "$obj" "$out/"
    ${pkgs.llvmPackages_21.llvm}/bin/llvm-nm "$obj" > "$out/kern_cs.o.nm"
    grep -q ' T _cs_process_global_enforcement$' "$out/kern_cs.o.nm"
  '';
})
