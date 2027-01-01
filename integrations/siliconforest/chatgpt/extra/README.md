# Private SecurityInterface certificate sheet

The inspected Codex Framework 159.0.8154.113 imports only
`_OBJC_CLASS_$_SFCertificatePanel` from SecurityInterface. It references
`beginSheetForWindow:modalDelegate:didEndSelector:contextInfo:certificates:showGroup:`.
The full [Finch framework](../../finch/SecurityInterface/README.md) depends
on additional classes that this guest lacks.

Build with `nix-build --no-out-link` or pass `--arg security "$security"`
to reuse an existing matching SiliconForest ARM64 Security build root.
The output has a process-local `Frameworks` directory and `bin/probe`.
In a disposable guest with the other private prefixes already configured,
prepend this directory to DYLD_FRAMEWORK_PATH and run the probe.

```sh
export DYLD_FRAMEWORK_PATH="$extra/Frameworks:$DYLD_FRAMEWORK_PATH"
"$extra/bin/probe"
```

The probe checks class loading and the sheet selector only. The sheet
uses AppKit and Security to display subject and issuer, and closes with
a cancellation result. It never evaluates trust, accepts an exception,
or writes a keychain. Only the array-based sheet is implemented. Long
chains may exceed the visible field. UI behavior requires a separate
interactive check. Do not install this as a system framework.
