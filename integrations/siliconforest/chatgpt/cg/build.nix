# SPDX-License-Identifier: MIT
let
  e = import ../../finch/environment.nix;
  a = import ../../cocoa/arm64.nix;
  guest = (import ../../cocoa/patched.nix).coregraphics;
  graphics = guest.overrideAttrs (old: {
    pname = "siliconforest-chatgpt-coregraphics";
    patches = (old.patches or []) ++ [ ./path-transform.patch ];
    postPatch = (old.postPatch or "") + ''
      cp ${./Codex.m} Codex.m
      cp ${./extra.h} extra.h
    '';
  });
in e.pkgs.runCommand "siliconforest-chatgpt-cg-arm64" {} ''
  export DARWIN_SDK_ROOT=${e.sdk}
  mkdir -p "$out/bin"
  cp -R ${graphics}/System/Library/Frameworks "$out/Frameworks"
  ${e.cc} -O2 -fblocks -fno-objc-arc -Wno-nullability-completeness -isysroot ${e.sdk} \
    -I${e.libsystem}/usr/include -I${a.base.libobjc}/usr/include -I${a.base.foundation}/usr/include \
    -I${a.base.corefoundation}/include -I${graphics}/usr/include -I${a.appDeps.onyx2d}/usr/include \
    -I${./.} ${./probe.m} --ld-path=${e.ld} -nostdlib -L${e.libsystem}/usr/lib \
    -Wl,-dylib_file,/usr/lib/system/libdyld.dylib:${e.libsystem}/usr/lib/system/libdyld.dylib \
    -Wl,-platform_version,macos,26.5,26.5 -F"$out/Frameworks" -framework CoreGraphics \
    -L${a.base.foundation}/usr/lib -L${a.base.libobjc}/usr/lib -L${a.base.corefoundation}/usr/lib \
    -lFoundation -lCoreFoundation -lobjc -lSystem -o "$out/bin/probe"
''
