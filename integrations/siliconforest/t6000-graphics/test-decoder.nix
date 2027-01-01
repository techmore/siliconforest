# SPDX-License-Identifier: MIT
let
  base = import ../../../release/base-tree.nix { system = builtins.currentSystem; };
  apfs = "${base.renamed}/projects/libapfsrw";
  lzvn = "${apfs}/third_party/lzfse";
in base.pkgs.runCommandCC "t6000-graphics-decoder-test" {} ''
  $CC -O2 -I${base.renamed}/src/Kernel/Extensions/IOGraphicsFamily \
    -I${apfs}/src -I${lzvn} -Dlzvn_decode=sf_iog_decode_state \
    -Dapfsrw_lzvn_decode=sf_iog_decode_buffer \
    ${./test-decoder.c} ${apfs}/src/apfsrw_lzvn.c ${lzvn}/lzvn_decode_base.c -o test-decoder
  ./test-decoder > "$out"
  cat "$out"
''
