# Process-private ARM64 Objective-C runtime

This rebuilds the [desktop runtime](../../terminal-app/build-libobjc.nix)
with its pool trace optimization intact. Only the missing
`objc_claimAutoreleasedReturnValue` entry point is added. Compare the
[Apple objc4 ownership contract](https://github.com/apple-oss-distributions/objc4/blob/fb265098298302243cd7eeaa1f63f0ba7786dd9a/runtime/NSObject.mm#L2335-L2362).

A caller using this entry point needs a +1 reference without the ARM64
`mov fp, fp` marker. In SiliconForest's pinned objc4/runtime/objc-object.h,
the producer checks that marker before recording an optimized return.
Without it the normal autorelease happens. The new entry point consumes
the existing thread's return disposition and retains a +0 result.
If the producer already transferred a +1, the caller keeps that reference.
The older unsafe claim has different ownership semantics and is unchanged.

Build here with `nix-build --no-out-link`. Supply a local app bundle,
the original desktop runtime and the result to check ARM64 exports and
strong libobjc imports. Set LLVM_NM if llvm-nm is outside PATH.

```sh
out=$(nix-build --no-out-link)
python3 -B audit.py "$app" "$baseline/usr/lib/libobjc.A.dylib" "$out"
```

For an isolated guest, copy only the result's bin and lib directories
to a disposable prefix. Do not overwrite the system runtime or load two
Objective-C runtimes into one process. The probe must resolve its
claim import from the private runtime at launch.

```sh
DYLD_LIBRARY_PATH="$prefix/lib" "$prefix/bin/probe"
```

The probe checks nil and 100 retained objects across autorelease pool
drains, with exactly one deallocation apiece after release. For a
subsequent app test, the existing run-private launcher resets the library
path. Place the private runtime alongside the sandbox library in a
disposable copy of the sandbox prefix. Keep the launcher's sandbox
denial checks. No guest or host system library is replaced.
