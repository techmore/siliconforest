# Standalone offline stage-2 diagnostic, intentionally absent from release outputs.
let
  base = import ../../../release/base-tree.nix { system = "aarch64-linux"; };
  stage = (import ../../../release/boot-stages.nix { inherit base; }).stage2;
  inherit (base) pkgs;
in stage.overrideAttrs (old: {
  pname = "siliconforest-j314s-stage2-diagnostic";
  dontFixup = true;
  nativeBuildInputs = [ pkgs.llvmPackages_21.clang-unwrapped pkgs.llvmPackages_21.lld
                        pkgs.llvmPackages_21.llvm pkgs.python3 ];
  postPatch = old.postPatch + ''
    cp ${./entry.S} src/entry.S
    cp ${./diagnostic.c} src/diagnostic.c
  '';
  buildPhase = ''
    runHook preBuild
    mkdir -p build
    M1N1_VERSION_TAG=${old.version}-j314s-diagnostic make USE_CLANG=1 RELEASE=1 CHAINLOADING=1 \
      SF_INSTALLED=1 SF_KERNEL_FILE=1 ARCH=aarch64-none-elf \
      BUILD_ALL_OBJS="build/entry.o build/diagnostic.o build/string.o" build/m1n1-raw.elf
    llvm-objcopy -O binary --strip-debug build/m1n1-raw.elf build/j314s.diag
    llvm-nm -n build/m1n1-raw.elf > build/symbols.txt
    llvm-objcopy --remove-section=.rela.dyn build/m1n1-raw.elf build/inspect.elf
    llvm-objdump -d --no-show-raw-insn build/inspect.elf > build/disassembly.txt
    llvm-readelf -S build/m1n1-raw.elf > build/sections.txt
    python3 ${./verify.py} build
    runHook postBuild
  '';
  installPhase = ''
    mkdir -p "$out/share/licenses/m1n1"
    cp LICENSE "$out/share/licenses/m1n1/LICENSE"
    cp build/{j314s.diag,symbols.txt,disassembly.txt,sections.txt} "$out/"
    cp build/m1n1-raw.elf "$out/j314s.elf"
  '';
})
