# SPDX-License-Identifier: MIT
# Linux programs around the stage's own ARM64 objects. Only a public test key may enter Nix.
{ key ? null, publicKey ? null }:
let
  inherit (import ./stages.nix { key = if key != null then key else "${hex}"; }) pkgs before after;
  hex = pkgs.runCommand "lab-public-key" { nativeBuildInputs = [ pkgs.python3 ]; } ''
    python3 -c 'import sys; open(sys.argv[2], "wb").write(bytes.fromhex(sys.argv[1]))' ${publicKey} "$out"
  '';
in assert (key == null) != (publicKey == null);
pkgs.runCommandCC "siliconforest-j314s-heap-programs" {
  nativeBuildInputs = [ pkgs.python3 ];
  passthru = { inherit before after; };
} ''
  mkdir -p "$out" c
  cp ${../j314s-nvme/controller.c} c/controller.c
  cp ${../j314s-nvme/host.h} c/nvme-host.h
  cp ${../j314s-transport/host.h} c/host.h
  chmod -R u+w c
  python3 -B ${../j314s-transport/overlay.py} c/controller.c
  for name in asc nvme pmgr rtkit sart types iova dart pcie xnuboot; do cp ${before}/src/$name.h c/; done
  for name in adt utils; do echo '#include "host.h"' > c/$name.h; done

  # Aura's allocator gets its own names, next to Linux's.
  names=
  for name in malloc free calloc realloc realloc_in_place memalign posix_memalign; do
    names="$names --redefine-sym $name=aura_$name"
  done
  # The fake controller answers device tree queries itself. The loader uses Aura's.
  fake=
  for name in chip_id adt adt_path_offset adt_path_offset_trace adt_getprop adt_get_property \
              adt_getprop_copy adt_is_compatible adt_get_reg; do
    fake="$fake --redefine-sym $name=fake_$name"
  done

  build() {
    mkdir $1
    cp $2/objects/* $1/
    chmod u+w $1/*
    sed '/build_cfg.h/d' $2/src/nvme.c > c/nvme.c
    for name in nvme controller; do
      cc -std=gnu11 -O2 -Wall -Wextra -Werror -Wno-unused-parameter -DT6000=0x6000 -include c/host.h -Ic -c c/$name.c -o $1/$name.o
      objcopy $fake $1/$name.o
    done
    for file in $1/*.o $1/librust.a; do objcopy $names $file; done
    # Nothing but the allocator may bring memory in, and every user must reach it.
    nm $1/malloc.o | grep -q ' U heapblock_alloc$'
    for file in nvme pdsf_boot; do nm $1/$file.o | grep -q ' U aura_memalign$'; done
    cc -O2 -no-pie -Wall -Wextra -Werror -I$2/src ${./harness.c} $1/*.o $1/librust.a \
      -Wl,--gc-sections,-Map=$1.map -o "$out/$1"
  }
  build before ${before}
  build after ${after}
  ln -s ${pkgs.qemu}/bin/qemu-aarch64 "$out/qemu-aarch64"
  cp ${after}/size.txt "$out/size-after.txt"
  cp ${before}/size.txt "$out/size-before.txt"
  diff ${before}/src/pdsf_boot.c ${after}/src/pdsf_boot.c > "$out/loader.diff" || test $? = 1
''
