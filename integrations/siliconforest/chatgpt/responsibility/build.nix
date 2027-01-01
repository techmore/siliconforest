# SPDX-License-Identifier: MIT
let
  e = import ../../finch/environment.nix;
  base = import ../../libsystem-default/build-libsystem.nix;
  sys = base.overrideAttrs (old: {
    pname = "siliconforest-chatgpt-responsibility";
    postPatch = (old.postPatch or "") + ''
      s=src/Libraries/libSystem/stub
      cp ${./responsibility.c} "$s/sf_responsibility.c"
      cp ${./atomic.c} "$s/sf_atomic.c"
      ln -s ${e.pkgs.llvmPackages_21.libllvm.monorepoSrc}/compiler-rt/lib/builtins "$s/compiler_rt"
      substituteInPlace "$s/CMakeLists.txt" --replace-fail '    sf_libSystem_compat.c' '    sf_libSystem_compat.c sf_responsibility.c sf_atomic.c'
      printf '%s\n' _responsibility_get_pid_responsible_for_pid __dirhelper _getsectdata ___atomic_load ___atomic_store >> "$s/libSystem.exports"
    '';
  });
in e.pkgs.runCommand "siliconforest-chatgpt-responsibility-arm64" {} ''
  export DARWIN_SDK_ROOT=${e.sdk}
  mkdir -p "$out/bin" "$out/lib"
  cp ${sys}/usr/lib/libSystem.B.dylib "$out/lib/"
  ${e.cc} -O2 -isysroot ${e.sdk} -I${sys}/usr/include ${./probe.c} \
    --ld-path=${e.ld} -nostdlib -Wl,-dylib_file,/usr/lib/system/libdyld.dylib:${sys}/usr/lib/system/libdyld.dylib \
    -Wl,-platform_version,macos,26.5,26.5 "$out/lib/libSystem.B.dylib" -o "$out/bin/probe"
''
