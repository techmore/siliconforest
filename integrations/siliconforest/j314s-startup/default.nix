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
in pkgs.runCommandCC "j314s-startup" { nativeBuildInputs = [ pkgs.rustc ]; } ''
  cp ${./dispatch.h} dispatch.h
  $CC -std=c11 -Wall -Wextra -Werror -I. ${./test_dispatch.c} -o check
  ./check
  rustc --test ${./trial.rs} -o marker-test
  ./marker-test
  mkdir "$out"
  cp ${link}/*.txt "$out/"
''
