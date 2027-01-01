# SPDX-License-Identifier: MIT
{ system ? builtins.currentSystem }:
let
  base = import ../../../release/base-tree.nix { inherit system; };
  p = base.pd.packages.${system};
  lib = p.libsystem-arm64;
  sdk = "${p.apple-sdk}/Platforms/MacOSX.platform/Developer/SDKs/MacOSX.sdk";
  cc = "${p.arm64-cross-toolchain}/bin/arm64-apple-darwin20.4-clang";
in base.pkgs.runCommand "siliconforest-chatgpt-sandbox-arm64" {} ''
  export DARWIN_SDK_ROOT=${sdk}
  src=${base.pd.outPath}/src/Libraries/libsandbox
  cp ${./api.h} api.h
  flags="-isysroot ${sdk} -I${lib}/usr/include -I$src -I. -O2 -fvisibility=hidden"
  ld="--ld-path=${p.native-ld}/bin/ld -nostdlib -L${lib}/usr/lib -lSystem -Wl,-dylib_file,/usr/lib/system/libdyld.dylib:${lib}/usr/lib/system/libdyld.dylib"
  mkdir -p "$out/lib" "$out/bin"
  install -m755 ${./run-private} "$out/bin/run-private"
  ${cc} $flags -dynamiclib "$src/sbpl.c" ${./api.c} $ld \
    -Wl,-compatibility_version,1 -Wl,-current_version,1 -Wl,-install_name,/usr/lib/libsandbox.1.dylib \
    -o "$out/lib/libsandbox.1.dylib"
  ${cc} $flags ${./probe.c} "$out/lib/libsandbox.1.dylib" $ld -o "$out/bin/probe"
''
