# SPDX-License-Identifier: MIT
# Explicit input only. Never start a kernel build or inherit a board driver list.
{ kernel, virtControl ? false, drivers ? null, graphics ? null }:
let
  base = import ../../../release/base-tree.nix { system = builtins.currentSystem; };
  tools = import ./kc-tools.nix;
  name = if drivers != null then "t6000-development-driver-layout-lab" else if virtControl then "virt-kc-negative-control" else "t6000-development-kc-lab";
in assert !(virtControl && drivers != null);
assert graphics == null || drivers != null;
base.pkgs.runCommand name {
  nativeBuildInputs = [ base.pkgs.python3 tools ];
  inherit kernel drivers graphics;
  plugins = "${base.renamed}/src/Kernel/xnu/config/System.kext/PlugIns";
} ''
  mkdir tests
  cp ${../t6000-collection/check_collection.py} tests/check_collection.py
  cp ${../m1-bringup/normal_image.py} tests/normal_image.py
  PYTHONPATH=$PWD/tests python3 -B ${./pack.py} "$kernel" "$plugins" "$out" \
    ${if virtControl then "--virt-control" else if graphics != null then "--drivers $drivers --graphics $graphics" else if drivers != null then "--drivers $drivers" else ""}
''
