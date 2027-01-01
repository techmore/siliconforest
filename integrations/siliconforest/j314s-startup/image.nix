# SPDX-License-Identifier: MIT
# Opt-in offline lab image. Only pass a raw public key.
{ key }:
let
  inherit (import ../../../release/base-tree.nix { system = "aarch64-linux"; }) pkgs;
  link = import ./link.nix { key = "lab.pub"; };
in link.overrideAttrs (old: {
  pname = "siliconforest-j314s-startup-lab";
  buildPhase = ''
    cp -- ${pkgs.lib.escapeShellArg "${key}"} lab.pub
    test "$(wc -c < lab.pub)" = 32
  '' + old.buildPhase + ''
    grep -Fx '#define SECBOOT_ENFORCE' build/build_cfg.h
    grep -Fx '#define ESP_STAGE2' build/build_cfg.h
    llvm-objcopy -O binary --strip-debug build/aura-raw.elf build/aura.bin
    python3 -B ${./check_image.py} build/aura.bin build/symbols.txt lab.pub > build/image.txt
  '';
  installPhase = old.installPhase + ''
    cp build/{aura.bin,image.txt} "$out/"
    install -Dm644 LICENSE "$out/share/licenses/aura/LICENSE"
  '';
})
