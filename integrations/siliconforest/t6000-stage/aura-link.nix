# Non-deployable link test. The normal Aura entry does not invoke pdsf_boot.
let
  loader = import ./aura-loader.nix;
  base = import ../../../release/base-tree.nix { system = "aarch64-linux"; };
  inherit (base) pkgs;
  rust = import ../../../release/rust.nix { inherit pkgs; };
  lock = builtins.fromJSON (builtins.readFile ../../../sources.lock);
  deps = pkgs.rustPlatform.importCargoLock {
    lockFile = loader.src + "/rust/Cargo.lock";
    outputHashes."fatfs-0.4.0" = lock.sources.fatfs.narHash;
  };
in loader.overrideAttrs (old: {
  pname = "siliconforest-aura-link-check";
  nativeBuildInputs = old.nativeBuildInputs ++ [ rust pkgs.stdenv.cc ];
  postPatch = old.postPatch + ''
    sed -i '/^BUILD_OBJS :=/i OBJECTS += pdsf.o pdsf_boot.o pdsf_el2.o' Makefile
    echo 'LDFLAGS += --undefined=pdsf_boot' >> Makefile
  '';
  buildPhase = old.buildPhase + ''
    export CARGO_HOME="$TMPDIR/cargo-home"
    mkdir -p "$CARGO_HOME"
    cp ${deps}/.cargo/config.toml "$CARGO_HOME/config.toml"
    substituteInPlace "$CARGO_HOME/config.toml" --replace-fail '"cargo-vendor-dir"' '"${deps}"'
    mv build objects
    mkdir build
    cp objects/pdsf_el2.bin build/
    make -j "$NIX_BUILD_CORES" USE_CLANG=1 RELEASE=1 CHAINLOADING=1 ESP_STAGE2=1 ARCH=aarch64-none-elf \
      CARGO_FLAGS="--locked --offline --features chainload,esp_log" build/aura-raw.elf
    llvm-nm -u build/aura-raw.elf > build/remaining.txt
    test ! -s build/remaining.txt
    llvm-nm -n build/aura-raw.elf > build/symbols.txt
    for sym in pdsf_boot pdsf_boot_records sf_finish_hold _pdsf_el2_start _start; do
      grep -q " $sym$" build/symbols.txt
    done
    llvm-size build/aura-raw.elf > build/size.txt
  '';
  installPhase = ''
    mkdir -p "$out"
    cp build/{symbols.txt,remaining.txt,size.txt} "$out/"
  '';
})
