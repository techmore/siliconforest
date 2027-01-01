# Private LocalAuthenticationEmbeddedUI status view

Codex Framework 159.0.8154.113 imports one strong class from
LocalAuthenticationEmbeddedUI, `LAAuthenticationView`. Its Objective-C
selector table includes `initWithContext:` next to layout operations and
`evaluatePolicy:localizedReason:reply:`. The latter is an LAContext
operation. The class surface follows the
[public .NET bindings](https://github.com/dotnet/macios/blob/main/src/localauthenticationembeddedui.cs).

Build from this directory with `nix-build --no-out-link`. Only the view
framework and a test executable are exported. The host ARM64 Mach-O audit
confirmed the expected install name, compatibility version 1 and strong
view class export. LAContext remains imported from LocalAuthentication.
The toolchain uses [Finch](../../finch/LocalAuthentication/build.nix) for
linking. The guest must already provide its own LocalAuthentication.

In an isolated guest, set the prefix to a disposable copy of the output.
Use the same private AppKit dependencies as the desktop test.

```sh
export DYLD_FRAMEWORK_PATH="$prefix/Frameworks${DYLD_FRAMEWORK_PATH:+:$DYLD_FRAMEWORK_PATH}"
"$prefix/bin/probe"
"$prefix/bin/probe" --view
```

The first check requires no biometrics and explicit unavailability errors
for both biometric and owner policies. A missing context or unexpected
policy result fails the check. The optional second check creates an
offscreen view and requires that it keep the supplied context and add
one status label. This may require a working AppKit session.

The view has no input field or authentication controls. It displays
“Local authentication is unavailable.” It never evaluates a policy,
accepts credentials, or reports authorization. Neither probe requests a
prompt. Layout constraints and actual application presentation remain
untested. Keep this framework process-local.
