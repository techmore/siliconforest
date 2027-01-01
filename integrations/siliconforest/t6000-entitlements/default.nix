# SPDX-License-Identifier: MIT
# Separate offline DEVELOPMENT kernel. No change to stock builds or collections.
let lab = import ../t6000-kernel/lab.nix;
in lab.overrideAttrs (old: {
  name = "siliconforest-t6000-entitlement-denial-lab";
  patches = old.patches ++ [ ./fail-closed.patch ];
  postPatch = (old.postPatch or "") + ''
    cp ${./provider.h} src/Kernel/xnu/bsd/kern/sf_lab_provider.h
  '';
})
