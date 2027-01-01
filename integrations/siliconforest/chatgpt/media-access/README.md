# App-private MediaAccessibility caption reads

Build with `nix-build --no-out-link` on ARM64 Linux. Transfer the output's
`bin` and `Frameworks` directories together into an empty private guest
directory. The output includes the sibling Network and CoreMediaIO providers
and their probes. Keep Quartz and the sandbox runtime in separate prefixes.

```sh
prefix=/private/tmp/ma11
DYLD_FRAMEWORK_PATH="$prefix/Frameworks" "$prefix/bin/test-captions"
/private/tmp/chatgpt-runtime/bin/test-desktop chatgpt /private/tmp/qchat "$prefix"
```

The runtime's `test-desktop` is the guest copy of
[`run-private`](../run-private). Run inside a disposable guest without
credentials. The launcher requires the real sandbox denial probe to pass.

The 11 exports match the direct MediaAccessibility imports reported by
`llvm-nm -m` on Codex Framework 159.0.8154.113 in ChatGPT 26.1218.102019.
The build uses the pinned [Finch implementation](../../finch/MediaAccessibility/README.md)
for preference reads, colors and font descriptors. The linker retains only
the ten getters and the notification name. The name alone does not generate
preference-change events. Finch selects the font by profile and ignores the
style argument. There is no public setter or image metadata API here.

Both default and user domain probes obtained colors and a font descriptor
and passed the value checks in the ARM64 guest. The desktop loader advanced
to SecurityInterface.framework, where Codex imports SFCertificatePanel.
This test did not reach a window or sign-in.
