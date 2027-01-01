# SPDX-License-Identifier: MIT
# Adapted from Chris Kearney and the SiliconForest contributors' 2026
# finch/QuickTime/loader.nix. Keep this prefix private to a test process.
let
  e = import ../../finch/environment.nix;
  a = import ../../cocoa/arm64.nix;
  headers = import ../../finch/media/headers.nix;
in e.pkgs.runCommand "siliconforest-chatgpt-haptics-arm64" {} ''
  export DARWIN_SDK_ROOT=${e.sdk}
  FW=$out/Frameworks
  mkdir -p "$out/bin"
  CF="-I${a.src}/src/Frameworks/GameController -I${a.src}/src/Frameworks/CoreHaptics -I${a.src}/src/Frameworks/ForceFeedback -O2 -Wno-nullability-completeness -fblocks -fobjc-exceptions -fno-objc-arc -isysroot ${e.sdk} -I${e.libsystem}/usr/include -I${a.base.libobjc}/usr/include -I${a.base.foundation}/usr/include -I${a.base.corefoundation}/include -I${headers} -I${a.appDeps.coregraphics}/usr/include -I${a.appDeps.onyx2d}/usr/include -I${a.appDeps.appkit}/usr/include -I${a.src}/src/Frameworks -I${a.mesa}/usr/include -F${a.openglFramework}/System/Library/Frameworks"
  BASE="--ld-path=${e.ld} -nostdlib -isysroot ${e.sdk} -L${e.libsystem}/usr/lib -Wl,-dylib_file,/usr/lib/system/libdyld.dylib:${e.libsystem}/usr/lib/system/libdyld.dylib -Wl,-platform_version,macos,26.5,26.5"
  OBJC="-L${a.base.libobjc}/usr/lib -L${a.base.foundation}/usr/lib -L${a.base.corefoundation}/usr/lib -lFoundation -lCoreFoundation -lobjc -lSystem"
  framework() {
    local name=$1
    shift
    local dir=$FW/$name.framework
    mkdir -p "$dir/Versions/A"
    ln -s A "$dir/Versions/Current"
    ln -s Versions/Current/$name "$dir/$name"
    ${e.cc} -dynamiclib "$@" $BASE -Wl,-compatibility_version,1 -Wl,-current_version,1 \
      -Wl,-install_name,/System/Library/Frameworks/$name.framework/Versions/A/$name \
      -o "$dir/Versions/A/$name"
  }
  framework CoreHaptics $CF ${a.src}/src/Frameworks/CoreHaptics/CoreHaptics.m $OBJC
  framework ForceFeedback -O2 ${a.src}/src/Frameworks/ForceFeedback/ForceFeedback.c -lSystem
  framework GameController $CF ${a.src}/src/Frameworks/GameController/GameController.m ${./profiles.m} $OBJC
  ${e.cc} $CF ${./probe.m} $BASE -F"$FW" -framework CoreHaptics -framework GameController \
    -framework ForceFeedback $OBJC -o "$out/bin/test-haptics"
''
