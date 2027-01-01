# SPDX-License-Identifier: MIT
let
  e = import ../../finch/environment.nix;
  inherit (e) p libsystem sdk cc ld;
  net = import ../network/build.nix;
  ma = import ../../finch/objc-framework.nix {
    name = "MediaAccessibility";
    prepare = ''
      src=userland/MediaAccessibility/MediaAccessibility.m
      grep -q '^CFArrayRef MACaptionAppearanceCopyProfileIDs' "$src"
      sed -i -e '/^#import <ImageIO/d' -e '/^CFArrayRef MACaptionAppearanceCopyProfileIDs/,$d' "$src"
    '';
    extraIncludes = "-I${e.p.coregraphics-arm64}/usr/include -I${e.p.onyx2d-arm64}/usr/include -I${e.p.coretext-arm64}/usr/include";
    extraLinks = "-L${e.p.coregraphics-arm64}/usr/lib -lCoreGraphics -L${e.p.coretext-arm64}/usr/lib -lCoreText -Wl,-dead_strip,-exported_symbols_list,${./exports}";
  };
in e.pkgs.runCommand "siliconforest-chatgpt-media-access" {} ''
  mkdir -p "$out/Frameworks"
  cp -R ${net}/bin "$out/"
  cp -R ${net}/Frameworks/* "$out/Frameworks/"
  cp -R ${ma}/System/Library/Frameworks/MediaAccessibility.framework "$out/Frameworks/"
  chmod u+w "$out/bin"
  export DARWIN_SDK_ROOT=${sdk}
  ${cc} -isysroot ${sdk} -mmacosx-version-min=26.5 -O2 -fblocks -D_DARWIN_C_SOURCE -Wno-nullability-completeness -I${../../finch/MediaAccessibility/include} \
    -I${p.coreFoundation-arm64}/include -I${libsystem}/usr/include -I${e.p.coregraphics-arm64}/usr/include -I${e.p.coretext-arm64}/usr/include -I${e.p.onyx2d-arm64}/usr/include -I${e.pd.outPath}/src/Frameworks \
    ${./probe.c} --ld-path=${ld} -nostdlib -L${libsystem}/usr/lib -L${libsystem}/usr/lib/system -L${p.coreFoundation-arm64}/usr/lib \
    -F${ma}/System/Library/Frameworks -framework MediaAccessibility -L${e.p.coregraphics-arm64}/usr/lib -lCoreGraphics -lCoreFoundation -lSystem \
    -Wl,-dylib_file,/usr/lib/system/libdyld.dylib:${libsystem}/usr/lib/system/libdyld.dylib -Wl,-platform_version,macos,26.5,26.5 -o "$out/bin/test-captions"
''
