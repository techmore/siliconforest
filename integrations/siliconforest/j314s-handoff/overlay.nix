# Apply the same placement and CPU checks to each offline Aura link.
{ pkgs, stage }:
stage.overrideAttrs (old: {
    nativeBuildInputs = old.nativeBuildInputs ++ [ pkgs.python3 ];
    postPatch = old.postPatch + ''
      cp ${./handoff.h} src/handoff.h
      cp ${./handoff.c} src/handoff.c
      cp ${../j314s-hold/overlay.py} overlay.py
      cp ${../j314s-hold/strict.inc} strict.inc
      python3 overlay.py src/pdsf_boot.c
      cp ${../j314s-cpuargs/overlay.py} cpuargs.py
      cp ${../j314s-cpuargs/cpuargs.inc} cpuargs.inc
      python3 cpuargs.py src/pdsf_boot.c
      python3 ${./stage.py} src/pdsf_boot.c
      sed -i '/^BUILD_OBJS :=/i OBJECTS += handoff.o' Makefile
    '';
    buildPhase = old.buildPhase + ''
      llvm-objdump -d --no-show-raw-insn --disassemble-symbols=pdsf_boot_records build/aura-raw.elf > build/calls.txt
      for sym in j314s_read j314s_reserve j314s_place j314s_finish; do
        grep -q " T $sym$" build/symbols.txt
        grep -qE "[[:space:]]bl[[:space:]].*<$sym>" build/calls.txt
      done
      for sym in pdsf_cmdline_cpus sf_finish_hold smp_has_pending_calls smp_start_secondaries smp_call4; do
        grep -qE "[[:space:]]bl[[:space:]].*<$sym>" build/calls.txt
      done
      grep -q ID_AA64PFR0_EL1 build/calls.txt
      # The object may use nothing but the parser, the layout and string routines.
      llvm-nm -u build/handoff.o | sed 's/.* //' | sort > build/imports.txt
      if grep -vxE 'pdsf_adt_size|pdsf_layout|memcpy|memcmp|memset|strcmp|strncmp|strlen' build/imports.txt; then exit 1; fi
    '';
})
