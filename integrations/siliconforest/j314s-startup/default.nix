# SPDX-License-Identifier: MIT
# Offline link and dispatch checks only. No stage binary or keys in the output.
let
  inherit (import ../../../release/base-tree.nix { system = "aarch64-linux"; }) pkgs;
  fixtures = pkgs.runCommand "siliconforest-j314s-heap-fixtures" {
    nativeBuildInputs = [ pkgs.python3 ];
  } ''
    python3 -B ${../j314s-heap/fixtures.py} ${(import ../t6000-stage/aura.nix).src} ${../m1-native-boot/b1} "$out"
  '';
  link = import ./link.nix { key = "${fixtures}/key.pub"; };
in pkgs.runCommandCC "j314s-startup" { nativeBuildInputs = [ pkgs.rustc pkgs.python3 ]; } ''
  cp ${./dispatch.h} dispatch.h
  $CC -std=c11 -Wall -Wextra -Werror -I. ${./test_dispatch.c} -o check
  ./check
  rustc --test ${./trial.rs} -o marker-test
  ./marker-test
  mkdir -p handoff/integrations/siliconforest/{j314s-startup,t6000-stage,j314s-el2,m1-native-boot/install/src}
  cp ${./test_handoff.py} handoff/integrations/siliconforest/j314s-startup/test_handoff.py
  cp ${./dispatch.h} handoff/integrations/siliconforest/j314s-startup/dispatch.h
  cp ${./test_dispatch.c} handoff/integrations/siliconforest/j314s-startup/test_dispatch.c
  cp ${./trial.rs} handoff/integrations/siliconforest/j314s-startup/trial.rs
  cp ${./trial.py} handoff/integrations/siliconforest/j314s-startup/trial.py
  cp ${../t6000-stage/aura-file.rs} handoff/integrations/siliconforest/t6000-stage/aura-file.rs
  cp ${../t6000-stage/adapt_reader.py} handoff/integrations/siliconforest/t6000-stage/adapt_reader.py
  cp ${../j314s-el2/watchdog.py} handoff/integrations/siliconforest/j314s-el2/watchdog.py
  cp ${../m1-native-boot/install/src/pdsf_file.c} \
    handoff/integrations/siliconforest/m1-native-boot/install/src/pdsf_file.c
  chmod -R u+w handoff
  SF_AURA=${(import ../t6000-stage/aura.nix).src} \
    python3 -B handoff/integrations/siliconforest/j314s-startup/test_handoff.py -v
  mkdir "$out"
  cp ${link}/*.txt "$out/"
''
