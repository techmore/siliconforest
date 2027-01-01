# Offline build and test. The output has reports only, nothing bootable.
#   SF_ADT_COLLECTION=/path/to/aurora-adt nix-build --no-out-link
{ collection ? builtins.getEnv "SF_ADT_COLLECTION" }:
let
  base = import ../../../release/base-tree.nix { system = "aarch64-linux"; };
  inherit (base) pkgs;
  # Aura with the lab entry, CPU, hold, handoff and storage changes, and the same with this check.
  aura = (import ../t6000-stage/aura.nix).src;
  before = (import ../j314s-entry/combined.nix).stages.entry-audit;
  after = before.overrideAttrs (old: {
    pname = "siliconforest-j314s-adt-transfer-link";
    postPatch = old.postPatch + ''
      install -m644 ${./transfer.h} src/transfer.h
      install -m644 ${./transfer.c} src/transfer.c
      python3 ${./overlay.py} src/pdsf_boot.c
      sed -i '/^BUILD_OBJS :=/i OBJECTS += transfer.o' Makefile
    '';
    buildPhase = old.buildPhase + ''
      grep -q " T j314s_transfer$" build/symbols.txt
      grep -qE "[[:space:]]bl[[:space:]].*<j314s_transfer>" build/calls.txt
      # The object may use nothing but string routines.
      llvm-nm -u build/transfer.o | sed 's/.* //' | sort > build/transfer-imports.txt
      if grep -vxE 'memcpy|memcmp|memchr|memset|strcmp|strncmp|strlen' build/transfer-imports.txt; then exit 1; fi
    '';
    installPhase = old.installPhase + ''
      cp build/transfer.o "$out/objects/"
      cp src/transfer.[ch] "$out/src/"
      cp build/transfer-imports.txt "$out/"
    '';
  });
  trees = pkgs.runCommand "siliconforest-aurora-t6000-trees" { } (
    assert collection != "" || throw "set SF_ADT_COLLECTION to an Aurora device tree checkout";
    pkgs.lib.concatMapStrings (path: ''
      install -Dm444 ${builtins.path { path = /. + collection + "/${path}"; name = "tree.txt"; }} "$out/${path}"
    '') [
      "extracted/13.5/t6000-j314s.txt" "extracted/26.6.2/t6000-j314s.txt"
      "extracted/27.2/t6000-j314s.txt" "extracted/27.3/t6000-j314s.txt" "live/13.5/t6000-j316s.txt"
    ]);
in pkgs.runCommandCC "siliconforest-j314s-adt-transfer-check" {
  nativeBuildInputs = [ pkgs.python3 ];
  passthru = { inherit before after; };
} ''
  mkdir -p "$out" bin xnu
  # Only the call and its header are added to the boot path.
  diff ${before}/src/pdsf_boot.c ${after}/src/pdsf_boot.c > "$out/loader.diff" || test $? = 1
  if grep '^<' "$out/loader.diff"; then exit 1; fi
  cp ${after}/{size,transfer-imports}.txt "$out/"

  build() {
    # Each loader has its own table of packed log strings.
    mkdir "headers-$1"
    cp -r $2/{src,build} "headers-$1/"
    cp ${aura}/config.h "headers-$1/"
    link="cc -O2 -no-pie -Iheaders-$1/src ${./harness.c} $3 $2/objects/librust.a -Wl,--gc-sections"
    $link -Wl,--warn-unresolved-symbols -o bin/$1 2> link.txt
    sed -n "s/.*undefined reference to .\([A-Za-z_0-9]*\).*/\1/p" link.txt | sort -u > "$out/traps-$1.txt"
    {
      echo 'void unexpected(const char *);'
      sed 's/.*/void &(void) { unexpected("&"); }/' "$out/traps-$1.txt"
    } > traps.c
    $link -fno-builtin traps.c -o bin/$1
  }
  o=${before}/objects
  build before ${before} "$o/pdsf_boot.o $o/pdsf.o $o/handoff.o $o/adt.o"
  o=${after}/objects
  build after ${after} "$o/pdsf_boot.o $o/pdsf.o $o/handoff.o $o/adt.o $o/transfer.o"

  python3 ${./cut.py} ${base.renamed}/src/Kernel/xnu xnu
  cc -O1 -g -w -fsanitize=address,undefined -fno-sanitize=alignment -fno-sanitize-recover=all \
    -Ixnu ${./xnu_view.c} -o bin/xnu-view
  cc -O1 -g -Wall -Wextra -Werror -DPDSF_HOST -fsanitize=address,undefined -fno-sanitize-recover=all \
    -I${after}/src ${./check.c} ${after}/src/transfer.c -o bin/check

  t=tree/integrations/siliconforest
  mkdir -p $t/{m1-native-boot,t6000-stage,j314s-handoff,j314s-adt-transfer}
  cp -r ${../m1-native-boot/b1} $t/m1-native-boot/b1
  cp ${../t6000-stage/test_stage.py} $t/t6000-stage/test_stage.py
  cp ${../j314s-handoff/test_handoff.py} $t/j314s-handoff/test_handoff.py
  cp ${./aurora.py} $t/j314s-adt-transfer/aurora.py
  cp ${./fixtures.py} $t/j314s-adt-transfer/fixtures.py
  cp ${./test_transfer.py} $t/j314s-adt-transfer/test_transfer.py
  cp ${./overlay.py} $t/j314s-adt-transfer/overlay.py
  export SF_BIN="$PWD/bin" SF_QEMU=${pkgs.qemu}/bin/qemu-aarch64 SF_ADT_COLLECTION=${trees}
  export SF_BEFORE=${before}/src/pdsf_boot.c SF_AFTER=${after}/src/pdsf_boot.c
  # The parts share nothing, so they run side by side. Each must pass.
  run() {
    python3 -B $t/j314s-adt-transfer/test_transfer.py $1 > "$out/tests-$1.txt" 2>&1 || { cat "$out/tests-$1.txt"; return 1; }
  }
  jobs=
  for part in Handover Refusals Check Overlay; do
    run $part & jobs="$jobs $!"
  done
  for job in $jobs; do wait $job; done
''
