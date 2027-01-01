# SPDX-License-Identifier: MIT
# Offline lab only. Keep the original Extensions and platform expert intact.
{ drivers }:
let
  base = import ../../../release/base-tree.nix { system = builtins.currentSystem; };
  kexts = base.pd.packages.${builtins.currentSystem}.kexts-arm64;
  platform = kexts.overrideAttrs (old: {
    pname = "siliconforest-lab-aic-v2-probe";
    postPatch = (old.postPatch or "") + ''
      dir=src/Kernel/Extensions/SFArmPlatformExpert
      cp ${../j314s-aic/AICEvent.h} "$dir/AICEvent.h"
      cp ${../j314s-aic/AICv2.h} "$dir/AICv2.h"
      cp ${../j314s-aic/J314sProbe.h} "$dir/J314sProbe.h"
      cp ${../j314s-aic/SFAppleAICProbe.cpp} "$dir/SFAppleAIC.cpp"
    '';
    buildPhase = ''
      runHook preBuild
      ninja -C build-nix -j3 SFArmPlatformExpert
      runHook postBuild
    '';
    installPhase = ''
      bundle=build-nix/src/Kernel/Extensions/SFArmPlatformExpert/SFArmPlatformExpert.kext
      binary="$bundle/Contents/MacOS/SFArmPlatformExpert"
      test -s "$binary"
      grep -aqF 'SFAppleAIC: J314s AICv2 probe at' "$binary"
      mkdir "$out"
      cp -R "$bundle" "$out/"
    '';
    dontFixup = true;
  });
in base.pkgs.runCommand "t6000-aic-v2-probe-extensions-lab" { inherit drivers; } ''
  test -s "$drivers/SFArmPlatformExpert.kext/Contents/MacOS/SFArmPlatformExpert"
  mkdir "$out"
  for bundle in "$drivers"/*.kext; do
    if [ "$(basename "$bundle")" != SFArmPlatformExpert.kext ]; then
      cp -R "$bundle" "$out/"
    fi
  done
  cp -R ${platform}/SFArmPlatformExpert.kext "$out/"
''
