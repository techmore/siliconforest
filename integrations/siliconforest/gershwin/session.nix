# Opt-in guest staging only. Do not merge this into the guest's system root.
{ stock ? false }:
let
  inherit (import ./base.nix) pkgs;
  filer = import ../gershwin-filer/default.nix;
  menu = import ../gershwin-menu/default.nix { inherit stock; };
  stickies = import ./default.nix;
in pkgs.runCommand "siliconforest-gershwin-session" {} ''
  # Copy the bundles so transferring the tree never requires the host Nix store.
  stage() {
    local root=$1 dir=$2 name=$3
    local app="$out/$dir/$name.app"
    mkdir -p "$out/$dir"
    cp -R "$root/$dir/$name.app" "$app"
    test -x "$app/Contents/MacOS/$name"
    test -s "$app/Contents/Info.plist"
    test -d "$app/Contents/Resources"
  }
  stage ${filer} Applications Filer
  stage ${stickies} Applications Stickies
  stage ${menu} System/Library/CoreServices MenuBar
  test -z "$(find "$out" -type l -print -quit)"
''
