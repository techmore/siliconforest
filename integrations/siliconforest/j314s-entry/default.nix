# Offline build and test. The output has reports only, nothing bootable.
let
  inherit (import ../../../release/base-tree.nix { system = "aarch64-linux"; }) pkgs;
  aura = (import ../t6000-stage/aura.nix).src;
  fixtures = pkgs.runCommand "siliconforest-j314s-entry-fixtures" {
    nativeBuildInputs = [ pkgs.python3 ];
  } ''
    mkdir -p tree/m1-native-boot tree/t6000-stage
    cp -r ${../m1-native-boot/b1} tree/m1-native-boot/b1
    cp ${../t6000-stage/test_stage.py} tree/t6000-stage/test_stage.py
    python3 -B ${./fixtures.py} ${aura} "$PWD/tree/t6000-stage" "$out"
  '';
  stages = import ./stages.nix { key = "${fixtures}/key.pub"; };
in pkgs.runCommandCC "siliconforest-j314s-entry-check" {
  nativeBuildInputs = [ pkgs.python3 ];
  passthru = { inherit fixtures stages; };
} ''
  mkdir "$out" bin
  # The dispatch is the only source difference: one block in payload.c and a reader in secboot.c.
  for policy in audit enforce; do
    case $policy in
      audit) stock=${stages.stock-audit} entry=${stages.entry-audit} ;;
      enforce) stock=${stages.stock-enforce} entry=${stages.entry-enforce} ;;
    esac
    cmp $stock/src/main.c $entry/src/main.c
    cmp $stock/src/pdsf_boot.c $entry/src/pdsf_boot.c
    cmp $stock/build/build_cfg.h $entry/build/build_cfg.h
    for file in payload secboot; do
      diff $stock/src/$file.c $entry/src/$file.c > "$out/$file-$policy.diff" || test $? = 1
      if grep '^<' "$out/$file-$policy.diff"; then exit 1; fi
    done
    if grep -E 'aura_pdsf|pdsf_boot' $stock/payload_run.txt; then exit 1; fi
    grep -q '<aura_pdsf_start>' $entry/payload_run.txt
  done
  cmp "$out/payload-audit.diff" "$out/payload-enforce.diff"
  # The chip check is the release text, and nothing is added after it.
  for src in ${../m1-native-boot/b1/src/pdsf_boot.c} ${stages.entry-enforce}/src/pdsf_boot.c; do
    grep -n -A3 'chip_id != T8103' $src > check
    if test -e first; then cmp first check; else mv check first; fi
  done

  build() {
    link="cc -O2 -no-pie -I$2/src ${./fixture.c} $2/objects/*.o $2/objects/librust.a \
      -Wl,--gc-sections,--defsym=_base=0x40000000,--defsym=_payload_start=0x41000000"
    $link -Wl,--warn-unresolved-symbols -o bin/$1 2> link.txt
    sed -n "s/.*undefined reference to .\([A-Za-z_0-9]*\).*/\1/p" link.txt | sort -u > "$out/traps-$1.txt"
    {
      echo 'void unexpected(const char *);'
      sed 's/.*/void &(void) { unexpected("&"); }/' "$out/traps-$1.txt"
    } > traps-$1.c
    $link -fno-builtin traps-$1.c -o bin/$1
  }
  build stock-audit ${stages.stock-audit}
  build stock-enforce ${stages.stock-enforce}
  build entry-audit ${stages.entry-audit}
  build entry-enforce ${stages.entry-enforce}

  export SF_BIN="$PWD/bin" SF_FIXTURES=${fixtures} SF_QEMU=${pkgs.qemu}/bin/qemu-aarch64
  python3 -B ${./test_entry.py} -v 2>&1 | tee "$out/tests.txt"
  for policy in audit enforce; do
    $SF_QEMU -cpu max bin/entry-$policy ${fixtures}/t6000.adt ${fixtures}/pdsf-signed > "$out/refusal-$policy.txt"
  done
''
