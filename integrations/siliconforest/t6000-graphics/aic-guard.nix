# SPDX-License-Identifier: MIT
# Offline lab only. Keep the original Extensions and platform expert intact.
{ drivers }:
let
  base = import ../../../release/base-tree.nix { system = builtins.currentSystem; };
  kexts = base.pd.packages.${builtins.currentSystem}.kexts-arm64;
  platform = kexts.overrideAttrs (old: {
    pname = "siliconforest-lab-aic-v1-guard";
    postPatch = (old.postPatch or "") + ''
      patch -p1 --fuzz=0 < ${../j314s-aic/require-aic-v1.patch}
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
      grep -aqF 'SFAppleAIC: requires an AICv1 controller' "$binary"
      mkdir "$out"
      cp -R "$bundle" "$out/"
    '';
    dontFixup = true;
  });
in base.pkgs.runCommand "t6000-guarded-extensions-lab" { inherit drivers; } ''
  test -s "$drivers/SFArmPlatformExpert.kext/Contents/MacOS/SFArmPlatformExpert"
  mkdir "$out"
  for bundle in "$drivers"/*.kext; do
    if [ "$(basename "$bundle")" != SFArmPlatformExpert.kext ]; then
      cp -R "$bundle" "$out/"
    fi
  done
  cp -R ${platform}/SFArmPlatformExpert.kext "$out/"
''
