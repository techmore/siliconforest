# Objects from four complete Aura stage 2 links: the unmodified entry and the existing lab
# dispatch of aura-startup.nix, each with the audit and the enforce policy. No image is kept.
{ key }:
let
  objects = name: policy: drv: drv.overrideAttrs (old: {
    pname = "siliconforest-j314s-entry-${name}-${policy}";
    buildPhase = ''
      export SECBOOT_PUBKEY=${key}
    '' + old.buildPhase + ''
      # The edges above run_actions are only read, not run. start.S has local labels, so
      # look for its call anywhere.
      llvm-objdump -d --no-show-raw-insn build/aura-raw.elf > build/all.txt
      grep -qE "[[:space:]]bl[[:space:]].*<_start_c>" build/all.txt
      for call in _start_c:aura_main aura_main:run_actions run_actions:payload_run \
                  payload_run:secboot_check_payloads; do
        llvm-objdump -d --no-show-raw-insn --disassemble-symbols="''${call%:*}" \
          build/aura-raw.elf > build/caller
        grep -qE "[[:space:]]bl?[[:space:]].*<''${call#*:}>" build/caller
      done
      llvm-objdump -d --no-show-raw-insn --disassemble-symbols=payload_run \
        build/aura-raw.elf > build/payload_run.txt
      # The same device tree and signature code, built for a Linux process.
      printf '%s\n' '#[allow(non_camel_case_types)] type c_size_t = usize;' \
        'pub mod adt;' 'pub mod secboot;' 'pub mod sha256;' > rust/src/lib.rs
      cargo build --locked --offline --release --manifest-path rust/Cargo.toml \
        --target-dir "$PWD/build/hosted" --target aarch64-unknown-linux-gnu
    '';
    installPhase = ''
      mkdir -p "$out"/{build,objects,src}
      cp build/{log_table.h,build_cfg.h} "$out/build/"
      cp build/{adt,main,payload,secboot,sep_csr,stage1_proxy,stage1_config,boot_options,heapblock}.o \
        build/{pdsf,pdsf_boot}.o "$out/objects/"
      cp build/libfdt/fdt{,_ro}.o "$out/objects/"
      if test -e build/aura-startup.o; then cp build/aura-startup.o "$out/objects/"; fi
      cp build/hosted/aarch64-unknown-linux-gnu/release/librust.a "$out/objects/"
      cp src/*.h src/{payload,secboot,main,pdsf_boot}.c "$out/src/"
      cp build/payload_run.txt "$out/"
    '';
  });
  replace = from: to: drv: drv.overrideAttrs (old:
    let new = builtins.replaceStrings [ from ] [ to ] old.buildPhase;
    in assert new != old.buildPhase; { buildPhase = new; });
  link = import ../t6000-stage/aura-link.nix;
  # The dispatch and its call checks, without the extra stop after the chip check and the test
  # that expects it. The loader source is then the same as in the plain link.
  startup = (import ../t6000-stage/aura-startup.nix).overrideAttrs (old:
    # split only finds the text: unlike replaceStrings it loses the build inputs.
    let
      tests = builtins.split "mkdir headers\n" old.buildPhase;
      stop = builtins.split "(\n *fail\\(\"Aura startup lab: stop[^']*)'" old.buildPhase;
    in assert builtins.length tests == 3 && builtins.length stop == 3; {
      buildPhase = builtins.replaceStrings
        [ ("mkdir headers\n" + builtins.elemAt tests 2) (builtins.head (builtins.elemAt stop 1)) ]
        [ "" "" ] old.buildPhase;
    });
in {
  stock-audit = objects "stock" "audit"
    (replace "ESP_STAGE2=1 ARCH=" "ESP_STAGE2=1 SECBOOT=audit ARCH=" link);
  stock-enforce = objects "stock" "enforce"
    (replace "ESP_STAGE2=1 ARCH=" "ESP_STAGE2=1 SECBOOT=enforce ARCH=" link);
  entry-audit = objects "entry" "audit" startup;
  entry-enforce = objects "entry" "enforce" (replace "SECBOOT=audit" "SECBOOT=enforce" startup);
}
