# Opt-in, stop-only Aura patch. The output contains no bootable image.
let
  inherit (import ../../../release/base-tree.nix { system = "aarch64-linux"; }) pkgs;
  link = import ./aura-link.nix;
in link.overrideAttrs (old: {
  pname = "siliconforest-aura-startup-check";
  buildPhase = builtins.replaceStrings [
    "mv build objects"
    "ESP_STAGE2=1 ARCH="
    "for sym in pdsf_boot pdsf_boot_records sf_finish_hold _pdsf_el2_start _start;"
  ] [
    ''
      mv build objects
      cp ${./aura-startup.c} src/aura-startup.c
      sed -i '/--undefined=pdsf_boot/d; /^BUILD_OBJS :=/i OBJECTS += aura-startup.o' Makefile
      # Only the copy in this derivation changes. Stop even on the originally
      # supported chip, immediately after the unchanged T8103 rejection.
      substituteInPlace src/pdsf_boot.c --replace-fail \
        'fail("this stage boots T8103 only (chip 0x%x)\n", chip_id);' \
        'fail("this stage boots T8103 only (chip 0x%x)\n", chip_id);
          fail("Aura startup lab: stop before hardware initialization\n");'
      grep -A1 'if (chip_id != T8103)' src/pdsf_boot.c | grep -q 'this stage boots T8103 only'
      cat >> src/secboot.c <<'END'

const u8 *aura_pdsf_verified_end(void)
{
    if (!log_cnt || mlog[log_cnt - 1].verdict != SECBOOT_VERIFIED)
        return NULL;
    return covered_end;
}
END
      substituteInPlace src/payload.c --replace-fail \
        'if (secboot_check_payloads(p, &p)) {
            next_stage.entry = NULL;
            return -1;
        }' \
        'if (secboot_check_payloads(p, &p)) {
            next_stage.entry = NULL;
            return -1;
        }
        extern const u8 *aura_pdsf_verified_end(void);
        extern int aura_pdsf_start(const u8 *, const u8 *);
        int sf = aura_pdsf_start(p, aura_pdsf_verified_end());
        if (sf <= 0) {
            next_stage.entry = NULL;
            return -1;
        }'
    ''
    "ESP_STAGE2=1 SECBOOT=audit ARCH="
    "for sym in _start run_actions payload_run secboot_check_payloads aura_pdsf_verified_end aura_pdsf_start pdsf_boot_records pdsf_scan;"
  ] old.buildPhase + ''
    llvm-objdump -d --no-show-raw-insn --disassemble-symbols=run_actions,payload_run,aura_pdsf_start,pdsf_boot_records \
      build/aura-raw.elf > build/dispatch.txt
    for sym in payload_run secboot_check_payloads aura_pdsf_verified_end aura_pdsf_start pdsf_boot_records pdsf_scan; do
      grep -E "[[:space:]]bl?[[:space:]].*<$sym>" build/dispatch.txt
    done
    mkdir headers
    cp src/{xnuboot.h,types.h,log_print.h,log_decode.h} headers/
    cc -O2 -no-pie -Iheaders ${./test_aura_startup.c} build/{aura-startup,pdsf_boot,pdsf}.o \
      -Wl,--gc-sections -o build/startup-test
    ${pkgs.qemu}/bin/qemu-aarch64 -cpu max build/startup-test > build/startup.log
    grep -q 'this stage boots T8103 only (chip 0x6000)' build/startup.log
    grep -q 'Aura startup lab: stop before hardware initialization' build/startup.log
  '';
  installPhase = old.installPhase + ''
    cp build/{dispatch.txt,startup.log} "$out/"
    mkdir -p "$out/bin"
    cp build/startup-test "$out/bin/"
    ln -s ${pkgs.qemu}/bin/qemu-aarch64 "$out/bin/"
  '';
})
