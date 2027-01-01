# SPDX-License-Identifier: MIT
# Objects of two complete Aura stage 2 links with the J314s overlays and the file reader, before
# and after the heap overlay. The signature policy is enforced. No image is kept.
{ key }:
let
  inherit (import ../../../release/base-tree.nix { system = "aarch64-linux"; }) pkgs;
  link = import ../j314s-handoff/overlay.nix {
    inherit pkgs;
    stage = import ../t6000-stage/aura-link.nix;
  };
  development = import ../j314s-loader/development.nix;
  stage = name: heap: link.overrideAttrs (old: {
    pname = "siliconforest-j314s-heap-${name}";
    patches = (old.patches or []) ++ [ ../j314s-shutdown/nvme-t6000-handoff.patch ];
    patchFlags = [ "-p1" "--fuzz=0" ];
    postPatch = old.postPatch + ''
      cp ${../m1-native-boot/install/src/pdsf_file.c} src/pdsf_file.c
      cp ${../t6000-stage/aura-file.h} src/aura-file.h
      cat ${../t6000-stage/aura-file.rs} >> rust/src/chainload.rs
      chmod u+w src/*.c
      python3 -B ${../t6000-stage/adapt_reader.py}
      sed -i '/^BUILD_OBJS :=/i OBJECTS += pdsf_file.o' Makefile
      echo 'LDFLAGS += -u pdsf_boot_file' >> Makefile
      substituteInPlace src/secboot.c --replace-fail \
        '#define SECBOOT_MIN_SECURITY_VERSION 0' '#define SECBOOT_MIN_SECURITY_VERSION 7'
      cat >> src/secboot.c <<'END'

      const u8 *aura_pdsf_verified_end(void)
      {
          if (!log_cnt || mlog[log_cnt - 1].verdict != SECBOOT_VERIFIED)
              return NULL;
          return covered_end;
      }
      END
    '' + pkgs.lib.optionalString heap ''
      cp ${./heap.h} src/sf_heap.h
      cp ${./heap.c} src/sf_heap.c
      python3 -B ${./overlay.py}
    '' + ''
      # The chip check is the release text and nothing is added after it.
      grep -A3 'chip_id != T8103' ${../m1-native-boot/b1/src/pdsf_boot.c} > gate
      grep -A3 'chip_id != T8103' src/pdsf_boot.c | cmp - gate
    '';
    buildPhase = "export SECBOOT_PUBKEY=${key}\n" + builtins.replaceStrings
      [ "ESP_STAGE2=1 ARCH=" ] [ "ESP_STAGE2=1 SECBOOT=enforce ARCH=" ] old.buildPhase;
    installPhase = ''
      mkdir -p "$out"/{build,objects,src}
      cp build/{log_table.h,build_cfg.h} "$out/build/"
      cp build/{heapblock,adt,secboot,sep_csr,pdsf,pdsf_boot,pdsf_el2,pdsf_file,handoff}.o "$out/objects/"
      cp build/dlmalloc/malloc.o build/tinf/{crc32,tinfgzip,tinflate}.o build/librust.a "$out/objects/"
      if test -e build/sf_heap.o; then cp build/sf_heap.o "$out/objects/"; fi
      cp src/*.h src/{nvme,pdsf_boot,pdsf_file}.c "$out/src/"
      cp build/{size,symbols}.txt "$out/"
    '';
  });
in {
  inherit pkgs;
  before = development (stage "before" false);
  after = development (import ../j314s-adt-transfer/apply.nix (stage "after" true));
}
