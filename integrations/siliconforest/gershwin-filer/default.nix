let
  inherit (import ../gershwin/base.nix) pd pkgs;
  calc = pd.packages.${pd.buildSystem}.calculator-msm-arm64;
  rev = "7e285692ae30d62fb1771baa96cfeeadf96bc7e8";
  upstream = builtins.fetchTarball {
    url = "https://codeload.github.com/gershwin-desktop/gershwin-filer/tar.gz/${rev}";
    sha256 = "0ncx1dhciidxv53bsx459h5vjp494fx4vhb2jjpkriq0q9gvr4s8";
  };
in calc.overrideAttrs (old: {
  pname = "gershwin-filer";
  version = "0.1-7e28569";
  src = upstream;
  postPatch = ''
    bash ${./prepare.sh}
    cp ${./main.m} main.m
  '';
  buildPhase = builtins.replaceStrings
    [ "for f in main.m;" "-o Calculator" ]
    [ "for f in *.m;" "-o Filer.app-bin" ]
    (builtins.head (pkgs.lib.splitString "# the bundle icon" old.buildPhase)) + ''
      runHook postBuild
    '';
  installPhase = ''
    app="$out/Applications/Filer.app/Contents"
    install -Dm755 Filer.app-bin "$app/MacOS/Filer"
    install -Dm644 ${./Info.plist} "$app/Info.plist"
    install -Dm644 Filer/Resources/Filer.png "$app/Resources/Filer.png"
    install -Dm644 LICENSE "$app/Resources/LICENSE"
  '';
  meta = { description = "Gershwin Filer folder browser for SiliconForest"; license = pkgs.lib.licenses.bsd2; };
})
