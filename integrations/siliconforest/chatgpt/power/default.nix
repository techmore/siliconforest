# SPDX-License-Identifier: MIT
{ system ? builtins.currentSystem }:
let
  base = import ../../../../release/base-tree.nix { inherit system; };
  p = base.pd.packages.${system};
  sdk = "${p.apple-sdk}/Platforms/MacOSX.platform/Developer/SDKs/MacOSX.sdk";
  cc = "${p.arm64-cross-toolchain}/bin/arm64-apple-darwin20.4-clang";
in base.pkgs.runCommand "siliconforest-chatgpt-power-load-only-arm64" {} ''
  export DARWIN_SDK_ROOT=${sdk}
  mkdir -p "$out/lib"
  # No guest power sampler. These images intentionally expose no API.
  for lib in libpmenergy.dylib libpmsample.dylib; do
    ${cc} --ld-path=${p.native-ld}/bin/ld -isysroot ${sdk} -dynamiclib -nostdlib \
      -Wl,-compatibility_version,1 -Wl,-current_version,2 -Wl,-install_name,/usr/lib/$lib \
      -x c /dev/null -o "$out/lib/$lib"
  done
''
