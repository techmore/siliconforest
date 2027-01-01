# SPDX-License-Identifier: MIT
# Add three missing CFString identifiers to the existing ARM64 framework.
let
  e = import ../../finch/environment.nix;
in e.p.security-arm64.overrideAttrs (old: {
  pname = "siliconforest-chatgpt-cli-security";
  # Scope this output to the private framework. Leave the guest trust daemon intact.
  buildPhase = builtins.replaceStrings [ "Security trustd sftlscheck" ] [ "Security" ] old.buildPhase;
  installPhase = ''
    fw="$out/Frameworks/Security.framework"
    mkdir -p "$fw/Versions/A"
    cp build-nix/src/Libraries/Security/libSecurity.dylib "$fw/Versions/A/Security"
    ln -s A "$fw/Versions/Current"
    ln -s Versions/Current/Security "$fw/Security"
  '';
  postPatch = (old.postPatch or "") + ''
    src=src/Libraries/Security/apple/OSX/sec/Security/SecItemConstants.c
    grep -q '^#define SEC_CONST_DECL' "$src"
    grep -q '^SEC_CONST_DECL (kSecAttrKeyTypeRSA,' "$src"
    if grep -Eq 'kSecAttrKeyTypeAES|kSecMatchSubjectWholeString|kSecUseKeychain' "$src"; then
      echo "Review the updated Security constants before applying this addition" >&2
      exit 1
    fi
    sed -i '/^SEC_CONST_DECL (kSecAttrKeyTypeRSA,/r ${./metadata.inc}' "$src"
  '';
})
