# Offline link check of the watchdog overlay, with its test. Reports only, nothing bootable.
let
  inherit (import ../../../release/base-tree.nix { system = "aarch64-linux"; }) pkgs;
  aura = (import ../t6000-stage/aura.nix).src;
  link = (import ../t6000-stage/aura-link.nix).overrideAttrs (old: {
    pname = "siliconforest-j314s-el2-link";
    nativeBuildInputs = old.nativeBuildInputs ++ [ pkgs.python3 ];
    postPatch = old.postPatch + ''
      mkdir hold cpuargs el2
      cp ${../j314s-hold/overlay.py} hold/overlay.py
      cp ${../j314s-hold/strict.inc} hold/strict.inc
      cp ${../j314s-cpuargs/overlay.py} cpuargs/overlay.py
      cp ${../j314s-cpuargs/cpuargs.inc} cpuargs/cpuargs.inc
      cp ${./watchdog.py} el2/watchdog.py
      for overlay in hold/overlay.py cpuargs/overlay.py el2/watchdog.py; do
        python3 $overlay src/pdsf_boot.c
      done
      grep -A1 'if (chip_id != T8103)' src/pdsf_boot.c | grep -q 'this stage boots T8103 only'
    '';
    buildPhase = old.buildPhase + ''
      llvm-objdump -d --no-show-raw-insn --disassemble-symbols=pdsf_boot_records \
        build/aura-raw.elf > build/calls.txt
      grep -qE "[[:space:]]bl[[:space:]].*<wdt_arm_seconds>" build/calls.txt
    '';
    installPhase = ''
      mkdir -p "$out"
      cp build/{symbols.txt,calls.txt,size.txt} "$out/"
    '';
  });
in pkgs.runCommandCC "siliconforest-j314s-el2-watchdog-check" { nativeBuildInputs = [ pkgs.python3 ]; } ''
  mkdir -p "$out" t/m1-native-boot/b1/src t/j314s-el2
  cp ${link}/{symbols.txt,calls.txt,size.txt} "$out/"
  cp ${../m1-native-boot/b1/src/pdsf_boot.c} t/m1-native-boot/b1/src/pdsf_boot.c
  cp ${../m1-native-boot/b1/src}/pdsf.{c,h} t/m1-native-boot/b1/src/
  cp ${./watchdog.py} t/j314s-el2/watchdog.py
  cp ${./watchdog.c} t/j314s-el2/watchdog.c
  cp ${./test_watchdog.py} t/j314s-el2/test_watchdog.py
  SF_AURA=${aura} python3 -B t/j314s-el2/test_watchdog.py -v > "$out/tests.txt" 2>&1 || { cat "$out/tests.txt"; exit 1; }
''
