# Standalone offline stage-2 diagnostic, intentionally absent from release outputs.
let
  base = import ../../../release/base-tree.nix { system = "aarch64-linux"; };
  inherit (base) pkgs;
in pkgs.stdenvNoCC.mkDerivation {
  pname = "siliconforest-j314s-aura-diagnostic";
  dontFixup = true;
  nativeBuildInputs = [ pkgs.llvmPackages_21.clang-unwrapped pkgs.llvmPackages_21.lld
                        pkgs.llvmPackages_21.llvm pkgs.python3 ];
  version = "11f47bfdc777da4dbbc44524ffe83883099c4c5e";
  src = pkgs.fetchzip {
    name = "11f47bfdc777da4dbbc44524ffe83883099c4c5e";
    url = "https://codeload.github.com/aurora-silicon/aura/tar.gz/11f47bfdc777da4dbbc44524ffe83883099c4c5e";
    extension = "tar.gz";
    sha256 = "0kwv1ql983y63qawmm9ymkycxi6gf675czbza1qc3mqx5fm9rv28";
  };
  postPatch = ''
    cp ${../m1-native-boot/b1/src}/pdsf.{c,h} src/
    cp ${./entry.S} src/entry.S
    cp ${./diagnostic.c} src/diagnostic.c
  '';
  buildPhase = ''
    runHook preBuild
    mkdir -p build
    make USE_CLANG=1 RELEASE=1 CHAINLOADING=1 \
      SF_INSTALLED=1 SF_KERNEL_FILE=1 ARCH=aarch64-none-elf \
      BUILD_ALL_OBJS="build/entry.o build/diagnostic.o build/string.o" build/aura-raw.elf
    llvm-objcopy -O binary --strip-debug build/aura-raw.elf build/j314s.diag
    llvm-nm -n build/aura-raw.elf > build/symbols.txt
    llvm-objcopy --remove-section=.rela.dyn build/aura-raw.elf build/inspect.elf
    llvm-objdump -d --no-show-raw-insn build/inspect.elf > build/disassembly.txt
    llvm-readelf -S build/aura-raw.elf > build/sections.txt
    python3 ${./verify.py} build
    runHook postBuild
  '';
  installPhase = ''
    mkdir -p "$out/share/licenses/aura"
    cp LICENSE "$out/share/licenses/aura/LICENSE"
    cp build/{j314s.diag,symbols.txt,disassembly.txt,sections.txt} "$out/"
    cp build/aura-raw.elf "$out/j314s.elf"
  '';
}
