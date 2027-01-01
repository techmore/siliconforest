let
  base = import ../../../release/base-tree.nix { system = "aarch64-linux"; };
  build = builtins.scopedImport {
    import = path: if toString path == toString ../rebase/pd.nix
      then base // { pd = base.pd // { packages = base.pd.packages // { x86_64-linux = base.pd.packages.aarch64-linux; }; }; }
      else import path;
  } ../rebase/kernel.nix {};
in build.overrideAttrs (old:
  assert builtins.replaceStrings [ "MACHINE_CONFIG=T8103" ] [ "" ] old.configurePhase != old.configurePhase;
  {
  name = "siliconforest-t6000-development-build-probe";
  patches = old.patches ++ [ ../t6000-config/kernel-patches/0001-xnu-t6000-diagnostic-configuration.patch
    ./ce-fix/opaque-pmap.patch ./amcc-fix/amcc.patch ./amcc-fix/sleep-token.patch
    ../t6000-console/kernel-patches/0001-xnu-t6000-early-console-selection.patch
    ../t6000-caches/cache-probe.patch ];
  postPatch = (old.postPatch or "") + "\ncp ${../t6000-headers/ctrr_registers.h} src/Kernel/xnu/osfmk/arm64/ctrr_registers.h\n";
  preConfigure = (old.preConfigure or "") + ''
    cfg=src/Kernel/xnu/cmake/MakeInc.def.in
    grep -q '^MACHINE_FLAGS_ARM64_T6000 = ' "$cfg"
    sed -i '/^MACHINE_FLAGS_ARM64_T6000 = /s/$/ -DDARWIN_LAB_T6000_EARLY_CONSOLE=1 -DSF_T6000_CACHE_PROBE=1/' "$cfg"
  '';
  configurePhase = builtins.replaceStrings [ "MACHINE_CONFIG=T8103" ] [ "MACHINE_CONFIG=T6000" ] old.configurePhase;
})
