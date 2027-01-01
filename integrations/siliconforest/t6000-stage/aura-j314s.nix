# Keep the original Aura startup link and denial checks intact. Only the
# Linux process below can call the deeper J314s collection inspector.
let
  startup = import ./aura-startup.nix;
in startup.overrideAttrs (old: {
  pname = "siliconforest-aura-j314s-inspection";
  buildPhase = old.buildPhase + ''
    cp src/{aura-schema.h,pdsf.h,tinf/tinf.h} headers/
    cp ${./aura-md0.h} headers/aura-md0.h
    cc -O2 -no-pie -DPDSF_HOST -Iheaders ${./aura-j314s.c} \
      build/{aura-startup,pdsf_boot,pdsf}.o objects/aura-schema.o \
      build/tinf/{crc32,tinfgzip,tinflate}.o -Wl,--gc-sections -o build/j314s-inspect
    llvm-nm --defined-only build/j314s-inspect > build/inspect-symbols.txt
    for sym in aura_pdsf_start pdsf_boot_records pdsf_scan tinf_crc32 tinf_gzip_uncompress \
               pdsf_macho_info pdsf_macho_load pdsf_adt_rebuild aura_offline_cpus pdsf_layout pdsf_root_check; do
      grep -q " T $sym$" build/inspect-symbols.txt
    done
    if grep -E ' (smp_|sf_finish_hold|_pdsf_el2_|pdsf_boot_file)' build/inspect-symbols.txt; then
      exit 1
    fi
  '';
  installPhase = old.installPhase + ''
    cp build/j314s-inspect "$out/bin/"
    cp build/inspect-symbols.txt "$out/"
  '';
})
