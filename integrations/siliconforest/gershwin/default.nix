let
  inherit (import ./base.nix) pd pkgs;
  calc = pd.packages.${pd.buildSystem}.calculator-msm-arm64;
in calc.overrideAttrs (old: {
  pname = "gershwin-stickies";
  src = ./Stickies;
  patches = [ ./darwin.patch ];
  version = "0.1-2251c63";
  postPatch = ''
    cp ${./WorkArea.m} StickyWorkArea.m
  '';
  buildPhase = builtins.replaceStrings
    [ "for f in main.m;" "-o Calculator" ]
    [ "for f in *.m;" "-o Stickies" ]
    (builtins.head (pkgs.lib.splitString "# the bundle icon" old.buildPhase)) + ''
      runHook postBuild
    '';
  installPhase = ''
    app="$out/Applications/Stickies.app/Contents"
    install -Dm755 Stickies "$app/MacOS/Stickies"
    install -Dm644 StickiesInfo.plist "$app/Info.plist"
    install -Dm644 Stickies.png "$app/Resources/Stickies.png"
    install -Dm644 ${./LICENSE} "$app/Resources/LICENSE"
  '';
  meta = { description = "Gershwin Stickies for SiliconForest"; license = pkgs.lib.licenses.bsd2; };
})
