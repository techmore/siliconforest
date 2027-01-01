# SPDX-License-Identifier: MIT
let
  e = import ../../finch/environment.nix;
  a = import ../../cocoa/arm64.nix;
  assets = import ../../finch/media/bottle/avfoundation.nix;
  browser = import ../../firefox/avfoundation.nix;
  audio = import ../../finch/AVFAudio/build.nix;
  marker = "${e.cc} -dynamiclib objects/*.o";
  av = assets.overrideAttrs (old: assert e.pkgs.lib.hasInfix "-dynamiclib objects/*.o" old.buildPhase; {
    name = "siliconforest-chatgpt-avfoundation";
    buildPhase = builtins.replaceStrings [ marker ] [ ''
      cat ${browser}/Frameworks/AVFoundation.framework/Versions/A/Resources/Source/classes.m > classes.m
      python3 ${./display.py} classes.m
      ${e.cc} $CF -fno-objc-arc -c classes.m -o objects/display.o
      ${e.cc} $CF -fno-objc-arc -c ${../../firefox/avfoundation-authorization.m} -o objects/authorization.o
      ${e.cc} $CF -I$PWD -c ${./av.m} -o objects/chatgpt.o
      ${marker} -L${a.appDeps.quartzcore}/usr/lib -lQuartzCore'' ] old.buildPhase;
  });
in e.pkgs.runCommand "siliconforest-chatgpt-av-arm64" {} ''
  export DARWIN_SDK_ROOT=${e.sdk}
  mkdir -p "$out/bin"
  cp -R ${av}/System/Library/Frameworks "$out/"
  ${e.cc} -O2 -fblocks -fno-objc-arc -Wno-nullability-completeness -isysroot ${e.sdk} \
    -I${e.p.libobjc-arm64}/usr/include -I${e.libsystem}/usr/include \
    -I${e.p.foundation-arm64}/usr/include -I${e.p.coreFoundation-arm64}/include \
    ${./probe.m} --ld-path=${e.ld} -nostdlib -L${e.libsystem}/usr/lib \
    -Wl,-dylib_file,/usr/lib/system/libdyld.dylib:${e.libsystem}/usr/lib/system/libdyld.dylib \
    -Wl,-platform_version,macos,26.5,26.5 -F"$out/Frameworks" -F${audio}/System/Library/Frameworks -framework AVFoundation \
    -L${e.p.foundation-arm64}/usr/lib -L${e.p.libobjc-arm64}/usr/lib -lFoundation -lobjc -lSystem -o "$out/bin/probe"
''
