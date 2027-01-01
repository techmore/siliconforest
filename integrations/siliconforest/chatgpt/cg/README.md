# Private CoreGraphics extension

The [Cocoa build](../../cocoa/patched.nix) includes the guest's existing
CoreGraphics patches. The private extension compiles an additional source
file in that same build. No installed framework or application is edited.

```sh
prefix=$(nix-build --option substitute false --no-out-link)
python3 -B audit.py "$guest_root" "$codex_framework_binary" "$prefix"
```

The host audit requires LLVM nm and objdump. The inspected guest had 600
exports, and the private build retained all of them and added 15. All 178
direct CoreGraphics imports of Codex Framework 159.0.8154.113 resolve by
name. The two new imports are available in the guest. This checks symbols,
not application startup.

Inside an isolated guest, with the private build copied into a fresh prefix,
run the probe before adding it to an application's private search path.

```sh
DYLD_FRAMEWORK_PATH="$prefix/Frameworks" "$prefix/bin/probe"
```

The probe checks transformed rounded bounds, color space ownership, sRGB
linearization, alpha and unavailable window-server operations. Other additions
draw positioned glyphs using Onyx2D, read inherited PDF rotation, and build
rectangle paths. Color matching is limited to identical spaces, matching
names and bounded sRGB to linear sRGB conversions in either direction.
Unsupported matches return NULL.

There is no Apple loginwindow or CGS Mach event queue in this Wayland
session. The private event and session calls report absence. Window warp,
alpha and capture exclusion return errors. **Do not rely on capture exclusion
for privacy.** The rectangle region is a process-local CF-owned rectangle
used only with [Chromium's private exclusion call](https://github.com/chromium/chromium/blob/main/components/remote_cocoa/app_shim/native_widget_ns_window_bridge.mm).
No screen capture protection or general region API is provided.

## ARM64 guest check

The original probe exited 2 for translated rounded bounds. The shared
CGPath transform helper interpreted six doubles as six floats. The private
build now converts each component to the Onyx2D representation and keeps
that storage valid through the path operation. In the disposable ChatGPT
guest with its private Objective-C runtime, the rebuilt probe exited 0.
It verified translated rounded bounds (7, 10, 20, 30), a rectangle scaled
and translated to (9, 18, 40, 90), sRGB conversion, alpha preservation
and denial of unsupported CGS operations. No app launch is implied.
