# The two lab entries of ../j314s-entry with one more call in payload_run. No image is kept.
{ key }:
let
  entry = import ../j314s-entry/stages.nix { inherit key; };
  once = from: to: text:
    assert builtins.stringLength (builtins.replaceStrings [ from ] [ "" ] text)
      == builtins.stringLength text - builtins.stringLength from;
    builtins.replaceStrings [ from ] [ to ] text;
  make = ''make -j "$NIX_BUILD_CORES" '';
  add = policy: drv: drv.overrideAttrs (old: {
    pname = "siliconforest-j314s-diagnostic-entry-${policy}";
    buildPhase = once make ''
      cp ${./dispatch.c} src/j314s-diagnostic-entry.c
      cp ${../t6000-stage/diagnostic.c} src/diagnostic.c
      sed -i '/^BUILD_OBJS :=/i OBJECTS += j314s-diagnostic-entry.o j314s-stage.o' Makefile
      test "$(grep -c 'int sf = aura_pdsf_start(' src/payload.c)" = 1
      sed -i '/int sf = aura_pdsf_start(/i\
\        extern void j314s_diagnostic_entry(const u8 *, const u8 *);\
\        j314s_diagnostic_entry(p, aura_pdsf_verified_end());' src/payload.c
      # diagnostic.c includes the tree reader that the loader also links. Keep only its entry
      # global, so each keeps its own copy.
      make USE_CLANG=1 RELEASE=1 CHAINLOADING=1 ESP_STAGE2=1 SECBOOT=${policy} \
        ARCH=aarch64-none-elf build/diagnostic.o
      llvm-objcopy --keep-global-symbol=j314_stage build/diagnostic.o build/j314s-stage.o
      ${make}'' old.buildPhase + ''
      python3 ${./check_calls.py} build/all.txt > build/calls.txt
    '';
    installPhase = old.installPhase + ''
      cp build/j314s-{diagnostic-entry,stage}.o "$out/objects/"
      cp config.h build/calls.txt "$out/"
    '';
  });
in {
  inherit (entry) entry-audit entry-enforce;
  diagnostic-audit = add "audit" entry.entry-audit;
  diagnostic-enforce = add "enforce" entry.entry-enforce;
}
