# Relocatable ARM64 link only. No startup, storage, install image or boot target.
let
  source = ../m1-native-boot;
in (import ./aura.nix).overrideAttrs (old: {
  pname = "siliconforest-aura-loader-objects";
  postPatch = ''
    cp ${source}/b1/src/pdsf* src/
    cp ${./aura-schema.h} src/aura-schema.h
    cp ${./aura-schema.c} src/aura-schema.c
    echo '#define PDSF_ROOT_UUID ""' > src/pdsf_root.h
    cat ${./aura-hold.inc} >> src/smp.c
    sed -i '/^extern int boot_cpu_idx;/i u64 smp_get_impl_reg(int);\nint sf_finish_hold(int, u64, u64, u64, u64, u64);' src/smp.h
    substituteInPlace src/pdsf_boot.c --replace-fail 'smp_forget_call(cpu);' \
      'if (sf_finish_hold(cpu, stub + EL2_HOLD_ENTRY, reg, stub, (u64)ack, magic)) fail("hold dispatch mismatch\n");'
    grep -q 'chip_id != T8103' src/pdsf_boot.c
  '';
  buildPhase = ''
    mkdir -p build
    clang --target=aarch64-none-elf -march=armv8.5-a -c ${source}/stub/el2_drop.S -o build/page.o
    llvm-objcopy -O binary build/page.o build/pdsf_el2.bin
    want=$(sed -n "s/^STUB_SHA256 = '\(.*\)'/\1/p" ${source}/native_stub.py)
    echo "$want  build/pdsf_el2.bin" | sha256sum -c -
    objects="build/pdsf_boot.o build/aura-schema.o build/pdsf.o build/pdsf_el2.o build/smp.o build/string.o build/adt.o"
    make USE_CLANG=1 RELEASE=1 CHAINLOADING=1 ARCH=aarch64-none-elf BUILD_ALL_OBJS="$objects" $objects
    ld.lld -r -o build/loader.o $objects
    llvm-nm -u build/loader.o > build/unresolved.txt
    llvm-nm --defined-only build/loader.o > build/defined.txt
    for sym in pdsf_boot aura_offline_cpus smp_get_impl_reg sf_finish_hold _pdsf_el2_start smp_call4; do
      grep -q " $sym$" build/defined.txt
    done
    if grep -E ' (pdsf_|sf_finish_hold|smp_forget_call|smp_get_impl_reg)' build/unresolved.txt; then exit 1; fi
  '';
  installPhase = ''
    mkdir -p "$out"
    cp build/{loader.o,defined.txt,unresolved.txt} "$out/"
  '';
})
