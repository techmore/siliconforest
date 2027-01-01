# Private arm64 libSystem probe for Codex Framework

Build from this directory with `nix-build --no-out-link`. The output contains
only the guest-compatible libSystem.B.dylib and a probe. Do not install it over
the system library. With LLVM on PATH, compare the ARM64 guest root and the
unmodified app's Mach-O binary to the output.

```sh
prefix=$(nix-build --no-out-link)
python3 audit.py "$guest_root" "$codex_framework_binary" "$prefix"
```

Transfer the output's bin and lib directories into a private guest directory.
Run from there with `DYLD_LIBRARY_PATH="$PWD/lib" bin/probe`. This changes
library lookup for that process only. The guest's libdyld remains in use.

* The query follows Finch's userland/libsystem/quarantine/quarantine.c
  responsibility_get ABI. The pinned XNU extension in
  src/Kernel/Extensions/amfi/amfi_kext_main.c accepts the request without
  filling in a result. This build reports -1 and ENOTSUP for that case.
  It cannot determine the responsible process on this kernel.
* The existing sf_dirhelper.c and cctools getsecbyname.c implementations
  already build into the umbrella target. Export their existing functions.
  The probe exercises invalid directory input only and checks present and
  absent Mach-O sections.
* LLVM 21 compiler-rt/lib/builtins/atomic.c supplies the generic load and store.
  The probe checks 8- and 24-byte round trips, including the lock-based path.
  It does not measure contention.

The audit counts direct strong imports and follows the baseline libdyld
re-export. It checks that the original exports survive and only these five
new ones appear. It does not certify application launch or sandbox support.
No sandbox policy, extension or permission is added here.
