# SPDX-License-Identifier: MIT
let
  e = import ../../finch/environment.nix;
  base = (import ../../m1-sound/sysaudio/build-sysaudio.nix).audiotoolbox;
  source = "${e.pd.outPath}/src/Frameworks/CoreAudio";
in e.pkgs.runCommand "siliconforest-chatgpt-coreaudio-arm64" {} ''
  export DARWIN_SDK_ROOT=${e.sdk}
  F="$out/Frameworks/CoreAudio.framework"
  mkdir -p "$F/Versions/A" "$out/bin" include/CoreAudio
  cp ${./CATapDescription.h} include/CoreAudio/CATapDescription.h
  cp ${./api.h} include/api.h
  CF="-isysroot ${e.sdk} -mmacosx-version-min=26.5 -O2 -fblocks -fno-objc-arc -Wno-nullability-completeness -Iinclude -I${base}/usr/include -I${e.libsystem}/usr/include -I${e.p.libobjc-arm64}/usr/include -I${e.p.foundation-arm64}/usr/include -I${e.p.coreFoundation-arm64}/include"
  LD="--ld-path=${e.ld} -nostdlib -isysroot ${e.sdk} -L${e.libsystem}/usr/lib -L${e.p.foundation-arm64}/usr/lib -L${e.p.libobjc-arm64}/usr/lib -L${e.p.coreFoundation-arm64}/usr/lib -Wl,-dylib_file,/usr/lib/system/libdyld.dylib:${e.libsystem}/usr/lib/system/libdyld.dylib -Wl,-platform_version,macos,26.5,26.5"
  for name in AudioHardware AudioDeviceIO; do
    ${e.cc} $CF -I${source} -c ${source}/$name.c -o $name.o
  done
  ${e.cc} $CF -c ${e.finch}/userland/CoreAudio/CATapDescription.m -o tap.o
  ${e.cc} $CF -c ${./api.c} -o api.o
  ${e.cc} -dynamiclib *.o $LD -Wl,-compatibility_version,1 -Wl,-current_version,1 \
    -Wl,-install_name,/System/Library/Frameworks/CoreAudio.framework/Versions/A/CoreAudio \
    -lCoreFoundation -lFoundation -lobjc -lSystem -o "$F/Versions/A/CoreAudio"
  ln -s A "$F/Versions/Current"
  ln -s Versions/Current/CoreAudio "$F/CoreAudio"
  cp ${e.finch}/LICENSE* "$F/Versions/A/"
  ${e.cc} $CF ${./probe.m} $LD -F"$out/Frameworks" -framework CoreAudio -lCoreFoundation -lFoundation -lobjc -lSystem -o "$out/bin/probe"
''
