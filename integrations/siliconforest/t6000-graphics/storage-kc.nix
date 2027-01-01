# SPDX-License-Identifier: MIT
# Offline md0 boot lab. Preserve existing personalities and load IOStorageFamily
# through the same IOResources/IOKit match as the upstream ARM64 collection.
{ kernel, drivers, graphics, aicProbe ? false }:
let
  lab = import ./pthread-kc.nix { inherit kernel drivers graphics aicProbe; };
in lab.overrideAttrs (old: {
  name = "t6000-development-graphics-storage-lab";
  buildCommand = ''
    cp ${./storage_member.py} storage_member.py
  '' + builtins.replaceStrings
    [ "include_pthread(args.drivers, drivers, driver_uuid)" "verify_pthread(kc)" "\"executable_kexts\": 9," ]
    [ "include_pthread(args.drivers, drivers, driver_uuid)\n    from storage_member import include_storage, verify_storage\n    include_storage(args.drivers, drivers, driver_uuid)"
      "verify_pthread(kc)\n    verify_storage(kc)" "\"executable_kexts\": 10," ]
    old.buildCommand + ''
      grep -q '"org.siliconforest.driver.SFDiskImages2"' "$out/report.json"
      grep -q '"executable_kexts": 10,' "$out/report.json"
    '';
})
