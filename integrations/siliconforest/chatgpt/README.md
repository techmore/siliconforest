# ChatGPT desktop ARM64 loader check

This private compatibility library connects six imported functions to
SiliconForest's existing SBPL compiler and kernel Sandbox policy. It never
replaces a system file. Use a disposable guest with an empty profile and no
credentials. The app does not reach a window in the test below.

## Build and run

From this directory on ARM64 Linux, with Nix and the pinned project sources:

```sh
out=$(nix-build --no-out-link)
tar -C "$out" -cf /tmp/chatgpt-runtime.tar lib bin
sha256sum /tmp/chatgpt-runtime.tar
```

Verify the archive digest after copying it to the guest. The optional
[Quartz prefix](../electron-quartz/README.md) belongs in a separate directory.
Run the following commands individually with the original ChatGPT.app in
/Applications. Expect dyld errors from the app commands until further
dependencies are provided.

```sh
mkdir -m 700 /private/tmp/chatgpt-runtime
cd /private/tmp/chatgpt-runtime
tar xf /tmp/chatgpt-runtime.tar
bin/run-private check
bin/run-private chatgpt
bin/run-private chatgpt /private/tmp/qchat
```

The launcher checks enforcement in a fresh process before each launch.
The probe rejects unknown policy operations and duplicate keys, compiles
a parameterized policy, copies the bytes, frees the original profile and
applies the copy. It requires a previously readable fixture to become
unreadable with EPERM or EACCES while /dev/null remains readable. A passing
test proves this rule only. It cannot establish equivalence to Apple's
sandbox, support for the app's actual policies or complete app isolation.

## Guest findings

SiliconForest dc38ecc24 in ARM64 QEMU/KVM, ChatGPT 26.1218.102019:

1. The unchanged app first failed in libaperitif.dylib with missing
   /usr/lib/libsandbox.1.dylib. llvm-nm reports sandbox_apply there and
   the five compilation and parameter functions in Codex Framework.
2. The private provider passed the denial check. ChatGPT then stopped
   at Quartz.framework.
3. Adding the private Quartz and Firefox compatibility paths moved the
   failure to Network.framework/Versions/A/Network, exit 134. The main
   Codex Framework imports 22 Network C symbols covering Bonjour browsing,
   secure TCP parameters, interfaces and path monitoring. The broader
   bundle also has Swift dependencies. See the [Finch Network prerequisites](../finch/Network/README.md).

## Implementation references

The split API follows the declarations and byte-copy ownership model in
[Chromium seatbelt.cc](https://chromium.googlesource.com/chromium/src/+/main/sandbox/mac/seatbelt.cc)
(inspected SHA-256 `ca74d83dfa03acd119d3900ba0c10608df46df21982126c3c0a8832d4d23b08d`).
Compilation uses src/Libraries/libsandbox/sbpl.c from the renamed
[project pin](../../../sources.lock). Application uses the same
SB_CALL_SET_PROFILE request as that tree's sandbox.c. The kernel decides
whether to accept the compiled profile. No fallback grants success.
The format is local to SiliconForest. Built-in profile references and
foreign serialized policies are unsupported.

## Codex desktop coverage

The [Codex Apple Silicon installer](https://persistent.oaistatic.com/codex-app-prod/Codex.dmg)
inspected for this run contained ChatGPT.app 26.1218.102019, build 49173
(`com.openai.codex`). Its main executable and Info.plist matched the
tested ChatGPT distribution byte for byte. The loader result applies to
both downloads. The bundled command-line tool is a separate executable.
In the unmodified ARM64 guest, running
`/Applications/ChatGPT.app/Contents/Resources/codex-cli/bin/codex --version`
stopped at the missing Security.framework symbol `_kSecAttrKeyTypeAES`.

## Network and media follow-up

The [private Network prefix](network/README.md) covers the 22 C imports of
the tested Codex Framework. The ARM64 guest reported one wired interface,
one path update, DNS-SD readiness followed by cancellation, and a successful
sandbox denial check. Network alone advanced the launch to CoreMediaIO.
Adding the empty media inventory advanced it to missing MediaAccessibility.framework
(exit 134). No window or login was reached.

## Private ARM64 compatibility tests

For the bundled CLI, use the [private Security build](cli-security/README.md)
alone with an empty home in a disposable guest. The original executable
reported codex-cli 0.180.0-alpha.5.1. The version, help and features list
commands returned zero. No login, network request or agent session was tested.

For Desktop, copy only the contents of Frameworks from media-access, extra,
haptics, coreml, intents, disk and links into a disposable copy of the Network
prefix. Keep its bin/probe intact. Run each additional probe from its original
directory with DYLD_FRAMEWORK_PATH pointing to the merged Frameworks.
The Intents probe passed without donation. DiskArbitration refused all three
mutating operations but saw no device-backed mounts, so enumeration remains
untested (exit 77). The desktop launch with run-private passed the sandbox
denial check and reached LocalAuthenticationEmbeddedUI (missing, exit 134).
No app window or sign-in was observed.

## Subsequent native Desktop probes

The process-private tests in the ARM64 guest passed for auth-ui (including
the offscreen view and both denial paths), objc (100 balanced claims),
resolver (IPv4 and IPv6), av, coreaudio, metal, cg and appkit. The power
images cover load commands only. No test enabled a GPU, camera, biometric
authentication or sound device. The vendor app remains unchanged.

Merge the additional Frameworks directories into a fresh copy of the
private Network prefix, with the original Network probe. Place the dylibs
from objc, resolver and power in a disposable copy of the sandbox prefix's
lib directory. Keep these separate from CLI Security and the guest system.
The launcher still requires the sandbox denial control before application
execution. With those providers Desktop reached a missing
NSURLQuarantinePropertiesKey in CoreFoundation. No window or sign-in yet.

The private [CoreFoundation prefix](cf/README.md) then passed its guest
probe, including quarantine key equality. The next launch reached
responsibility_get_pid_responsible_for_pid in libSystem. The application
still exited 134 during dynamic loading.

### Combined private guest run

Use the [libSystem probe](responsibility/README.md) and both matched
[speech frameworks](avfaudio/README.md) in the private runtime. In the
ARM64 desktop guest the combined sandbox negative control denied the fixture
as expected. The unmodified Codex Framework then stopped in dyld at
`_OBJC_CLASS_$_VNDetectBarcodesRequest` in Vision. No window appeared.
The speech provider reports unavailable voices. Five strong libSystem
imports related to sandbox extensions are still outstanding.

Adding [Vision](vision/README.md) moved the failure to CIDetector.
After [CoreImage](coreimage/README.md) passed its probe, Desktop reached
`_SecCodeSignerAddSignatureWithErrors`. The private detector providers
report unsupported functionality. The Codex Framework still needs 25
Security exports from this image. The guest system frameworks and the
application bundle are unchanged.
