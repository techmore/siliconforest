# SPDX-License-Identifier: MIT
# The release stage recipe on the pinned m1n1 plus patches/. Offline check only:
# the images keep the release's T8103 guard and carry their own version tag.
let
  base = import ../../../release/base-tree.nix { system = "aarch64-linux"; };
  inherit (base) pkgs sources;
  m1n1 = pkgs.applyPatches {
    name = "m1n1-j314s-nvme-source";
    src = sources.m1n1;
    patches = [ ./patches/0001-nvme-Retain-Rust-destinations-after-uncertain-DMA.patch ];
    patchFlags = [ "-p1" "--fuzz=0" ];
  };
  stages = import ../../../release/boot-stages.nix { inherit base; };
  offline = stage: stage.overrideAttrs (old:
    let phase = builtins.replaceStrings [ "-public" ] [ "-j314s-nvme-offline" ] old.buildPhase;
    in assert phase != old.buildPhase; {
      pname = old.pname + "-j314s-nvme-offline";
      src = m1n1;
      buildPhase = phase;
      postBuild = ''
        grep -a -q -- -j314s-nvme-offline build/m1n1.bin
        llvm-nm build/m1n1-raw.elf > symbols
        grep -q ' T nvme_dma_uncertain$' symbols
        llvm-nm build/librust.a > rust-symbols
        grep -q ' U nvme_dma_uncertain$' rust-symbols
      '';
    });
in {
  source = m1n1;
  stage1 = offline stages.stage1;
  stage2 = offline stages.stage2;
}
