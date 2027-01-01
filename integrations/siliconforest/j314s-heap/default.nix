# SPDX-License-Identifier: MIT
# Offline build and test. The output has reports only, nothing bootable and no key.
let
  inherit (import ../../../release/base-tree.nix { system = "aarch64-linux"; }) pkgs;
  fixtures = pkgs.runCommand "siliconforest-j314s-heap-fixtures" {
    nativeBuildInputs = [ pkgs.python3 ];
  } ''
    python3 -B ${./fixtures.py} ${(import ../t6000-stage/aura.nix).src} ${../m1-native-boot/b1} "$out"
  '';
  programs = import ./programs.nix { key = "${fixtures}/key.pub"; };
in pkgs.runCommand "siliconforest-j314s-heap-check" {
  nativeBuildInputs = [ pkgs.python3 pkgs.dosfstools pkgs.mtools pkgs.util-linux ];
  passthru = { inherit fixtures programs; };
} ''
  mkdir -p tree/{m1-native-boot,t6000-stage,j314s-handoff,j314s-transport,j314s-heap} logs
  cp -r ${../m1-native-boot/b1} tree/m1-native-boot/b1
  cp ${../t6000-stage/test_stage.py} tree/t6000-stage/test_stage.py
  cp ${../j314s-handoff/test_handoff.py} tree/j314s-handoff/test_handoff.py
  cp ${../j314s-transport/test_transport.py} tree/j314s-transport/test_transport.py
  cp ${./test_heap.py} tree/j314s-heap/test_heap.py
  # Limit concurrent QEMU memory use and never dump guest RAM on a fault.
  ulimit -c 0
  grep -o "def test_[a-z_]*" ${./test_heap.py} | sed "s/def //" > cases
  xargs -P 1 -I{} sh -c "python3 -B tree/j314s-heap/test_heap.py --programs ${programs} \
    --fixtures ${fixtures} --jobs 1 -v Heap.{} > logs/{} 2>&1" < cases || { tail -n 60 logs/*; exit 1; }
  mkdir "$out"
  cat logs/* > "$out/tests.txt"
  test "$(grep -c "ok$" "$out/tests.txt")" = "$(wc -l < cases)"
  cp ${programs}/{size-before.txt,size-after.txt,loader.diff} "$out/"
''
