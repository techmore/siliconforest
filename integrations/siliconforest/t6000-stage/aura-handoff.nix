# Offline Linux test only. Link actual ARM64 Aura objects with hardware paths discarded.
let
  base = import ../../../release/base-tree.nix { system = "aarch64-linux"; };
  inherit (base) pkgs;
  loader = import ./aura-loader.nix;
  src = ../m1-native-boot/b1/src;
in pkgs.runCommandCC "siliconforest-aura-handoff-test" {
  nativeBuildInputs = [ pkgs.llvmPackages_21.llvm ];
} ''
  grep -Fq 'chip_id != T8103' ${src}/pdsf_boot.c
  grep -Fq 'pdsf_cmdline_cpus(cfg.bootargs, PDSF_J293_CPUS)' ${src}/pdsf_boot.c
  mkdir -p "$out/bin"
  cp ${./aura-schema.h} aura-schema.h
  cc -O2 -no-pie -DPDSF_HOST -I${src} -I. ${./aura-handoff.c} ${loader}/loader.o \
    -Wl,--gc-sections -o "$out/bin/test"
  llvm-nm --defined-only "$out/bin/test" > "$out/symbols"
  for sym in aura_offline_cpus pdsf_macho_info pdsf_macho_load pdsf_layout pdsf_cmdline_cpus pdsf_root_check; do
    grep -q " T $sym$" "$out/symbols"
  done
  if grep -E ' (pdsf_boot|smp_|sf_finish_hold|_pdsf_el2_)' "$out/symbols"; then exit 1; fi
  ${pkgs.qemu}/bin/qemu-aarch64 -cpu max "$out/bin/test" --cpu-profiles
  ln -s ${pkgs.qemu}/bin/qemu-aarch64 "$out/bin/qemu-aarch64"
''
