# SPDX-License-Identifier: MIT
let
  e = import ../../finch/environment.nix;
  original = import ../../finch/Metal/build.nix;
  marker = ''objs=""'';
in original.overrideAttrs (old: assert e.pkgs.lib.hasInfix marker old.buildPhase; {
  pname = "siliconforest-chatgpt-metal";
  buildPhase = builtins.replaceStrings [ "-dynamiclib -install_name" marker ] [ "-dynamiclib -compatibility_version 1 -current_version 1 -install_name" ''
    cp ${./blit.h} blit.h
    cat ${./blit.m} > blit.m
    grep '^NSString \*const MTLCommonCounter\(Set\)\?Timestamp =' ${e.finch}/userland/Metal/MTLConstants.m >> blit.m
    $CC $BASE -fblocks -fobjc-exceptions -Wno-nullability-completeness -O2 -c blit.m -o blit.o
    objs="blit.o"'' ] old.buildPhase + ''
    $CC $BASE -I. -fblocks -Wno-nullability-completeness -O2 -c ${./probe.m} -o probe.o
    $CXX $LINK probe.o Metal.framework/Versions/A/Metal -lFoundation -lCoreFoundation -lobjc -lSystem -o probe
  '';
  installPhase = ''
    mkdir -p "$out/Frameworks" "$out/bin"
    cp -a Metal.framework "$out/Frameworks/"
    cp probe "$out/bin/"
    licenses="$out/Frameworks/Metal.framework/Versions/A/Resources/Licenses"
    mkdir -p "$licenses"
    cp -r LICENSES "$licenses/darling-metal"
    cp ${e.finch}/LICENSE* "$licenses/"
  '';
})
