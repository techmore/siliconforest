# SPDX-License-Identifier: MIT
# Offline build and test. The output has reports only, nothing bootable and no key.
let
  inherit (import ../../../release/base-tree.nix { system = "aarch64-linux"; }) pkgs;
  programs = import ./programs.nix { };
in pkgs.runCommand "siliconforest-j314s-transport-check" {
  nativeBuildInputs = [ pkgs.python3 pkgs.dosfstools pkgs.mtools pkgs.util-linux ];
  passthru = { inherit programs; };
} ''
  # Independent cases, run side by side with a log each. xargs fails when any of them does.
  mkdir logs
  grep -o "def test_[a-z_]*" ${./test_transport.py} | sed "s/def //" > cases
  xargs -P 4 -I{} sh -c "python3 -B ${./test_transport.py} --qemu ${pkgs.qemu}/bin/qemu-aarch64 \
    --programs ${programs} --jobs 2 -v Transport.{} > logs/{} 2>&1" < cases || { tail -n 60 logs/*; exit 1; }
  mkdir "$out"
  cat logs/* > "$out/tests.txt"
  test "$(grep -c "ok$" "$out/tests.txt")" = "$(wc -l < cases)"
  cp ${programs}/file-dispatch.txt "$out/"
''
