# Only the public test key enters Nix. Never pass private keys or disk images.
{ publicKey ? null }:
assert publicKey == null || builtins.match "[0-9a-f]{64}" publicKey != null;
let
  reader = import ./aura-file.nix;
  inherit (import ../../../release/base-tree.nix { system = "aarch64-linux"; }) pkgs;
in reader.overrideAttrs (old: {
  pname = "siliconforest-aura-signature-check";
  buildPhase = ''
    export SECBOOT_PUBKEY="$PWD/lab.pub"
    ${if publicKey == null then "python3 -B ${./sign-fixtures.py} ${../m1-native-boot/b1}" else
      "python3 -c 'import sys; sys.stdout.buffer.write(bytes.fromhex(sys.argv[1]))' ${publicKey} > lab.pub"}
    substituteInPlace src/secboot.c --replace-fail \
      '#define SECBOOT_MIN_SECURITY_VERSION 0' '#define SECBOOT_MIN_SECURITY_VERSION 7'
  '' + builtins.replaceStrings ["SECBOOT=audit"] ["SECBOOT=enforce"] old.buildPhase + ''
    echo 'pub mod secboot;' > rust/src/lib.rs
    cargo build --locked --offline --release --manifest-path rust/Cargo.toml \
      --target-dir "$PWD/build/verify" --target aarch64-unknown-linux-gnu
    cc ${if publicKey == null then "" else "-DSF_FULL_RECORDS"} -O2 -no-pie -Iheaders ${./test_aura_signature.c} \
      build/{secboot,sep_csr,aura-startup,pdsf_boot,pdsf}.o \
      build/verify/aarch64-unknown-linux-gnu/release/librust.a \
      -Wl,--gc-sections -lpthread -lm -ldl -o build/verify-file
    ${if publicKey == null then "${pkgs.qemu}/bin/qemu-aarch64 -cpu max build/verify-file > build/signature.log" else ":"}
  '';
  installPhase = if publicKey != null then ''
    mkdir -p "$out/bin"
    cp build/verify-file "$out/bin/"
    ln -s ${pkgs.qemu}/bin/qemu-aarch64 "$out/bin/"
    cp tools/secboot_sign.py "$out/"
  '' else ''
    mkdir -p "$out"
    cp build/signature.log "$out/"
  '';
})
