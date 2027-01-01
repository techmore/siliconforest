# SPDX-License-Identifier: MIT
let
  e = import ../../finch/environment.nix;
  base = import ../../finch/media/bottle/coreimage.nix;
  marker = "${e.cc} -dynamiclib objects/*.o";
  framework = base.overrideAttrs (old: assert e.pkgs.lib.hasInfix "-dynamiclib objects/*.o" old.buildPhase; {
    name = "siliconforest-chatgpt-coreimage-detector";
    buildPhase = builtins.replaceStrings [ marker ] [ ''
      ${e.cc} $CF -c ${./detector.m} -o objects/detector.o
      ${marker}'' ] old.buildPhase;
  });
in e.pkgs.runCommand "siliconforest-chatgpt-coreimage-arm64" {} ''
  export DARWIN_SDK_ROOT=${e.sdk}
  mkdir -p "$out/bin"
  cp -R ${framework}/System/Library/Frameworks "$out/"
  ${e.cc} -O2 -fblocks -fno-objc-arc -Wno-nullability-completeness -isysroot ${e.sdk} \
    -I${e.p.libobjc-arm64}/usr/include -I${e.libsystem}/usr/include \
    -I${e.p.foundation-arm64}/usr/include -I${e.p.coreFoundation-arm64}/include \
    ${./probe.m} --ld-path=${e.ld} -nostdlib -L${e.libsystem}/usr/lib \
    -Wl,-dylib_file,/usr/lib/system/libdyld.dylib:${e.libsystem}/usr/lib/system/libdyld.dylib \
    -Wl,-dylib_file,/System/Library/Frameworks/QuartzCore.framework/Versions/A/QuartzCore:${../../finch/media/bottle/retained-quartzcore.tbd} \
    -Wl,-platform_version,macos,26.5,26.5 -F"$out/Frameworks" -framework CoreImage \
    -L${e.p.foundation-arm64}/usr/lib -L${e.p.libobjc-arm64}/usr/lib -lFoundation -lobjc -lSystem -o "$out/bin/probe"
''
