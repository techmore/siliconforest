# T6000 CoreEntitlements V2 preflight

Run outside the build with Python 3, Clang and (for a provider) llvm-nm on PATH.

```sh
./check_provider.py --xnu "$XNU" --sdk "$SDK"
./check_provider.py --xnu "$XNU" --sdk "$SDK" --kdk "$KDK" --provider "$AMFI"
```

Use the patched XNU tree, the unpacked SiliconForest 26.5 MacOSX.sdk, a
matching local KDK root, and a thin ARM64 Mach-O object or kext that imports
the registration function. No candidate code executes. The first command
intentionally reports the pinned headers as blocked. Exit 1 means at least
one prerequisite failed or no provider was supplied. Invalid options or
missing KDK inputs give exit 2.

[Apple XNU](https://github.com/apple-oss-distributions/xnu/tree/f6217f891ac0bb64f3d375211650a4c1ff8ca1ea/EXTERNAL_HEADERS/CoreEntitlements)
omits V2. [PureDarwin](https://github.com/PureDarwin/PureDarwin/blob/213215f925a2c06652e6122a5e6757cd3a1ef390/src/Kernel/xnu/EXTERNAL_HEADERS/CoreEntitlements/V2/API.h)
declares handles only. The T6000 PPL path embeds three contexts in
`osfmk/vm/pmap_cs.h`. Its compile-time guard requires code signing.
The preflight uses [Scion's KDK header locations](https://github.com/Scion-Project/scion-kernel/blob/5bbb9114c66fb48025962b7b84f30e838b07e9ec/xnu/stage/00_setup_coreentitlements.sh)
with both directories from one KDK in a temporary include tree. Keep any
locally supplied headers and binaries outside the repository.

Even exit 0 establishes only compile-time coverage of the eight dispatch
operations used in pmap.c and ubc_subr.c plus a registration import.
The runtime argument is opaque in the syntax test. The pinned source has
two uses of `pmap_cs_core_entitlements_runtime` and no definition.
`libkern/amfi/amfi.c` initializes the table to NULL and provides the
registration entry point. A real implementation must supply the runtime
and register a compatible table before late read-only lockdown. Confirm
those separately in a protected build. This check cannot establish ABI
identity, registration order, or enforcement.
