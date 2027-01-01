# SPDX-License-Identifier: MIT
# Runs the kill ring and pasteboard name tests (./tests/kill-ring) on the build host: the sources
# themselves, as patches/0400 leaves them, with GNUstep's Foundation in place of SiliconForest's.
# Needs no Darwin toolchain and no guest; the build fails when a check does.
{ appkitSrc ? (import ./patched.nix).appkitSrc
, pkgs ? (import ./arm64.nix).pkgs
}:
pkgs.runCommandCC "siliconforest-appkit-kill-ring-test" {
  stdenv = pkgs.clangStdenv;
  nativeBuildInputs = [ pkgs.clang ];
  buildInputs = [ pkgs.gnustep-base pkgs.gnustep-libobjc ];
} ''
  mkdir -p staged/AppKit
  cp ${./tests/kill-ring/stubs}/AppKit/*.h staged/AppKit/
  for h in NSKillRing.h NSPasteboard.h NSTextView.subproj/NSTextView_killRing.h \
           NSKeyboardBinding/NSKeyboardBinding.h NSKeyboardBinding/NSKeyboardBindingManager.h; do
    cp ${appkitSrc}/$h staged/AppKit/
  done
  clang -fobjc-runtime=gnustep-2.0 -fobjc-exceptions -fexceptions -fblocks -fno-objc-arc \
    -fconstant-string-class=NSConstantString -DGNUSTEP -DGNUSTEP_BASE_LIBRARY=1 -D_NATIVE_OBJC_EXCEPTIONS=1 \
    -g -O1 -Werror=objc-method-access -Werror=implicit-function-declaration \
    -include ${./tests/kill-ring/stubs/Host.h} -Istaged -I${./tests/kill-ring/stubs} \
    ${./tests/kill-ring/main.m} \
    ${appkitSrc}/NSKillRing.m ${appkitSrc}/NSPasteboard.m \
    ${appkitSrc}/NSTextView.subproj/NSTextView_killRing.m ${appkitSrc}/NSTextView.subproj/NSSecureTextView.m \
    ${appkitSrc}/NSKeyboardBinding/NSKeyboardBinding.m ${appkitSrc}/NSKeyboardBinding/NSKeyboardBindingManager.m \
    -lgnustep-base -lobjc -lpthread -o kill-ring-test
  ./kill-ring-test ${appkitSrc}/NSKeyboardBinding/StandardKeyBindings.keyBindings | tee $out
''
