# App-private AppKit for the ARM64 Codex desktop client

Build from this directory with `nix-build --no-out-link`. The private
prefix contains the framework resources, a Versions/C alias for Codex and
a small behavior probe. It uses the patched Cocoa AppKit and its matching
Foundation and WindowServer dependencies at link time.

## Check required imports

Use the original Codex Framework dylib as the first argument. Each
subsequent argument names an AppKit Mach-O binary, in comparison order.

```sh
out=$(nix-build --no-out-link)
client="$app/Contents/Frameworks/Codex Framework.framework/Versions/159.0.8154.113/Codex Framework"
python3 -B audit.py "$client" "$baseline" "$out/Frameworks/AppKit.framework/AppKit"
```

The audit verifies the library ordinal, parses the complete
LC_DYLD_CHAINED_FIXUPS import table, separates weak references and compares
the names with each export trie. Missing strong imports in the final
candidate cause exit 1. This check covers direct static AppKit bindings.
It cannot establish selector coverage or compatibility of the entire
dependency graph.

The tested Codex build has 4,889 chained records and names 360 required
and seven weak AppKit symbols. The base guest (SHA-256 prefix 723d85ea)
lacks 48 required symbols. The newer Cocoa and Firefox AppKit builds
(dde63492) lack 32. The private build exports all 360 required names.
Three weak imports remain absent, the class and metaclass for NSNextStepFrame
and the class for _NSThemeWidget. The new library introduces no additional
undefined names compared with the newer Cocoa build.

## Guest probe

Transfer the prefix to an empty private directory in the disposable guest.
Run with `prefix` set to that directory and `compat` pointing to the
matching Cocoa runtime, such as the installed Firefox 160 compatibility
tree. This AppKit uses the newer WindowServer and Foundation ABI.

```sh
DYLD_FRAMEWORK_PATH="$prefix/Frameworks:$compat/System/Library/Frameworks" \
DYLD_LIBRARY_PATH="$compat/usr/lib" "$prefix/bin/test-appkit"
```

The existing Cocoa patches provide pasteboard names, text kill and yank
behavior, font weights, accessibility elements and sharing classes. The
generator takes 19 named constants and selected Objective-C implementations
from the pinned Finch AppKit and UIFoundation sources. The profile reports
a local process, stores Touch Bar items without presenting hardware and
cancels color selection asynchronously. Activity values keep their item,
title and any explicit providers. Image conversion requires NSItemProvider
support in the loaded Foundation. An unavailable provider returns nil.

This package does not add a Touch Bar, screen-color capture, remote
accessibility, sharing destinations or notification delivery. It does not
modify a vendor bundle or the guest system.
