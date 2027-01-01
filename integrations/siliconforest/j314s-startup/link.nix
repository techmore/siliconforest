# SPDX-License-Identifier: MIT
{ key }:
let
  stage = (import ../j314s-heap/stages.nix { inherit key; }).after;
in stage.overrideAttrs (old: {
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
})
