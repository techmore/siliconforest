# SPDX-License-Identifier: MIT
let
  e = import ../../finch/environment.nix;
  src = "${e.pd.outPath}/src/Libraries/libresolv";
in e.pkgs.runCommand "siliconforest-chatgpt-resolver-arm64" {} ''
  export DARWIN_SDK_ROOT=${e.sdk}
  mkdir -p "$out/lib" "$out/bin" "$out/share/licenses/libresolv"
  # Keep the actual BIND function and license from the guest source pin.
  source=${src}/res_init.c
  sed '/^#if defined(LIBC_SCCS)/,$d' "$source" > "$out/share/licenses/libresolv/res_init.txt"
  grep -q '^res_getservers(res_state statp,' "$source"
  cat > getservers.c <<'C'
#include <resolv.h>
#include <res_private.h>
#include <string.h>
int
C
  sed -n '/^res_getservers(res_state statp,/,/^}/p' "$source" >> getservers.c
  CF="-O2 -D_DARWIN_C_SOURCE -isysroot ${e.sdk} -I${src} -I${e.libsystem}/usr/include"
  BASE="--ld-path=${e.ld} -nostdlib -L${e.libsystem}/usr/lib -Wl,-dylib_file,/usr/lib/system/libdyld.dylib:${e.libsystem}/usr/lib/system/libdyld.dylib -Wl,-platform_version,macos,26.5,26.5"
  ${e.cc} $CF -dynamiclib getservers.c $BASE -Wl,-compatibility_version,1,-current_version,1 \
    -Wl,-install_name,/usr/lib/libresolv.9.dylib -Wl,-reexported_symbols_list,${./reexports} \
    -lSystem -o "$out/lib/libresolv.9.dylib"
  ${e.cc} $CF ${./probe.c} $BASE "$out/lib/libresolv.9.dylib" -lSystem -o "$out/bin/test-resolver"
''
