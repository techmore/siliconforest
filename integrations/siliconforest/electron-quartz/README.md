# Private Quartz loader for Electron

These ARM64 macOS libraries are for compatibility testing in a disposable
SiliconForest guest. They provide the Quartz umbrella and a QuickLookUI
absence provider. There is no preview window or thumbnail generator.

Arduino IDE 2.3.11 imports the Objective-C class QLPreviewPanel from Quartz.
Signal Desktop 8.39.3 imports it from QuickLookUI. Quartz re-exports
QuickLookUI. QLPreviewPanel inherits from NSPanel, reports no shared panel
and returns nil when asked for one. Allocation is unavailable as well.
The upstream QuickLook provider returns NULL for a thumbnail request.

## Reproduce

From this directory on ARM64 Linux, build and package only the private tree.

```sh
out=$(nix-build --no-out-link)
tar -C "$out" -cf /tmp/electron-quartz.tar Frameworks bin
sha256sum /tmp/electron-quartz.tar
```

Copy the archive to the disposable guest, verify its digest, then use a new
private directory. The guest must contain Firefox's 160-system1 compatibility
prefix. Set SF_FIREFOX_COMPAT to an equivalent prefix for another version.
Use the original app bundles under /Applications.

```sh
mkdir -m 700 /tmp/electron-quartz
cd /tmp/electron-quartz
tar xf /tmp/electron-quartz.tar
bin/run-private check
bin/run-private arduino
bin/run-private signal
```

Run each command separately. The launcher scopes the framework and library
paths to its child processes. It leaves the app and system directories alone.
Discard the guest overlay after testing.

## What the guest demonstrated

The guest check exited 0. Both probes checked the class resolved through
the Quartz image with dlsym, its NSPanel ancestry, and the absence of
a singleton or an allocated panel.

On the dc38ecc24 ARM64 desktop under KVM, with only Firefox's compatibility
prefix, both Electron executables stopped at Quartz. Adding the private
frameworks moved both to a missing
`SecurityInterface.framework/Versions/A/SecurityInterface` in dyld,
exit 134. Neither GUI started. These are first missing-library diagnostics.
Other imports may still be unresolved.

## Source

Based on [upstream QuickTime loader sources](https://github.com/chriskearney/siliconforest/tree/3f6aa4d2452e9fae47377df2606d12dd3b33ee41/integrations/siliconforest/finch/QuickTime)
under the MIT license. Quartz.c is unchanged. QuickLook.m adds the
QLPreviewPanel absence behavior. build.nix adapts the framework steps from
loader.nix and links QuickLookUI to AppKit. default.nix selects the native
build host following release/packages.nix.
