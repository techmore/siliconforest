# Private CoreImage provider

Extend the guest's retained CoreImage facade with CIDetector. It keeps the
Finch constants and the QuartzCore reexport for CIImage. No detector model is
available, so factory calls return nil. Returning an empty feature list from
an apparently successful model would hide the missing capability.

Build on the host with llvm-nm and llvm-objdump available. Use the original
guest root for the audit, which follows both QuartzCore reexports.

```sh
out=$(nix-build --no-out-link)
python3 -B audit.py "$codex" "$root/System/Library/Frameworks/CoreImage.framework/Versions/A/CoreImage" "$out"
```

In an isolated guest, place the private framework first for the probe only.

```sh
DYLD_FRAMEWORK_PATH="$prefix/Frameworks${DYLD_FRAMEWORK_PATH:+:$DYLD_FRAMEWORK_PATH}" "$prefix/bin/probe"
```

The probe checks runtime class availability and both accuracy choices for
face and text detection. It does not test image processing or recognition.

## Next Desktop blocker in Security.framework

ChatGPT 26.1218.102019 (49173), ARM64, reached a dyld failure for
`_SecCodeSignerAddSignatureWithErrors` in the system Security framework.
The main executable has no direct Security imports. Its linked Codex Framework
159.0.8154.113 has 126 distinct Security bindings in `__DATA_CONST,__got`.
All 126 chained imports have `weak_import = 0`. The guest export trie contains
101 of them, leaving **25 required symbols missing**. The loader stops before
these functions run. An import alone does not establish which operations
Desktop would perform.

| Codex Framework dependency | Missing symbols |
|---|---|
| Signing | `_SecCodeSignerAddSignatureWithErrors`, `_SecCodeSignerCreate`, `_kSecCodeSignerEntitlements`, `_kSecCodeSignerFlags`, `_kSecCodeSignerIdentity` |
| Code identity and validation | `_SecCodeCheckValidity`, `_SecCodeCopyGuestWithAttributes`, `_SecCodeCopySelf`, `_kSecCFErrorResourceAltered`, `_kSecCFErrorResourceMissing`, `_kSecGuestAttributeAudit`, `_kSecGuestAttributeDynamicCode`, `_kSecGuestAttributeDynamicCodeInfoPlist`, `_kSecGuestAttributePid` |
| Legacy access control | `_SecACLCopyContents`, `_SecACLSetContents`, `_SecAccessCopyACLList`, `_SecAccessCreate` |
| Legacy keychain | `_SecKeychainAddCallback`, `_SecKeychainCopyDefault`, `_SecKeychainGetStatus`, `_SecKeychainItemCopyKeychain`, `_SecKeychainItemCreateFromContent`, `_SecKeychainItemFreeContent` |
| Authorization | `_AuthorizationExecuteWithPrivileges` |

### Separate helper dependencies

The app's Frameworks directory adds 11 more distinct missing symbols, for
36 across the audited ARM64 binaries. The following are separate dependency
inventories. They do not establish that an updater ran or blocked this launch.

* Sparkle lacks 10 of 17 imports. The missing set is `_SecDigestTransformCreate`,
  `_SecItemImport`, `_SecTransformConnectTransforms`, `_SecTransformCreateGroupTransform`,
  `_SecTransformCreateReadTransformWithReadStream`, `_SecTransformExecute`,
  `_SecVerifyTransformCreate`, `_kSecDigestSHA1`, `_kSecTransformInputAttributeName`
  and `_kSecTransformOutputAttributeName`.
* Downloader and Installer lack the same four symbols out of seven and twelve
  imports respectively. These are `_SecCodeCheckValidityWithErrors`,
  `_SecCodeCopyGuestWithAttributes`, `_SecCodeCopySelf` and `_kSecGuestAttributeAudit`.
* Autoupdate lacks 14 of 21 imports, the union of those two sets.
* The app mode loader lacks six of ten imports, namely `_SecCodeCheckValidity`,
  `_SecCodeCopyGuestWithAttributes` and all four `_kSecGuestAttribute*` keys
  above. The crash handler resolves all three imports.

### Reproducing the read-only comparison

Use the original app and guest root. The bundled Codex CLI has a separate
[Security inventory](../cli-security/README.md). The following Bash commands
read Mach-O metadata only. Export presence does not prove API behavior.

```bash
export LC_ALL=C
binary="$app/Contents/Frameworks/Codex Framework.framework/Versions/159.0.8154.113/Codex Framework"
security="$root/System/Library/Frameworks/Security.framework/Versions/A/Security"
sha256sum "$binary" "$security"
comm -23 <(llvm-nm --arch=arm64 -um "$binary" | awk '/\(from Security\)/ && !/ weak / {print $(NF-2)}' | sort -u) \
         <(llvm-objdump --macho --exports-trie "$security" | awk '/^0x/ {print $2}' | sort -u)
llvm-objdump --macho --chained-fixups "$binary" | grep -A2 'lib_ordinal = .* (Security)'
llvm-objdump --macho --dyld-info "$binary" | awk '$7=="Security" {print $1,$2}' | sort | uniq -c
```

| Audited binary | SHA-256 |
|---|---|
| Codex Framework | `d2dc9f06f1f2b4e2f7abe5ba6d52e5727674a891f6d3cd871eabdb695640de8d` |
| Guest Security | `9750c303a6c337cb23e17f4b5e83be9dec50a950d2aeca2db5f4945d8a20b51d` |
