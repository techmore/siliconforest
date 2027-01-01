# SPDX-License-Identifier: MIT
let
  e = import ../../finch/environment.nix;
  foundation = import ../../terminal-app/build-foundation.nix;
  original = ../../finch/Intents/include;
  headers = e.pkgs.runCommand "chatgpt-intents-declarations" {} ''
    mkdir -p "$out/Intents"
    cat ${original}/Intents/Intents.h ${./messages.h} > "$out/Intents/Intents.h"
  '';
  # Use the pinned Finch implementation and its own generator and toolchain.
  replaceHeaders = builtins.replaceStrings
    [ "${original}" "${../../finch/Intents/include/Intents}" ]
    [ "${headers}" "${headers}/Intents" ];
  framework = (import ../../finch/Intents/build.nix).overrideAttrs (old: {
    name = "siliconforest-chatgpt-finch-intents";
    buildPhase = replaceHeaders old.buildPhase;
    installPhase = replaceHeaders old.installPhase;
  });
in e.pkgs.runCommand "siliconforest-chatgpt-intents-arm64" {} ''
  export DARWIN_SDK_ROOT=${e.sdk}
  mkdir -p "$out/bin"
  cp -R ${framework}/System/Library/Frameworks "$out/"
  ${e.cc} -O2 -fblocks -fobjc-exceptions -fno-objc-arc -isysroot ${e.sdk} \
    -I${headers} -I${e.p.foundation-arm64}/usr/include -I${e.p.coreFoundation-arm64}/include \
    -I${e.p.libobjc-arm64}/usr/include -I${e.libsystem}/usr/include \
    ${./probe.m} --ld-path=${e.ld} -nostdlib -L${e.libsystem}/usr/lib \
    -Wl,-dylib_file,/usr/lib/system/libdyld.dylib:${e.libsystem}/usr/lib/system/libdyld.dylib \
    -Wl,-platform_version,macos,26.5,26.5 -F"$out/Frameworks" -framework Intents \
    -L${foundation}/usr/lib -L${e.p.libobjc-arm64}/usr/lib -L${e.p.coreFoundation-arm64}/usr/lib \
    -lFoundation -lCoreFoundation -lobjc -lSystem -o "$out/bin/probe"
''
