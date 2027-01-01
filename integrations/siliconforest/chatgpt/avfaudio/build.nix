# SPDX-License-Identifier: MIT
let
  e = import ../../finch/environment.nix;
  a = import ../../cocoa/arm64.nix;
  assets = import ../../finch/media/bottle/avfoundation.nix;
  browser = import ../../firefox/avfoundation.nix;
  engine = import ../../finch/AVFAudio/engine/realtime.nix;
  classes = "${browser}/Frameworks/AVFoundation.framework/Versions/A/Resources/Source/classes.m";
  audio = engine.overrideAttrs (old: assert e.pkgs.lib.hasInfix "-dynamiclib objects/*.o" old.buildPhase; {
    name = "siliconforest-chatgpt-avfaudio-engine";
    buildPhase = builtins.replaceStrings [ marker ] [ ''
      # Finch values and discovery, without its silent speech simulation.
      cat ${./speech.h} > speech.m
      sed '/^\/\* --- markers ---/,$d' userland/AVFAudio/AVSpeechSynthesis.m >> speech.m
      # Retain the browser provider's asynchronous cancellation.
      head -1 ${classes} >> speech.m
      sed -n '/^@interface AVSpeechSynthesizer :/,/^\/\/ shows the newest/{ /^\/\//d; p; }' ${classes} >> speech.m
      grep -q '^@implementation AVSpeechSynthesizer' speech.m
      ! grep -q '^@implementation AVSpeechSynthesisMarker' speech.m
      ${e.cc} $CF -I$PWD/headers -c speech.m -o objects/speech.o
      ${marker}'' ] old.buildPhase;
  });
  marker = "${e.cc} -dynamiclib objects/*.o";
  av = assets.overrideAttrs (old: assert e.pkgs.lib.hasInfix "-dynamiclib objects/*.o" old.buildPhase; {
    name = "siliconforest-chatgpt-avfoundation";
    buildPhase = builtins.replaceStrings [ marker ] [ ''
      sed '/^\/\/ speech:/,/^\/\/ shows the newest/d' ${classes} > classes.m
      grep -q '^@implementation AVSampleBufferDisplayLayer' classes.m
      python3 ${../av/display.py} classes.m
      ${e.cc} $CF -fno-objc-arc -c classes.m -o objects/display.o
      ${e.cc} $CF -fno-objc-arc -c ${../../firefox/avfoundation-authorization.m} -o objects/authorization.o
      ${e.cc} $CF -I$PWD -c ${../av/av.m} -o objects/chatgpt.o
      ${marker} -L${a.appDeps.quartzcore}/usr/lib -lQuartzCore'' ] old.buildPhase;
  });
in e.pkgs.runCommand "siliconforest-chatgpt-avfaudio-arm64" {} ''
  export DARWIN_SDK_ROOT=${e.sdk}
  mkdir -p "$out/bin"
  mkdir -p "$out/Frameworks"
  cp -R ${av}/System/Library/Frameworks/* ${audio}/System/Library/Frameworks/* "$out/Frameworks/"
  ${e.cc} -O2 -fblocks -fno-objc-arc -Wno-nullability-completeness -isysroot ${e.sdk} \
    -I${e.p.libobjc-arm64}/usr/include -I${e.libsystem}/usr/include \
    -I${e.p.foundation-arm64}/usr/include -I${e.p.coreFoundation-arm64}/include \
    -include ${./speech.h} ${./probe.m} --ld-path=${e.ld} -nostdlib -L${e.libsystem}/usr/lib \
    -Wl,-dylib_file,/usr/lib/system/libdyld.dylib:${e.libsystem}/usr/lib/system/libdyld.dylib \
    -Wl,-platform_version,macos,26.5,26.5 -F"$out/Frameworks" -framework AVFAudio -framework AVFoundation \
    -L${e.p.foundation-arm64}/usr/lib -L${e.p.libobjc-arm64}/usr/lib -lFoundation -lobjc -lSystem -o "$out/bin/probe"
''
