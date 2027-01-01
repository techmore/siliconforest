# Only fixed verdicts leave the sandbox. No signing key is read from disk.
let
  reader = import ./aura-file.nix;
  inherit (import ../../../release/base-tree.nix { system = "aarch64-linux"; }) pkgs;
in reader.overrideAttrs (old: {
  pname = "siliconforest-aura-signature-check";
  buildPhase = ''
    export SECBOOT_PUBKEY="$PWD/lab.pub"
    python3 -B ${./sign-fixtures.py} ${../m1-native-boot/b1}
    substituteInPlace src/secboot.c --replace-fail \
      '#define SECBOOT_MIN_SECURITY_VERSION 0' '#define SECBOOT_MIN_SECURITY_VERSION 7'
  '' + builtins.replaceStrings ["SECBOOT=audit"] ["SECBOOT=enforce"] old.buildPhase + ''
    echo 'pub mod secboot;' > rust/src/lib.rs
    cargo build --locked --offline --release --manifest-path rust/Cargo.toml \
      --target-dir "$PWD/build/verify" --target aarch64-unknown-linux-gnu
    cc -O2 -no-pie -Iheaders ${./test_aura_signature.c} \
      build/{secboot,sep_csr,aura-startup,pdsf_boot,pdsf}.o \
      build/verify/aarch64-unknown-linux-gnu/release/librust.a \
      -Wl,--gc-sections -lpthread -lm -ldl -o build/verify-file
    ${pkgs.qemu}/bin/qemu-aarch64 -cpu max build/verify-file > build/signature.log
  '';
  installPhase = ''
    mkdir -p "$out"
    cp build/signature.log "$out/"
  '';
})
