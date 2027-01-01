# Link-only check. Keep the reader unreachable from payload_run.
let
  startup = import ./aura-startup.nix;
  inherit (import ../../../release/base-tree.nix { system = "aarch64-linux"; }) pkgs;
in startup.overrideAttrs (old: {
  pname = "siliconforest-aura-file-abi";
  postPatch = old.postPatch + ''
    cp ${../m1-native-boot/install/src/pdsf_file.c} src/pdsf_file.c
    cp ${./aura-file.h} src/aura-file.h
    cat ${./aura-file.rs} >> rust/src/chainload.rs
    chmod u+w src/pdsf_file.c
    python3 -B ${./adapt_reader.py}
    sed -i '/^BUILD_OBJS :=/i OBJECTS += pdsf_file.o' Makefile
    echo 'LDFLAGS += -u pdsf_boot_file' >> Makefile
  '';
  buildPhase = old.buildPhase + ''
    llvm-objdump -d --no-show-raw-insn --disassemble-symbols=pdsf_boot_file \
      build/aura-raw.elf > build/file-dispatch.txt
    for sym in rust_load_image rust_free_image secboot_check_payloads aura_pdsf_verified_end pdsf_boot_records; do
      grep -E "[[:space:]]bl?[[:space:]].*<$sym>" build/file-dispatch.txt
    done
    if grep -q '<pdsf_boot_file>' build/dispatch.txt; then exit 1; fi
    cp src/aura-file.h headers/
    cc -O2 -UNDEBUG -Iheaders ${./test_aura_file.c} -o build/test-file
    ${pkgs.qemu}/bin/qemu-aarch64 -cpu max build/test-file
    rustc --crate-name file_policy --test ${./aura-file.rs} -o build/test-marker
    build/test-marker > build/marker.log
  '';
  installPhase = old.installPhase + ''
    cp build/{file-dispatch.txt,marker.log} "$out/"
  '';
})
