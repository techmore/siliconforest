# SPDX-License-Identifier: MIT
let
  e = import ../../finch/environment.nix;
  a = import ../../cocoa/arm64.nix;
  cocoa = import ../../cocoa/patched.nix;
  ui = cocoa.appkit.overrideAttrs (old: {
    pname = "siliconforest-chatgpt-appkit";
    postPatch = (old.postPatch or "") + ''
      ${e.pkgs.python3}/bin/python3 ${./generate.py} ${e.finch}/userland ${./constants} > SFCodexMetadata.m
      cp ${./activity.m} SFCodexActivity.m
    '';
    postBuild = (old.postBuild or "") + ''
      test -s objs/SFCodexMetadata.o
      test -s objs/SFCodexActivity.o
      test -s objs/NSKillRing.o
    '';
  });
  headers = import ../../finch/media/headers.nix;
in e.pkgs.runCommand "siliconforest-chatgpt-appkit-private" {} ''
  export DARWIN_SDK_ROOT=${e.sdk}
  mkdir -p "$out/bin" "$out/Frameworks"
  cp -R ${ui}/System/Library/Frameworks/AppKit.framework "$out/Frameworks/"
  fw=$out/Frameworks/AppKit.framework
  chmod u+w "$fw/Versions" "$fw/Versions/A/Resources"
  ln -s A "$fw/Versions/C"
  mkdir -p "$fw/Versions/A/Resources/Licenses"
  cp ${e.finch}/LICENSE* "$fw/Versions/A/Resources/Licenses/"
  CF="-O2 -Wno-nullability-completeness -fblocks -fobjc-exceptions -fno-objc-arc -isysroot ${e.sdk} -I${e.libsystem}/usr/include -I${a.base.libobjc}/usr/include -I${a.base.foundation}/usr/include -I${a.base.corefoundation}/include -I${headers} -I${a.appDeps.coregraphics}/usr/include -I${a.appDeps.onyx2d}/usr/include -I${a.appDeps.appkit}/usr/include -I${a.src}/src/Frameworks -I${a.mesa}/usr/include -F${a.openglFramework}/System/Library/Frameworks"
  BASE="--ld-path=${e.ld} -nostdlib -isysroot ${e.sdk} -L${e.libsystem}/usr/lib -Wl,-dylib_file,/usr/lib/system/libdyld.dylib:${e.libsystem}/usr/lib/system/libdyld.dylib -Wl,-platform_version,macos,26.5,26.5"
  OBJC="-L${a.base.libobjc}/usr/lib -L${a.base.foundation}/usr/lib -L${a.base.corefoundation}/usr/lib -lFoundation -lCoreFoundation -lobjc -lSystem"
  ${e.cc} -F"$out/Frameworks" $CF ${./probe.m} $BASE -framework AppKit $OBJC -o "$out/bin/test-appkit"
''
