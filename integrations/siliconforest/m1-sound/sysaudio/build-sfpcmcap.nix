# SPDX-License-Identifier: MIT
# sfpcmcap for the QEMU guest (arm64 Mach-O, libSystem only): the toolchain, libSystem and link
# shape of the tools in build-sysaudio.nix.
let
  pd = (import ../../rebase/pd.nix).pd;
  pkgs = pd.buildPkgs;
  p = pd.packages.${pd.buildSystem};
  libSystem = import ../../libsystem-default/build-libsystem.nix;
  sdk = "${p.apple-sdk}/Platforms/MacOSX.platform/Developer/SDKs/MacOSX.sdk";
in pkgs.stdenv.mkDerivation {
  name = "darwin-lab-sfpcmcap-arm64";
  dontUnpack = true;
  buildPhase = ''
    CC=${p.arm64-cross-toolchain}/bin/arm64-apple-darwin20.4-clang
    $CC -isysroot ${sdk} -mmacosx-version-min=26.5 -std=c11 -O2 -Wall -Wextra -Werror -I${libSystem}/usr/include \
      -c ${./user/sfpcmcap.c} -o sfpcmcap.o
    $CC -isysroot ${sdk} -mmacosx-version-min=26.5 -fuse-ld=${p.native-ld}/bin/ld -nostdlib \
      -Wl,-dylib_file,/usr/lib/system/libdyld.dylib:${libSystem}/usr/lib/system/libdyld.dylib \
      -Wl,-platform_version,macos,26.5,26.5 -L${libSystem}/usr/lib sfpcmcap.o -lSystem -o sfpcmcap
  '';
  installPhase = ''install -Dm755 sfpcmcap "$out/usr/bin/sfpcmcap"'';
  dontFixup = true;
  dontStrip = true;
}
