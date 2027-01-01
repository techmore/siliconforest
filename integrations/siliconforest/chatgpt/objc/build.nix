# SPDX-License-Identifier: MIT
let
  e = import ../../finch/environment.nix;
  runtime = (import ../../terminal-app/build-libobjc.nix).overrideAttrs (old: {
    pname = "siliconforest-chatgpt-libobjc";
    patches = old.patches ++ [ ./claim.patch ];
  });
in e.pkgs.runCommand "siliconforest-chatgpt-objc-arm64" {} ''
  export DARWIN_SDK_ROOT=${e.sdk}
  mkdir -p "$out/lib" "$out/bin"
  cp ${runtime}/usr/lib/libobjc.A.dylib "$out/lib/"
  ${e.cc} -O2 -fno-objc-arc -fobjc-exceptions -fblocks -Wno-nullability-completeness \
    -isysroot ${e.sdk} -I${runtime}/usr/include -I${e.libsystem}/usr/include \
    -I${e.p.foundation-arm64}/usr/include -I${e.p.coreFoundation-arm64}/include \
    ${./probe.m} --ld-path=${e.ld} -nostdlib -L${e.libsystem}/usr/lib \
    -Wl,-dylib_file,/usr/lib/system/libdyld.dylib:${e.libsystem}/usr/lib/system/libdyld.dylib \
    -Wl,-platform_version,macos,26.5,26.5 -L${runtime}/usr/lib -lobjc \
    -L${e.p.foundation-arm64}/usr/lib -lFoundation -lSystem -o "$out/bin/probe"
''
