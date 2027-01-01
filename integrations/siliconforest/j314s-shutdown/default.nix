# SPDX-License-Identifier: MIT
# Offline build and test of nvme-t6000-handoff.patch. The output has reports only.
let
  inherit (import ../../../release/base-tree.nix { system = "aarch64-linux"; }) pkgs;
  aura = (import ../t6000-stage/aura.nix).src;
  patched = pkgs.applyPatches {
    name = "aura-j314s-shutdown-source";
    src = aura;
    patches = [ ./nvme-t6000-handoff.patch ];
    patchFlags = [ "-p1" "--fuzz=0" ];
  };

  # The transport check's stage link and reader. Its fake power controller can refuse a reset.
  transport = import ../j314s-transport/programs.nix { };
  reader = patches: transport.overrideAttrs (old:
    let
      overlay = "python3 -B ${../j314s-transport/overlay.py} transport/c/controller.c\n";
      build = builtins.replaceStrings [ overlay ] [ (overlay + ''
        substituteInPlace transport/c/controller.c --replace-fail '    (void)die, (void)name;' \
          '    (void)die, (void)name; if (getenv("SF_RESET_REFUSED")) return -1;'
        sed -i '/^#define T8132 /i #define T6000 0x6000' transport/c/host.h
      '') ] old.buildPhase;
    in assert build != old.buildPhase; {
      pname = "siliconforest-j314s-shutdown-reader";
      patches = (old.patches or [ ]) ++ patches;
      patchFlags = [ "-p1" "--fuzz=0" ];
      buildPhase = build;
      # The patched stage links, and its chip and signature checks are the pinned ones.
      installPhase = old.installPhase + ''
        grep -q 'if (chip_id != T8103)' src/pdsf_boot.c
        sha256sum src/{secboot,pdsf_boot,pdsf,pdsf_file,nvme}.c > "$out/guards.txt"
        cp build/signature.log "$out/"
      '';
    });
  pinned = reader [ ];
  overlay = reader [ ./nvme-t6000-handoff.patch ];
  python = pkgs.python3.withPackages (p: [ p.pytest ]);
  disk = [ python pkgs.dosfstools pkgs.mtools pkgs.util-linux ];
  qemu = "${pkgs.qemu}/bin/qemu-aarch64";
  check = name: tools: pkgs.runCommand "siliconforest-j314s-shutdown-${name}" { nativeBuildInputs = tools; };

  # Independent parts, so that Nix can run them side by side.
  parts = {
    shutdown = check "driver" [ python pkgs.llvmPackages_21.clang ] ''
      mkdir "$out" programs here
      diff -rq ${aura} ${patched} > changed || true
      test "$(wc -l < changed)" = 1
      grep -q 'src/nvme.c differ$' changed
      cp ${./build.sh} here/build.sh
      cp ${./host.h} here/host.h
      cp ${./ans.c} here/ans.c
      sh here/build.sh ${aura} ${aura}/src/nvme.c programs/pinned
      sh here/build.sh ${aura} ${patched}/src/nvme.c programs/overlay
      python3 -B ${./test_shutdown.py} --programs programs -v > "$out/shutdown.txt" 2>&1 || { cat "$out/shutdown.txt"; exit 1; }
    '';
    reader = check "reader-check" disk ''
      mkdir "$out"
      # Only nvme.c may differ between the two stages.
      diff ${pinned}/guards.txt ${overlay}/guards.txt > guards || true
      test "$(grep -c '^<' guards)" = 1
      grep -q ' src/nvme.c$' guards
      cp ${overlay}/guards.txt ${overlay}/signature.log "$out/"
      SF_TRANSPORT=${../j314s-transport} python3 -B ${./test_reader.py} --qemu ${qemu} \
        --pinned ${pinned} --overlay ${overlay} -v > "$out/reader.txt" 2>&1 || { cat "$out/reader.txt"; exit 1; }
    '';
    # The transport check itself, on the patched source.
    transport = check "transport" disk ''
      mkdir "$out" logs
      grep -o "def test_[a-z_]*" ${../j314s-transport/test_transport.py} | sed "s/def //" > cases
      xargs -P 4 -I{} sh -c "python3 -B ${../j314s-transport/test_transport.py} --qemu ${qemu} \
        --programs ${overlay} --jobs 2 -v Transport.{} > logs/{} 2>&1" < cases || { tail -n 60 logs/*; exit 1; }
      cat logs/* > "$out/transport.txt"
      test "$(grep -c "ok$" "$out/transport.txt")" = "$(wc -l < cases)"
    '';
    # Aura's own NVMe tests, which cover the later chips too. One of them stubs pmgr_reset() as
    # void and knows only some chips; the patched file needs both there.
    aura = check "aura-tests" [ python pkgs.llvmPackages_21.clang ] ''
      mkdir -p "$out" tree/tests
      cp -r ${aura}/tests/python tree/tests/python
      chmod -R u+w tree
      cd tree
      substituteInPlace tests/python/test_nvme_adoption.py \
        --replace-fail "static void pmgr_reset(u8 die, const char *name) { resets++; event('R'); }" \
          "static int pmgr_reset(u8 die, const char *name) { resets++; event('R'); return 0; }" \
        --replace-fail '#define T6040 0x6040' '#define T6040 0x6040
      #define T6000 0x6000'
      for v in ${aura} ${patched}; do
        ln -sfn $v/src src
        CC=clang python3 -B -m pytest -p no:cacheprovider -q tests/python/test_nvme_*.py \
          >> "$out/aura-tests.txt" 2>&1 || { cat "$out/aura-tests.txt"; exit 1; }
      done
    '';
  };
in pkgs.symlinkJoin {
  name = "siliconforest-j314s-shutdown-check";
  paths = builtins.attrValues parts;
  passthru = parts // { inherit patched pinned overlay; };
}
