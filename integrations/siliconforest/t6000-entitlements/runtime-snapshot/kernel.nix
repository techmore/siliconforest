# Full offline DEVELOPMENT build with the snapshot sources and empty pins.
# No registration, hardware launcher or installer. Preserve the denial guard.
let
  lab = import ../default.nix;
  baseObjects = import ../objects.nix;
  snapshot = import ./objects.nix {};
  inherit (import ../../../../release/base-tree.nix { system = builtins.currentSystem; }) pkgs;
  # Keep the same source overlays, excluding the object-only make targets.
  overlays = pkgs.lib.removePrefix baseObjects.postPatch snapshot.postPatch;
in assert pkgs.lib.hasPrefix baseObjects.postPatch snapshot.postPatch;
lab.overrideAttrs (old: {
  name = "siliconforest-t6000-snapshot-enforced-lab";
  patches = snapshot.patches;
  postPatch = old.postPatch + overlays + ''
    cd src/Kernel/xnu
    printf '\noptions CONFIG_ENFORCE_SIGNED_CODE\n' >> config/MASTER.arm64.t6000
    printf '\n_Static_assert(DEFAULT_CS_PROCESS_ENFORCEMENT_ENABLE == 1, "process enforcement off");\n' >> bsd/kern/kern_cs.c
    cd ../../..
  '';
})
