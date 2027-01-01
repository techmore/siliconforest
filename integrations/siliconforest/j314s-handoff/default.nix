# Offline build and test. The output has reports and Linux test programs, nothing bootable.
let
  inherit (import ../../../release/base-tree.nix { system = "aarch64-linux"; }) pkgs;
  # Link the handoff into a complete Aura stage 2 to prove it fits. The image is discarded.
  stage = (import ../t6000-stage/aura-link.nix).overrideAttrs (old: {
    pname = "siliconforest-j314s-handoff-link";
    nativeBuildInputs = old.nativeBuildInputs ++ [ pkgs.python3 ];
    postPatch = old.postPatch + ''
      cp ${./handoff.h} src/handoff.h
      cp ${./handoff.c} src/handoff.c
      python3 ${./stage.py} src/pdsf_boot.c
      sed -i '/^BUILD_OBJS :=/i OBJECTS += handoff.o' Makefile
    '';
    buildPhase = old.buildPhase + ''
      llvm-objdump -d --no-show-raw-insn --disassemble-symbols=pdsf_boot_records build/aura-raw.elf > build/calls.txt
      for sym in j314s_read j314s_reserve j314s_place j314s_finish; do
        grep -q " T $sym$" build/symbols.txt
        grep -qE "[[:space:]]bl[[:space:]].*<$sym>" build/calls.txt
      done
      # The object may use nothing but the parser, the layout and string routines.
      llvm-nm -u build/handoff.o | sed 's/.* //' | sort > build/imports.txt
      if grep -vxE 'pdsf_adt_size|pdsf_layout|memcpy|memcmp|memset|strcmp|strncmp|strlen' build/imports.txt; then exit 1; fi
    '';
    installPhase = ''
      mkdir -p "$out"/{build,objects,src}
      cp build/log_table.h "$out/build/"
      cp build/{handoff,pdsf,pdsf_boot}.o "$out/objects/"
      cp src/{xnuboot.h,types.h,log_print.h,log_decode.h,pdsf.h,pdsf.c,handoff.h,handoff.c} "$out/src/"
      cp build/{symbols.txt,imports.txt,size.txt} "$out/"
    '';
  });
in pkgs.runCommandCC "siliconforest-j314s-handoff-check" { nativeBuildInputs = [ pkgs.python3 ]; } ''
  mkdir -p "$out/bin"
  cp ${stage}/{symbols.txt,imports.txt,size.txt} "$out/"
  cc -O2 -no-pie -DPDSF_HOST -I${stage}/src ${./probe.c} ${stage}/objects/{handoff,pdsf}.o \
    -Wl,--gc-sections -o "$out/bin/probe"
  cc -O1 -g -Wall -Wextra -Werror -DPDSF_HOST -fsanitize=address,undefined -fno-sanitize-recover=all \
    -I${stage}/src ${./probe.c} ${stage}/src/{handoff,pdsf}.c -o "$out/bin/probe-sanitized"
  cc -O2 -no-pie -I${stage}/src ${./gate.c} ${stage}/objects/{pdsf_boot,pdsf}.o \
    -Wl,--unresolved-symbols=ignore-all -o "$out/bin/gate"
  ln -s ${pkgs.qemu}/bin/qemu-aarch64 "$out/bin/qemu-aarch64"
  "$out/bin/qemu-aarch64" -cpu max "$out/bin/gate" | tee "$out/gate.txt"

  t=tree/integrations/siliconforest
  mkdir -p $t/{m1-native-boot,t6000-stage,j314s-handoff}
  cp -r ${../m1-native-boot/b1} $t/m1-native-boot/b1
  cp ${../t6000-stage/test_stage.py} $t/t6000-stage/test_stage.py
  cp ${./test_handoff.py} $t/j314s-handoff/test_handoff.py
  # Independent cases, run side by side with a log each. xargs fails when any of them does.
  mkdir logs
  grep -o "def test_[a-z_]*" $t/j314s-handoff/test_handoff.py | sed "s/def //" > cases
  xargs -P 4 -I{} sh -c "python3 -B $t/j314s-handoff/test_handoff.py --probe $out -v Handoff.{} > logs/{} 2>&1" < cases ||
    { cat logs/*; exit 1; }
  cat logs/* > "$out/tests.txt"
  test "$(grep -c " ok$" "$out/tests.txt")" = "$(wc -l < cases)"
''
