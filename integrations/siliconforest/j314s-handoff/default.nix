# Offline build and test. The output has reports and Linux test programs, nothing bootable.
let
  inherit (import ../../../release/base-tree.nix { system = "aarch64-linux"; }) pkgs;
  # Link the handoff into a complete Aura stage 2 to prove it fits. The image is discarded.
  stage = (import ./overlay.nix { inherit pkgs; stage = import ../t6000-stage/aura-link.nix; }).overrideAttrs (old: {
    pname = "siliconforest-j314s-handoff-link";
    installPhase = ''
      mkdir -p "$out"/{build,objects,src}
      cp build/log_table.h "$out/build/"
      cp build/{handoff,pdsf,pdsf_boot}.o "$out/objects/"
      cp src/{xnuboot.h,types.h,log_print.h,log_decode.h,pdsf.h,pdsf.c,handoff.h,handoff.c} "$out/src/"
      cp build/{symbols.txt,imports.txt,size.txt,calls.txt} "$out/"
    '';
  });
in pkgs.runCommandCC "siliconforest-j314s-handoff-check" { nativeBuildInputs = [ pkgs.python3 ]; } ''
  mkdir -p "$out/bin"
  cp ${stage}/{symbols.txt,imports.txt,size.txt,calls.txt} "$out/"
  cc -O2 -no-pie -DPDSF_HOST -I${stage}/src ${./probe.c} ${stage}/objects/{handoff,pdsf}.o \
    -Wl,--gc-sections -o "$out/bin/probe"
  cc -O1 -g -Wall -Wextra -Werror -DPDSF_HOST -fsanitize=address,undefined -fno-sanitize-recover=all \
    -I${stage}/src ${./probe.c} ${stage}/src/{handoff,pdsf}.c -o "$out/bin/probe-sanitized"
  cc -O2 -no-pie -I${stage}/src ${./gate.c} ${stage}/objects/{pdsf_boot,pdsf}.o \
    -Wl,--unresolved-symbols=ignore-all -o "$out/bin/gate"
  ln -s ${pkgs.qemu}/bin/qemu-aarch64 "$out/bin/qemu-aarch64"
  "$out/bin/qemu-aarch64" -cpu max "$out/bin/gate" > "$out/gate.txt"
  grep -F "this stage boots T8103 only (chip 0x6000)" "$out/gate.txt"

  t=tree/integrations/siliconforest
  mkdir -p $t/{m1-native-boot,t6000-stage,j314s-handoff}
  cp -r ${../m1-native-boot/b1} $t/m1-native-boot/b1
  cp ${../t6000-stage/test_stage.py} $t/t6000-stage/test_stage.py
  cp ${./test_handoff.py} $t/j314s-handoff/test_handoff.py
  mkdir "$t/j314s-cpuargs" "$t/j314s-hold"
  cp ${../j314s-cpuargs}/{test_cpuargs.py,overlay.py,cpuargs.inc} "$t/j314s-cpuargs/"
  cp ${../j314s-hold}/{overlay.py,strict.inc} "$t/j314s-hold/"
  cc -O2 -no-pie -I${stage}/src ${../j314s-cpuargs/stage.c} ${stage}/objects/{pdsf_boot,pdsf}.o \
    -Wl,--unresolved-symbols=ignore-all -o combined
  SF_STAGES="$PWD" SF_QEMU="$out/bin/qemu-aarch64" PYTHONPATH="$PWD/$t/j314s-cpuargs" \
    python3 -B ${./test_combined.py} -v > "$out/combined.txt" 2>&1 || { cat "$out/combined.txt"; exit 1; }
  # Independent cases, run side by side with a log each. xargs fails when any of them does.
  mkdir logs
  grep -o "def test_[a-z_]*" $t/j314s-handoff/test_handoff.py | sed "s/def //" > cases
  xargs -P 4 -I{} sh -c "python3 -B $t/j314s-handoff/test_handoff.py --probe $out -v Handoff.{} > logs/{} 2>&1" < cases ||
    { cat logs/*; exit 1; }
  cat logs/* > "$out/tests.txt"
  test "$(grep -c " ok$" "$out/tests.txt")" = "$(wc -l < cases)"
''
