# SPDX-License-Identifier: MIT
# Explicit graphics-lab variant. Reuse the existing kernel and packer checks.
{ kernel, drivers, graphics }:
let
  lab = import ../t6000-pack/build-kc.nix { inherit kernel drivers graphics; };
  pack = ../t6000-pack/pack.py;
  invocation = "python3 -B ${pack}";
in lab.overrideAttrs (old: {
  name = "t6000-development-graphics-corecrypto-lab";
  buildCommand = ''
    cp ${pack} pack.py
    chmod u+w pack.py
    substituteInPlace pack.py --replace-fail \
      '    kc = assemble(raw, args.plugins, Path("first"), drivers)' \
      '    from corecrypto_member import include_provider, verify_provider
        include_provider(args.drivers, drivers, driver_uuid)
        kc = assemble(raw, args.plugins, Path("first"), drivers)
        verify_provider(kc, drivers)'
    cp ${./corecrypto_member.py} corecrypto_member.py
  '' + builtins.replaceStrings [ invocation ] [ "python3 -B ./pack.py" ] old.buildCommand + ''
    grep -q '"com.apple.kec.corecrypto"' "$out/report.json"
  '';
})
