# Private CoreFoundation metadata for Codex

The direct Codex Framework dependency is CoreFoundation.framework. Its guest
wrapper re-exports /usr/lib/libFoundation.dylib and /usr/lib/libCoreFoundation.dylib.
Use the same Terminal and Activity Monitor wrapper sources. Select the five
missing URL key strings and the two dictionary-absence hyphenation responses
from the pinned Finch sources. The current guest has no automatic hyphenation
dictionaries. The APIs return false and kCFNotFound.

```sh
prefix=$(nix-build --option substitute false --no-out-link)
python3 -B audit.py "$guest_root" "$codex_framework_binary" "$prefix"
```

The host check uses LLVM nm and objdump. For Codex Framework 159.0.8154.113
it measured 209 strong imports. The private build retains both re-exports
and all 23 original direct exports. It adds exactly seven direct exports.

Copy the private prefix into an isolated guest. Scope the framework path to
the test process. With the existing private Objective-C runtime:

```sh
DYLD_FRAMEWORK_PATH="$prefix/Frameworks" DYLD_LIBRARY_PATH="$runtime/lib" "$prefix/bin/probe"
```

The ARM64 guest probe passed. It compares the quarantine, file size, hidden
extension and excluded-from-backup keys with existing CFURL constants and
checks the content type string. It does not access any URL, set extended
attributes, or evaluate quarantine policy. No resource handlers or underlying
libraries are replaced. A successful probe does not establish app launch.
