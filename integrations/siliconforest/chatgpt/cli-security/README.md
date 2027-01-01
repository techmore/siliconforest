# Private Security framework for the bundled Codex CLI

The ARM64 CLI in ChatGPT 26.1218.102019 imports 178 symbols from Security.
The guest image was missing three ordinary pointer bindings and nine lazy
function bindings. The private build adds exactly the three CFString
identifiers to SiliconForest's Security framework. Values come from Apple's
[Security-59754.120.12 desktop SecItemConstants.c](https://github.com/apple-oss-distributions/Security/blob/Security-59754.120.12/OSX/libsecurity_keychain/lib/SecItemConstants.c)
at lines 141, 163 and 237. The identifiers carry metadata only. No new key
operation, keychain selection or subject matching behavior is implemented.

Build on ARM64 Linux and compare with the existing guest framework binary.

```sh
out=$(nix-build --no-out-link)
python3 -B verify.py "$out" --baseline /path/to/guest-root/System/Library/Frameworks/Security.framework/Security
```

The verifier checks exports and literal presence. To regenerate the
`imports` inventory and inspect binding kinds on the original executable,
run the following with the extracted bundle location in `app`.

```sh
cli="$app/Contents/Resources/codex-cli/CodexCLI.app/Contents/MacOS/codex"
llvm-nm -m "$cli" | awk '/from Security\)/ {print $(NF-2)}' | LC_ALL=C sort -u | diff -u imports -
llvm-objdump --macho --bind --lazy-bind "$cli" | grep -E 'bind table|Bind table| Security '
```

For a version-only test in a disposable guest, copy just the output's
Frameworks directory into an empty private prefix. Use the unmodified
executable with a process-local search path.

```sh
DYLD_FRAMEWORK_PATH="$prefix/Frameworks" /Applications/ChatGPT.app/Contents/Resources/codex-cli/CodexCLI.app/Contents/MacOS/codex --version
```

Keep the guest's trust services and system files intact. The remaining
unresolved functions can still stop the process when invoked. A version
check does not establish authentication, trust or keychain support.
