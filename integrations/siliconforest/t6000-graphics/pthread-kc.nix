# SPDX-License-Identifier: MIT
# Separate offline variant of the guarded ext4 lab. Pass the aic-guard.nix output.
{ kernel, drivers, graphics, aicProbe ? false }:
let
  lab = import ./ext4-kc.nix { inherit kernel drivers graphics; };
in lab.overrideAttrs (old: {
  name = "t6000-development-graphics-corecrypto-ext4-pthread-lab";
  buildCommand = ''
    grep -aqF '${if aicProbe then "SFAppleAIC: J314s AICv2 probe at" else "SFAppleAIC: requires an AICv1 controller"}' \
      "$drivers/SFArmPlatformExpert.kext/Contents/MacOS/SFArmPlatformExpert"
    cp ${./pthread_member.py} pthread_member.py
  '' + builtins.replaceStrings
    [ "include_ext4(args.drivers, drivers, driver_uuid)" "verify_ext4(kc)" "\"executable_kexts\": 8," ]
    [ "include_ext4(args.drivers, drivers, driver_uuid)\n    from pthread_member import include_pthread, verify_pthread\n    include_pthread(args.drivers, drivers, driver_uuid)"
      "verify_ext4(kc)\n    verify_pthread(kc)" "\"executable_kexts\": 9," ]
    old.buildCommand + ''
      grep -q '"com.apple.kec.pthread"' "$out/report.json"
      grep -q '"executable_kexts": 9,' "$out/report.json"
    '';
})
