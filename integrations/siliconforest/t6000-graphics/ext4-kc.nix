# SPDX-License-Identifier: MIT
# Lab-only addition to the graphics + corecrypto collection. Pass either
# the matching Extensions directory or the guarded driver derivation.
{ kernel, drivers, graphics }:
let
  lab = import ./corecrypto-kc.nix { inherit kernel drivers graphics; };
in lab.overrideAttrs (old: {
  name = "t6000-development-graphics-corecrypto-ext4-lab";
  buildCommand = ''
    cp ${./ext4_member.py} ext4_member.py
  '' + builtins.replaceStrings
    [ "include_provider(args.drivers, drivers, driver_uuid)" "verify_provider(kc, drivers)" ]
    [ "include_provider(args.drivers, drivers, driver_uuid)\n    from ext4_member import include_ext4, verify_ext4\n    include_ext4(args.drivers, drivers, driver_uuid)"
      "verify_provider(kc, drivers)\n    verify_ext4(kc)" ]
    old.buildCommand + ''
      grep -q '"com.apple.filesystems.ext4"' "$out/report.json"
      grep -q '"executable_kexts": 8,' "$out/report.json"
    '';
})
