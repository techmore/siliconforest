# SPDX-License-Identifier: MIT
# Offline ARM64 test programs. Only a public test key may enter Nix.
{ publicKey ? null }:
let
  inherit (import ../../../release/base-tree.nix { system = "aarch64-linux"; }) pkgs;
  # Same stage, reader adaptation and enforced lab policy as the signature check.
  signature = import ../t6000-stage/aura-signature.nix { inherit publicKey; };
  programs = signature.overrideAttrs (old:
  let
    small = "python3 -B ${../t6000-stage/sign-fixtures.py} ";
    build = if publicKey != null then old.buildPhase else builtins.replaceStrings [ small ]
      [ "python3 -B ${./fixture.py} ${../t6000-stage/sign-fixtures.py} " ] old.buildPhase;
  in assert publicKey != null || build != old.buildPhase; {
    pname = "siliconforest-j314s-transport-programs";
    buildPhase = build + ''
      mkdir -p transport/c
      cp ${../j314s-nvme/controller.c} transport/c/controller.c
      cp ${../j314s-nvme/host.h} transport/c/nvme-host.h
      chmod -R u+w transport/c
      cp ${./host.h} transport/c/host.h
      python3 -B ${./overlay.py} transport/c/controller.c
      for name in asc nvme pmgr rtkit sart types iova dart pcie xnuboot; do cp src/$name.h transport/c/; done
      for name in adt utils; do echo '#include "host.h"' > transport/c/$name.h; done
      sed '/build_cfg.h/d' src/nvme.c > transport/c/nvme.c
      # nvme.c uses MMIO, so it is the one C file compiled for Linux. The freed-memory check
      # needs the controller's writes instrumented.
      for name in nvme controller; do
        clang=${pkgs.llvmPackages_21.clang}/bin/clang
        $clang -std=gnu11 -O1 -g -Wall -Wextra -Werror -Wno-unused-parameter -fsanitize=address -include transport/c/host.h \
          -Itransport/c -c transport/c/$name.c -o transport/$name.o
      done

      cp ${./lib.rs} rust/src/lib.rs
      link() {
        cargo build --locked --offline --release --features chainload,esp_log --manifest-path rust/Cargo.toml \
          --target-dir "$PWD/transport/target-$1" --target aarch64-unknown-linux-gnu
        $clang -O1 -g -no-pie -fsanitize=address -Wall -Wextra -Werror -Iheaders ${./transport.c} \
          transport/{nvme,controller}.o build/{pdsf_file,secboot,sep_csr,pdsf_boot,pdsf}.o \
          "transport/target-$1/aarch64-unknown-linux-gnu/release/librust.a" \
          -Wl,--gc-sections -lpthread -lm -ldl -o "transport/$1"
      }
      link reader
    '' + pkgs.lib.optionalString (publicKey == null) ''
      # Control: a reader that frees a buffer the controller may still own must be caught.
      test "$(grep -c 'core::mem::forget(buf);' rust/src/nvme.rs)" = 2
      sed -i 's/core::mem::forget(buf);/drop(buf);/' rust/src/nvme.rs
      link frees
    '';
    installPhase = if publicKey != null then ''
      mkdir -p "$out"
      cp transport/reader "$out/"
      ln -s ${pkgs.qemu}/bin/qemu-aarch64 "$out/"
    '' else ''
      mkdir -p "$out"
      cp transport/{reader,frees} transport.bin build/file-dispatch.txt "$out/"
    '';
  });
in programs
