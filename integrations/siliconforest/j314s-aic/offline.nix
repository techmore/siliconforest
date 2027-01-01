# Build the platform bundle for ABI/link checks, keep only the offline object.
let
  base = import ../../../release/base-tree.nix { system = "aarch64-linux"; };
  platform = ../m1-smp/platform-patches;
in base.pd.packages.aarch64-linux.kexts-arm64.overrideAttrs (old: {
  pname = "siliconforest-j314s-aic-offline";
  patches = (old.patches or []) ++ [
    ../m1-bringup-platform/platform.patch
    (platform + "/0001-SFAppleBootCPUPMGR-start-secondary-cores.patch")
    (platform + "/0002-SFPerfControl-apple-start-after-all-cpus-initialized.patch")
    (platform + "/0003-SFAppleBootCPUPMGR-accept-core-and-cluster-power-down.patch")
    (platform + "/0004-SFAppleAIC-handler-barriers-for-disable-and-unregister.patch")
    ./require-aic-v1.patch
  ];
  postPatch = (old.postPatch or "") + ''
    driver=src/Kernel/Extensions/SFArmPlatformExpert
    mkdir -p offline/"$driver"
    cp "$driver/SFAppleAIC.cpp" offline/"$driver/"
    (cd offline && patch -p1 --fuzz=0 < ${./driver-methods.patch})
    sed -n '/^IOReturn$/,/^SFAppleAIC_init(void)/p' offline/"$driver/SFAppleAIC.cpp" |
      sed '$d; s/SFAppleAIC::/SFJ314sAICOffline::/g' | sed '$d' > "$driver/methods.inc"
    grep -q '^SFJ314sAICOffline::handleInterrupt' "$driver/methods.inc"
    cp ${./AICv2.h} "$driver/AICv2.h"
    cp ${./AICEvent.h} "$driver/AICEvent.h"
    cp ${./SFJ314sAICOffline.cpp} "$driver/SFJ314sAICOffline.cpp"
    echo 'target_sources(SFArmPlatformExpert PRIVATE SFJ314sAICOffline.cpp)' >> "$driver/CMakeLists.txt"
  '';
  buildPhase = ''
    runHook preBuild
    ninja -C build-nix -j3 SFArmPlatformExpert
    runHook postBuild
  '';
  installPhase = ''
    d=build-nix/src/Kernel/Extensions/SFArmPlatformExpert
    test -s "$d/SFArmPlatformExpert.kext/Contents/MacOS/SFArmPlatformExpert"
    obj=$(find "$d" -name 'SFJ314sAICOffline.cpp.o' -type f)
    test -s "$obj"
    mkdir "$out"
    cp "$obj" "$out/SFJ314sAICOffline.o"
  '';
  dontFixup = true;
})
