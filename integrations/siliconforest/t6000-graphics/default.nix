# SPDX-License-Identifier: MIT
# Build only the offline graphics family with the release ARM64 kernel headers.
let
  base = import ../../../release/base-tree.nix { system = builtins.currentSystem; };
  kexts = base.pd.packages.${builtins.currentSystem}.kexts-arm64;
in kexts.overrideAttrs (old: {
  pname = "siliconforest-t6000-graphics-layout";
  postPatch = (old.postPatch or "") + ''
    gfx=src/Kernel/Extensions/IOGraphicsFamily
    substituteInPlace projects/libapfsrw/third_party/lzfse/lzfse_fse.h \
      --replace-fail '#include <assert.h>' '#include "sf_kernel_assert.h"'
    cp ${./kernel-assert.h} projects/libapfsrw/third_party/lzfse/sf_kernel_assert.h
    substituteInPlace "$gfx/IOFramebuffer.cpp" --replace-fail 'lzvn_decode(' 'sf_iog_decode_buffer('
    printf '\n' >> "$gfx/IOFramebuffer.cpp"
    cat ${./diagnostics.cpp} >> "$gfx/IOFramebuffer.cpp"
    cat ${./decoder.cmake} >> "$gfx/CMakeLists.txt"
  '';
  buildPhase = ''
    runHook preBuild
    ninja -j4 -C build-nix IOGraphicsFamily.kext
    runHook postBuild
  '';
  installPhase = ''
    runHook preInstall
    bundle=build-nix/src/Kernel/Extensions/IOGraphicsFamily/IOGraphicsFamily.kext
    test -s "$bundle/Contents/MacOS/IOGraphicsFamily"
    mkdir -p "$out/System/Library/Extensions"
    cp -R "$bundle" "$out/System/Library/Extensions/"
    runHook postInstall
  '';
})
