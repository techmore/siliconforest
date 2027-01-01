# SPDX-License-Identifier: MIT
# Use the protected full-probe configuration, including generated offsets.
let
  base = import ../../../release/base-tree.nix { system = "aarch64-linux"; };
  objects = "start.o caches_asm.o arm_init.o amcc_rorgn.o arm_vm_init.o data.o machine_routines_asm.o pinst.o";
  ld = base.pd.packages.aarch64-linux.native-ld;
  llvm = base.pkgs.llvmPackages_21.llvm;
in (import ./full-probe.nix).overrideAttrs (old: {
  name = "siliconforest-t6000-entry-link";
  postPatch = old.postPatch + ''
    cd src/Kernel/xnu
    substituteInPlace CMakeLists.txt --replace-fail '-C <SOURCE_DIR> install ARCH_CONFIGS=' '-C <SOURCE_DIR> build ARCH_CONFIGS='
    substituteInPlace Makefile --replace-fail 'COMP_SUBDIRS_ARM64 = $(ALL_SUBDIRS)' 'COMP_SUBDIRS_ARM64 = osfmk'
    substituteInPlace makedefs/MakeInc.kernel --replace-fail 'do_build_all:: do_build_kernel' '# partial link only'
    substituteInPlace makedefs/MakeInc.kernel --replace-fail 'do_build_all:: do_build_compile_commands_json' '# no whole-kernel database'
    substituteInPlace osfmk/conf/Makefile.template --replace-fail 'do_all: $(COMPONENT).filelist' 'do_all: ${objects}'
    cd ../../..
  '';
  installPhase = ''
    set -x
    mkdir "$out"
    for f in ${objects} assym.s; do
      src=$(find build-nix -path "*/DEVELOPMENT_ARM64_T6000/*/$f" -type f)
      test -s "$src"
      cp "$src" "$out/$f"
    done
    cd "$out"
    ${ld}/bin/ld -r -Z -keep_private_externs -arch arm64 -platform_version macos 26.5 26.5 \
       -o entry.o ${objects}
    ${llvm}/bin/llvm-nm entry.o >symbols
    grep -q ' T __start$' symbols
    grep -q ' T _arm_init$' symbols
    export LC_ALL=C
    ${llvm}/bin/llvm-nm -uj start.o | sort -u >startup-imports
    ${llvm}/bin/llvm-nm -uj entry.o | sort -u >entry-imports
    comm -12 startup-imports entry-imports >startup-unresolved
    printf '%s\n' _ExceptionVectorsBase __mh_execute_header _cpu_ttep | diff -u - startup-unresolved
    grep -q ' T _arm_vm_init$' symbols
    ${llvm}/bin/llvm-nm -gUj entry.o >defined
    grep -Fxq _pinst_spsel_1 defined
    ! grep -q '_SleepToken$' symbols || exit 1
    ${llvm}/bin/llvm-objdump -d start.o >disassembly
    grep -A1 '#0x9b200000' disassembly | grep -q 'movk.*#0x3, lsl #32'
  '';
  dontFixup = true;
})
