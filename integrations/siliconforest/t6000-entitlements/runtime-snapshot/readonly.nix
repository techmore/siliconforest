# Offline lab: protect md0 at the device boundary before ext4 mount.
(import ./kernel.nix).overrideAttrs (old: {
  name = "siliconforest-t6000-snapshot-readonly-lab";
  patches = old.patches ++ [ ./readonly.patch ];
})
