# Offline build and test. The output has reports only, nothing bootable.
let
  base = import ../../../release/base-tree.nix { system = "aarch64-linux"; };
  inherit (base) pkgs;
  # Link a complete Aura stage 2 with the given overlays. The image is discarded.
  link = name: overlays: (import ../t6000-stage/aura-link.nix).overrideAttrs (old: {
    pname = "siliconforest-j314s-cpuargs-${name}";
    nativeBuildInputs = old.nativeBuildInputs ++ [ pkgs.python3 ];
    postPatch = old.postPatch + overlays;
    buildPhase = old.buildPhase + ''
      llvm-objdump -d --no-show-raw-insn --disassemble-symbols=pdsf_boot_records \
        build/aura-raw.elf > build/calls.txt
    '';
    installPhase = ''
      mkdir -p "$out"/{build,objects,src}
      cp build/log_table.h "$out/build/"
      cp build/{pdsf,pdsf_boot}.o "$out/objects/"
      cp src/{xnuboot.h,types.h,soc.h,log_print.h,log_decode.h,pdsf_boot.c} "$out/src/"
      cp build/{symbols.txt,calls.txt,size.txt} "$out/"
    '';
  });
  release = link "release" "";
  lab = link "lab" ''
    mkdir hold cpuargs
    cp ${../j314s-hold/overlay.py} hold/overlay.py
    cp ${../j314s-hold/strict.inc} hold/strict.inc
    cp ${./overlay.py} cpuargs/overlay.py
    cp ${./cpuargs.inc} cpuargs/cpuargs.inc
    python3 hold/overlay.py src/pdsf_boot.c
    python3 cpuargs/overlay.py src/pdsf_boot.c
  '';
in pkgs.runCommandCC "siliconforest-j314s-cpuargs-check" { nativeBuildInputs = [ pkgs.python3 ]; } ''
  mkdir "$out" bin
  cp ${lab}/{symbols.txt,calls.txt,size.txt} "$out/"
  for sym in pdsf_cmdline_cpus sf_finish_hold smp_start_secondaries smp_call4; do
    grep -qE "[[:space:]]bl[[:space:]].*<$sym>" ${lab}/calls.txt
  done
  build() {
    cc -O2 -no-pie -I"$2/src" ${./stage.c} "$2"/objects/{pdsf_boot,pdsf}.o \
      -Wl,--unresolved-symbols=ignore-all -o "bin/$1"
  }
  build release ${release}
  build lab ${lab}

  t=tree/integrations/siliconforest
  mkdir -p $t/m1-native-boot $t/t6000-stage
  cp -r ${../m1-native-boot/b1} $t/m1-native-boot/b1
  cp ${../t6000-stage}/aura-schema.[ch] $t/t6000-stage/
  cp -r ${../j314s-hold} $t/j314s-hold
  cp -r ${./.} $t/j314s-cpuargs
  export SF_STAGES="$PWD/bin" SF_LAB=${lab} SF_QEMU=${pkgs.qemu}/bin/qemu-aarch64
  export SF_XNU=${base.renamed}/src/Kernel/xnu
  python3 -B $t/j314s-cpuargs/test_cpuargs.py -v 2>&1 | tee "$out/tests.txt"
''
