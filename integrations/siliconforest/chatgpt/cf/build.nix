# SPDX-License-Identifier: MIT
# Use the guest's CoreFoundation umbrella sources and both ordinary re-exports.
let
  e = import ../../finch/environment.nix;
  inherit (e.p) libobjc-arm64 foundation-arm64 coreFoundation-arm64 icuCore-arm64;
in e.pkgs.runCommand "siliconforest-chatgpt-cf-arm64" {} ''
  export DARWIN_SDK_ROOT=${e.sdk}
  F=$out/Frameworks/CoreFoundation.framework
  mkdir -p "$out/bin" "$F/Versions/A"
  ln -s A "$F/Versions/Current"
  ln -s Versions/Current/CoreFoundation "$F/CoreFoundation"
  ${e.pkgs.python3}/bin/python3 ${./generate.py} ${e.finch}/userland/CoreFoundation > additions.m
  CF="-isysroot ${e.sdk} -O2 -fno-objc-arc -fobjc-exceptions -fblocks -Wno-nullability-completeness -D_DARWIN_C_SOURCE -I${e.libsystem}/usr/include -I${libobjc-arm64}/usr/include -I${foundation-arm64}/usr/include -I${coreFoundation-arm64}/include -I${icuCore-arm64}/include"
  LF="--ld-path=${e.ld} -nostdlib -L${e.libsystem}/usr/lib -L${libobjc-arm64}/usr/lib -L${icuCore-arm64}/usr/lib -L${foundation-arm64}/usr/lib -L${coreFoundation-arm64}/usr/lib -Wl,-dylib_file,/usr/lib/system/libdyld.dylib:${e.libsystem}/usr/lib/system/libdyld.dylib -Wl,-platform_version,macos,26.5,26.5"
  ${e.cc} $CF -dynamiclib ${../../terminal-app/compat/CoreFoundation.m} \
    ${../../activity-monitor/libs/CoreFoundation-am.m} additions.m $LF \
    -Wl,-install_name,/System/Library/Frameworks/CoreFoundation.framework/Versions/A/CoreFoundation \
    -Wl,-compatibility_version,150 -Wl,-current_version,1338 \
    -Wl,-reexport_library,${foundation-arm64}/usr/lib/libFoundation.dylib \
    -Wl,-reexport_library,${coreFoundation-arm64}/usr/lib/libCoreFoundation.dylib \
    -lobjc -licucore -lSystem -o "$F/Versions/A/CoreFoundation"
  ${e.cc} $CF ${./probe.m} $LF -F"$out/Frameworks" -framework CoreFoundation \
    -lFoundation -lCoreFoundation -lobjc -lSystem -o "$out/bin/probe"
''
