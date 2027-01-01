# SPDX-License-Identifier: MIT
# Isolated public-source DEVELOPMENT build. No installer or device deployment.
let
  protected = import ./full-probe.nix;
  cache = ../t6000-caches/cache-probe.patch;
  publicOnly = [ ./ce-fix/opaque-pmap.patch ./amcc-fix/amcc.patch cache ];
in protected.overrideAttrs (old: {
  name = "siliconforest-t6000-lab";
  patches = builtins.filter (p: !(builtins.elem p publicOnly)) old.patches
    ++ [ ./board-probe.patch ./lab-cache.patch ./lab-padding.patch ];
  preConfigure = ''
    cfg=src/Kernel/xnu/cmake/MakeInc.def.in
    # Keep ordinary diagnostics without gigabytes of opt-in compatibility warnings.
    substituteInPlace "$cfg" --replace-fail "-Weverything" "-Wall -Wextra"
    grep -q '^MACHINE_FLAGS_ARM64_T6000 = ' "$cfg"
    sed -i '/^MACHINE_FLAGS_ARM64_T6000 = /s/$/ -DDARWIN_LAB_T6000_EARLY_CONSOLE=1 -DSF_T6000_BOARD_PROBE=1/' "$cfg"
  '';
  postInstall = (old.postInstall or "") + ''
    test -s "$out/System/Library/Kernels/kernel.development.t6000"
    echo "J314s offline DEVELOPMENT experiment. No PPL or CTRR. Not for deployment." > "$out/LAB-ONLY"
  '';
})
