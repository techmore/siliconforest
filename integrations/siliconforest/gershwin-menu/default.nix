{ stock ? false }:
let
  inherit (import ../gershwin/base.nix) pd;
  server = pd.packages.${pd.buildSystem}.menubar-msm-arm64;
in if stock then server else server.overrideAttrs (old: {
  pname = "siliconforest-gershwin-menu";
  patches = (old.patches or []) ++ [ ./menu.patch ];
})
