# Offline build check. The output has reports only, nothing bootable.
let
  inherit (import ../../../release/base-tree.nix { system = "aarch64-linux"; }) pkgs;
  # Link the overlay into a complete Aura stage 2. The image is discarded.
  stage = (import ../t6000-stage/aura-link.nix).overrideAttrs (old: {
    pname = "siliconforest-j314s-hold-link";
    nativeBuildInputs = old.nativeBuildInputs ++ [ pkgs.python3 ];
    postPatch = old.postPatch + ''
      cp ${./overlay.py} overlay.py
      cp ${./strict.inc} strict.inc
      python3 overlay.py src/pdsf_boot.c
    '';
    buildPhase = old.buildPhase + ''
      llvm-objdump -d --no-show-raw-insn --disassemble-symbols=pdsf_boot_records \
        build/aura-raw.elf > build/calls.txt
      for sym in sf_finish_hold smp_has_pending_calls smp_start_secondaries smp_call4; do
        grep -qE "[[:space:]]bl[[:space:]].*<$sym>" build/calls.txt
      done
      grep -q 'ID_AA64PFR0_EL1' build/calls.txt
    '';
    installPhase = ''
      mkdir -p "$out"/{build,objects,src}
      cp build/log_table.h "$out/build/"
      cp build/{pdsf,pdsf_boot}.o "$out/objects/"
      cp src/{xnuboot.h,types.h,log_print.h,log_decode.h} "$out/src/"
      cp build/{symbols.txt,calls.txt,size.txt} "$out/"
    '';
  });
in pkgs.runCommandCC "siliconforest-j314s-hold-check" { } ''
  mkdir "$out"
  cp ${stage}/{symbols.txt,calls.txt,size.txt} "$out/"
  # The overlaid object still refuses T6000 first; anything later is unresolved and would crash.
  cc -O2 -no-pie -I${stage}/src ${../j314s-handoff/gate.c} ${stage}/objects/{pdsf_boot,pdsf}.o \
    -Wl,--unresolved-symbols=ignore-all -o gate
  ${pkgs.qemu}/bin/qemu-aarch64 -cpu max ./gate | tee "$out/gate.txt"
''
