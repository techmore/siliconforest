# Process-private Metal descriptor support

Build with `nix-build --no-out-link` here. This rebuilds the guest's
[opt-in darling-metal](../../finch/Metal/build.nix) with its existing
device policy. The private framework uses the matching guest's installed
Indium support libraries. It does not include or replace those libraries.

The pinned Finch MTLConstants.m supplies both timestamp names. The
descriptor follows Finch MTLDescriptors.m's initial unsampled indices,
lazy attachment creation and copying. It only stores data. It never
produces counter samples, creates a device, or submits commands.

Use the local Codex Framework executable and the guest's original Metal
binary for the host audit. Set LLVM_NM if llvm-nm is outside PATH.

```sh
out=$(nix-build --no-out-link)
python3 -B audit.py "$codex" "$root/System/Library/Frameworks/Metal.framework/Versions/A/Metal" "$out"
```

In an isolated guest, add this private framework to the same process
search path as the other private prerequisites. Leave device opt-in unset.
The probe clears it for its own process and requires a nil default device,
empty device lists, no observer token, both timestamp strings, and
independent attachment values after copying a pass descriptor.

```sh
unset SF_METAL_ENABLE_REAL_DEVICE
DYLD_FRAMEWORK_PATH="$prefix/Frameworks${DYLD_FRAMEWORK_PATH:+:$DYLD_FRAMEWORK_PATH}" "$prefix/bin/probe"
```

This is a loader and value-object test. GPU acceleration and counter
collection are outside its scope.
