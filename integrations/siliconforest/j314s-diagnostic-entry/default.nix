# Offline build and test. The output has reports only, nothing bootable.
let
  inherit (import ../../../release/base-tree.nix { system = "aarch64-linux"; }) pkgs;
  aura = (import ../t6000-stage/aura.nix).src;
  fixtures = pkgs.runCommand "siliconforest-j314s-diagnostic-entry-fixtures" {
    nativeBuildInputs = [ pkgs.python3 ];
  } ''
    mkdir -p tree/m1-native-boot tree/t6000-stage
    cp -r ${../m1-native-boot/b1} tree/m1-native-boot/b1
    cp ${../t6000-stage/test_stage.py} tree/t6000-stage/test_stage.py
    python3 -B ${./cases.py} ${aura} "$PWD/tree/t6000-stage" "$out"
  '';
  stages = import ./stages.nix { key = "${fixtures}/key.pub"; };
  # Linux test processes, not stages.
  processes = pkgs.runCommandCC "siliconforest-j314s-diagnostic-entry-processes" {} ''
    mkdir -p "$out/bin"
    cd "$out"
    # Against the existing dispatch, the only source difference is the added call. The loader
    # with its chip check, the signature code and the configuration are the same bytes.
    for policy in audit enforce; do
      case $policy in
        audit) old=${stages.entry-audit} new=${stages.diagnostic-audit} ;;
        enforce) old=${stages.entry-enforce} new=${stages.diagnostic-enforce} ;;
      esac
      for file in src/main.c src/secboot.c src/pdsf_boot.c build/build_cfg.h; do
        cmp $old/$file $new/$file
      done
      diff $old/src/payload.c $new/src/payload.c > payload-$policy.diff || test $? = 1
      if grep '^<' payload-$policy.diff; then exit 1; fi
      test "$(grep -c '^>' payload-$policy.diff)" = 2
      cp $new/calls.txt calls-$policy.txt
      # The chip check is the release text, and nothing is added after it.
      for src in ${../m1-native-boot/b1/src/pdsf_boot.c} $new/src/pdsf_boot.c; do
        grep -n -A3 'chip_id != T8103' $src | cmp - <(
          grep -n -A3 'chip_id != T8103' ${../m1-native-boot/b1/src/pdsf_boot.c})
      done
    done

    # The fixture of ../j314s-entry, with its memory at the J314s DRAM base.
    sed -e 's/^#define RAM     0x40000000ul/#define RAM     0x10000000000ul/' \
        -e 's/^#define TREE    0x40800000ul/#define TREE    0x10000800000ul/' \
        -e 's/^#define PAYLOAD 0x41000000ul/#define PAYLOAD 0x10001000000ul/' \
        ${../j314s-entry/fixture.c} > fixture.c
    test "$(diff ${../j314s-entry/fixture.c} fixture.c | grep -c '^>')" = 3
    link() { bash ${./link.sh} "$1" "$2" fixture.c ${./harness.c} "traps-$1.txt"; }
    link entry-audit ${stages.entry-audit} &
    link entry-enforce ${stages.entry-enforce} &
    link diagnostic-audit ${stages.diagnostic-audit} &
    link diagnostic-enforce ${stages.diagnostic-enforce} &
    for job in $(jobs -p); do wait $job; done
  '';
  check = name: text: pkgs.runCommandCC "siliconforest-j314s-diagnostic-entry-${name}" {
    nativeBuildInputs = [ pkgs.python3 ];
  } ''
    export SF_BIN=${processes}/bin SF_FIXTURES=${fixtures} SF_QEMU=${pkgs.qemu}/bin/qemu-aarch64
    mkdir "$out"
    ${text}
  '';
  tests = check "tests" ''
    python3 -B ${./test_diagnostic_entry.py} -v 2>&1 | tee "$out/tests.txt"
    for policy in audit enforce; do
      env $(cat $SF_BIN/diagnostic-$policy.env) $SF_QEMU -cpu max $SF_BIN/diagnostic-$policy \
        ${fixtures}/j314s.adt ${fixtures}/signed > "$out/stop-$policy.txt" || test $? = 42
    done
  '';
  mutants = check "mutants" ''
    ln -s ${processes}/bin bin
    python3 -B ${./check_mutants.py} ${./dispatch.c} ${./link.sh} ${processes}/fixture.c \
      ${./harness.c} ${./test_diagnostic_entry.py} ${stages.diagnostic-audit} \
      ${stages.diagnostic-enforce} 2>&1 | tee "$out/mutants.txt"
  '';
  # The standalone Aura diagnostic at EL1 on QEMU's virt machine, from reset to its loop.
  emulation = pkgs.runCommand "siliconforest-j314s-diagnostic-entry-emulation" {
    nativeBuildInputs = [ pkgs.python3 pkgs.qemu pkgs.llvmPackages_21.clang-unwrapped
                          pkgs.llvmPackages_21.llvm ];
  } ''
    mkdir -p sf/t6000-stage sf/m1-native-boot/b1 "$out"
    cp -r ${../t6000-emulation} sf/t6000-emulation
    cp ${../t6000-stage}/{verify,test_stage}.py sf/t6000-stage/
    cp ${../m1-native-boot/b1}/{test_b1,pdsf_pack}.py sf/m1-native-boot/b1/
    python3 -B sf/t6000-emulation/run.py ${import ../t6000-stage/aura.nix} \
      > "$out/emulation.txt"
  '';
in pkgs.runCommand "siliconforest-j314s-diagnostic-entry-check" {
  passthru = { inherit fixtures stages processes tests mutants emulation; };
} ''
  mkdir "$out"
  cp ${tests}/*.txt ${emulation}/*.txt ${mutants}/*.txt ${processes}/*.{txt,diff} "$out/"
''
