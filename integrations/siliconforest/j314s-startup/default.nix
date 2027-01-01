# SPDX-License-Identifier: MIT
# Offline link and dispatch checks only. No stage binary or keys in the output.
let
  inherit (import ../../../release/base-tree.nix { system = "aarch64-linux"; }) pkgs;
  fixtures = pkgs.runCommand "siliconforest-j314s-heap-fixtures" {
    nativeBuildInputs = [ pkgs.python3 ];
  } ''
    python3 -B ${../j314s-heap/fixtures.py} ${(import ../t6000-stage/aura.nix).src} ${../m1-native-boot/b1} "$out"
  '';
  stage = (import ../j314s-heap/stages.nix { key = "${fixtures}/key.pub"; }).after;
  link = stage.overrideAttrs (old: {
  pname = "siliconforest-j314s-startup-check";
  postPatch = old.postPatch + ''
    python3 -B ${../j314s-el2/watchdog.py} --startup src/pdsf_boot.c src/pdsf.c
    cat ${./trial.rs} >> rust/src/chainload.rs
    python3 -B ${./trial.py}
    cp ${./dispatch.h} src/sf_dispatch.h
    substituteInPlace src/payload.c --replace-fail 'int payload_run(void)' \
      '#if defined(ESP_STAGE2) && defined(SF_J314S_DEVELOPMENT)
    #include "wdt.h"
    #include "boot_options.h"
    #include "kboot.h"
    #include "sf_dispatch.h"
    #endif
    int payload_run(void)' --replace-fail '    if (chainload_spec && boot_spec) {' \
      '#if defined(ESP_STAGE2) && defined(SF_J314S_DEVELOPMENT)
        return sf_dispatch();
    #endif
        if (chainload_spec && boot_spec) {'
  '';
  buildPhase = old.buildPhase + ''
    llvm-objdump -d --no-show-raw-insn --disassemble-symbols=payload_run,pdsf_boot_file,pdsf_boot_records \
      build/aura-raw.elf > build/startup.txt
    python3 -B ${./check_calls.py} build/startup.txt > build/edges.txt
  '';
  installPhase = ''
    mkdir "$out"
    cp build/{startup,symbols,size,edges}.txt "$out/"
  '';
});
in pkgs.runCommandCC "j314s-startup" { nativeBuildInputs = [ pkgs.rustc ]; } ''
  cp ${./dispatch.h} dispatch.h
  $CC -std=c11 -Wall -Wextra -Werror -I. ${./test_dispatch.c} -o check
  ./check
  rustc --test ${./trial.rs} -o marker-test
  ./marker-test
  mkdir "$out"
  cp ${link}/*.txt "$out/"
''
