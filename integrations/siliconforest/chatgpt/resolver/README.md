# App-private ARM64 resolver

Codex Framework 159.0.8154.113 imports exactly three functions from
`/usr/lib/libresolv.9.dylib`. In the tested guest that path is a symlink
to libSystem.B.dylib, whose public exports omit res_9_getservers.

Build with `nix-build --no-out-link` on ARM64 Linux. The private library
compiles the existing res_getservers definition in the pinned SiliconForest
src/Libraries/libresolv/res_init.c against that tree's resolver headers.
It re-exports res_9_ninit and res_9_ndestroy from the guest's libSystem.
The system resolver continues to own the state and configuration.

```sh
out=$(nix-build --no-out-link)
llvm-objdump --macho --exports-trie "$out/lib/libresolv.9.dylib"
llvm-nm -mu "$out/bin/test-resolver" | grep res_9
```

Transfer the output's lib and bin contents into the private sandbox runtime
prefix. Keep the existing libsandbox and launcher files. The launcher already
places that lib directory in its process-specific DYLD_LIBRARY_PATH.

```sh
DYLD_LIBRARY_PATH="$prefix/lib" "$prefix/bin/test-resolver"
```

The probe initializes a real resolver state, checks its count, then sets
two documentation addresses on that state only. It checks the returned
total for a one-entry buffer and the full IPv4 and IPv6 socket addresses
for a two-entry buffer. It sends no DNS queries and prints no addresses.
No system symlink or resolver configuration is changed. This subset
covers the observed Codex imports only.
